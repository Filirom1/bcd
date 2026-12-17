"""Cataloging notice discovery and external-source routing.

The cataloging screen deliberately separates two operations:

* ``search_local_notices`` is a database-only lookup and is always safe to call
  first; and
* ``lookup_notice_source`` calls exactly one configured external source after
  the local lookup found no suitable notice.

Keeping the source call explicit makes the workflow easy to skip, test, and
understand.  It also prevents a free-form barcode from entering an ISBN
cascade.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

from sqlalchemy import and_, case, exists, func, or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from src.bcd_api.core.exceptions import ValidationError
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.utils.catalog_input import (
    CatalogInput,
    classify_catalog_input,
    strip_periodical_issue_suffix,
)
from src.shared.constants import MediumType

from .._catalog_utils import normalize as normalize_catalog_text
from ..external.catalog.configuration import (
    CATALOG_PROVIDER_DEFINITIONS,
    CATALOG_PROVIDER_IDS,
    effective_provider_settings,
)
from ..external.catalog.registry import use_catalog_client
from ._serialization import decode_list
from ._validation import item_id_search_values
from .projections import availability_by_record

logger = logging.getLogger(__name__)

EXTERNAL_SOURCES = CATALOG_PROVIDER_IDS
# SQLite does not provide a portable accent-insensitive collation.  Normalize
# the small set of French diacritics in SQL, and normalize separators so that
# searches such as "sorciere"/"Sorcière" and "j magazine"/"J-Magazine"
# address the same notice on both SQLite and PostgreSQL.
_ACCENT_REPLACEMENTS = (
    ("à", "a"),
    ("À", "a"),
    ("â", "a"),
    ("Â", "a"),
    ("ä", "a"),
    ("Ä", "a"),
    ("ç", "c"),
    ("Ç", "c"),
    ("é", "e"),
    ("É", "e"),
    ("è", "e"),
    ("È", "e"),
    ("ê", "e"),
    ("Ê", "e"),
    ("ë", "e"),
    ("Ë", "e"),
    ("î", "i"),
    ("Î", "i"),
    ("ï", "i"),
    ("Ï", "i"),
    ("ô", "o"),
    ("Ô", "o"),
    ("ö", "o"),
    ("Ö", "o"),
    ("ù", "u"),
    ("Ù", "u"),
    ("û", "u"),
    ("Û", "u"),
    ("ü", "u"),
    ("Ü", "u"),
    ("œ", "oe"),
    ("Œ", "oe"),
    ("æ", "ae"),
    ("Æ", "ae"),
)
_SEARCH_SEPARATORS = (" ", "-", "–", "—", "'", "’", ".", ",", ":", ";", "/", "_", "(", ")")


def _normalize_search_text(value: str) -> str:
    """Normalize user text using the catalog's shared search normalization."""
    # ``normalize_catalog_text`` already handles case, accents, punctuation,
    # and whitespace.  Removing the remaining spaces makes separators
    # interchangeable: "j magazine" and "J-Magazine" both become
    # ``jmagazine``.
    return normalize_catalog_text(value or "").replace(" ", "")


def _register_sqlite_normalizer(db: Session) -> str:
    """Register the search normalizer on the current SQLite connection.

    SQLite has no built-in accent-folding function.  The old implementation
    expressed every accent and separator replacement as a nested ``replace``
    call.  That produced an expression deep enough to trigger SQLite's
    ``parser stack overflow`` on the Python 3.11 runners (and on some older
    school machines).  A scalar function keeps the SQL expression shallow
    while retaining the same matching behaviour.

    The function is registered per DB-API connection because SQLite user
    functions are connection-local.  PostgreSQL keeps the SQL fallback below;
    deployments that need accent folding there can provide an ``unaccent``
    function without changing this search contract.
    """
    dialect_name = db.get_bind().dialect.name
    if dialect_name != "sqlite":
        return dialect_name

    connection = db.connection()
    connection.connection.driver_connection.create_function(
        "bcd_normalize", 1, _normalize_search_text, deterministic=True
    )
    return dialect_name


def _normalized_column(column, dialect_name: str | None = None):
    """Build a SQL expression matching ``_normalize_search_text``.

    SQLite uses the connection-local scalar function rather than a deeply
    nested chain of ``replace`` calls.  The fallback remains deliberately
    portable for other SQL dialects.
    """
    if dialect_name == "sqlite":
        return func.bcd_normalize(column)

    expression = column
    for source, target in _ACCENT_REPLACEMENTS:
        expression = func.replace(expression, source, target)
    expression = func.lower(expression)
    for separator in _SEARCH_SEPARATORS:
        expression = func.replace(expression, separator, "")
    return expression


def _text_search_expressions(raw_query: str, dialect_name: str | None = None) -> dict[str, Any]:
    """Build one normalized set of SQL expressions for local notice search."""
    raw = raw_query.strip()
    raw_normalized = _normalize_search_text(raw)
    title_normalized = _normalize_search_text(strip_periodical_issue_suffix(raw))
    title_expression = _normalized_column(BibliographicRecord.title, dialect_name)
    search_expressions = {
        "exact_title": title_expression == raw_normalized,
        "exact_title_without_issue": title_expression == title_normalized,
        "title_contains": title_expression.like(f"%{raw_normalized}%"),
        "author_contains": _normalized_column(BibliographicRecord.authors, dialect_name).like(
            f"%{raw_normalized}%"
        ),
        "subtitle_contains": _normalized_column(BibliographicRecord.subtitle, dialect_name).like(
            f"%{raw_normalized}%"
        ),
        "publisher_contains": _normalized_column(BibliographicRecord.publisher, dialect_name).like(
            f"%{raw_normalized}%"
        ),
        "collection_contains": _normalized_column(
            BibliographicRecord.collection, dialect_name
        ).like(f"%{raw_normalized}%"),
    }
    return search_expressions


def _identifier_search_expressions(classified: CatalogInput) -> tuple[Any, Any]:
    """Build exact identifier expressions shared by filtering and ranking."""
    exact_identifier = (
        BibliographicRecord.isbn == classified.normalized_identifier
        if classified.normalized_identifier
        else False
    )
    # Older imported catalogues may contain an unprefixed identifier.  It is
    # still an exact local match, but is never passed to an external provider.
    bare_identifier = (
        func.lower(BibliographicRecord.isbn) == func.lower(classified.identifier_value)
        if classified.identifier_value
        else False
    )
    return exact_identifier, bare_identifier


def _settings_value(db: Session, source: str, field: str) -> Any:
    """Read a source setting, falling back to the application default."""
    row = db.query(SystemSettings).first()
    return effective_provider_settings(row)[source][field]


def _source_settings(db: Session, source: str) -> tuple[bool, int]:
    """Read both source settings in one synchronous DB round-trip."""
    row = db.query(SystemSettings).first()
    source_settings = effective_provider_settings(row)[source]
    return bool(source_settings["enabled"]), int(source_settings["timeout"])


def source_settings(db: Session, source: str) -> tuple[bool, int]:
    """Public accessor for one provider's enabled state and timeout."""
    return _source_settings(db, source)


def source_configuration(db: Session) -> list[dict[str, Any]]:
    """Return discovered provider metadata and current settings for the UI."""
    from async_sparql import SPARQL_PROVIDER_PROFILES

    from ..external.catalog.configuration import (
        default_catalog_endpoints,
        effective_catalog_endpoints,
        effective_provider_order,
    )

    row = db.query(SystemSettings).first()
    preferred_language = getattr(row, "language", "fr") or "fr"
    source_order = effective_provider_order(row)
    provider_settings = effective_provider_settings(row)
    catalog_endpoints = effective_catalog_endpoints(row)
    default_endpoints = default_catalog_endpoints()
    endpoint_defaults = {}
    safe_default_fields = {"url", "host", "port", "database", "record_encoding"}
    for source, endpoints in default_endpoints.items():
        supported = CATALOG_PROVIDER_DEFINITIONS[source].endpoint_protocols
        endpoint_defaults[source] = {
            endpoint["protocol"]: {
                field: endpoint[field]
                for field in safe_default_fields
                if field in endpoint
            }
            for endpoint in endpoints
            if endpoint["protocol"] in supported
        }
    for source, (_profile, target) in SPARQL_PROVIDER_PROFILES.items():
        endpoint_defaults.setdefault(source, {})["sparql"] = {"url": target.endpoint}
    return [
        {
            "source": source,
            "label": CATALOG_PROVIDER_DEFINITIONS[source].label_key,
            "coverage_label": CATALOG_PROVIDER_DEFINITIONS[source].coverage_label,
            "default_enabled": CATALOG_PROVIDER_DEFINITIONS[
                source
            ].enabled_by_default_for_language(preferred_language),
            "identifier_types": sorted(CATALOG_PROVIDER_DEFINITIONS[source].identifier_types),
            "enabled_identifier_types": provider_settings[source]["identifier_types"],
            "profile_id": CATALOG_PROVIDER_DEFINITIONS[source].profile_id,
            "test_query": CATALOG_PROVIDER_DEFINITIONS[source].test_query,
            "default_z3950_port": CATALOG_PROVIDER_DEFINITIONS[source].default_z3950_port,
            "endpoint_protocols": sorted(CATALOG_PROVIDER_DEFINITIONS[source].endpoint_protocols),
            "endpoint_defaults": endpoint_defaults.get(source, {}),
            "has_enabled_endpoints": (
                not CATALOG_PROVIDER_DEFINITIONS[source].endpoint_protocols
                or any(
                    endpoint.get("enabled", True)
                    for endpoint in catalog_endpoints.get(source, [])
                )
            ),
            "enabled": provider_settings[source]["enabled"],
            "timeout": provider_settings[source]["timeout"],
            "order": source_order.index(source),
        }
        for source in source_order
    ]


def _capable_sources_for(classified: CatalogInput) -> list[str]:
    """Return discovered providers that implement the query's input type."""
    if classified.kind == "text":
        return [
            source
            for source in EXTERNAL_SOURCES
            if CATALOG_PROVIDER_DEFINITIONS[source].supports_text_search
        ]
    if classified.identifier_type is None:
        return []
    return [
        source
        for source in EXTERNAL_SOURCES
        if classified.identifier_type in CATALOG_PROVIDER_DEFINITIONS[source].identifier_types
    ]


def external_sources_for(classified: CatalogInput, db: Session | None = None) -> list[str]:
    """Select capable providers enabled globally and for this identifier type."""
    sources = _capable_sources_for(classified)
    if db is None:
        return sources
    from ..external.catalog.configuration import effective_catalog_endpoints

    row = db.query(SystemSettings).first()
    provider_settings = effective_provider_settings(row)
    catalog_endpoints = effective_catalog_endpoints(row)
    return [
        source
        for source in sources
        if provider_settings[source]["enabled"]
        and (
            not CATALOG_PROVIDER_DEFINITIONS[source].endpoint_protocols
            or any(
                endpoint.get("enabled", True)
                for endpoint in catalog_endpoints.get(source, [])
            )
        )
        and (
            classified.identifier_type is None
            or classified.identifier_type in provider_settings[source]["identifier_types"]
        )
    ]


def _local_match_expressions(
    raw_query: str,
    classified: CatalogInput,
    exact_item_barcode: Any = False,
    dialect_name: str | None = None,
) -> tuple[list[Any], Any]:
    """Build the shared filter and ranking expressions for local search."""
    text = _text_search_expressions(raw_query, dialect_name)
    exact_title = text["exact_title"]
    exact_title_without_issue = text["exact_title_without_issue"]
    title_contains = text["title_contains"]
    author_contains = text["author_contains"]
    subtitle_contains = text["subtitle_contains"]
    publisher_contains = text["publisher_contains"]
    collection_contains = text["collection_contains"]
    exact_identifier, bare_identifier = _identifier_search_expressions(classified)

    matches = [
        exact_identifier,
        bare_identifier,
        exact_title,
        exact_title_without_issue,
        title_contains,
        author_contains,
        subtitle_contains,
        publisher_contains,
        collection_contains,
        exact_item_barcode,
    ]

    # Prefer an exact periodical title to issue-like notices with the same
    # words.  The expression is intentionally independent of a hard-coded
    # medium vocabulary: the identifier is the authoritative periodical hint.
    preferred_periodical_title = and_(
        BibliographicRecord.isbn.ilike("issn:%"),
        exact_title_without_issue,
    )

    rank = case(
        (exact_item_barcode, 0),
        (exact_identifier, 1),
        (bare_identifier, 2),
        (preferred_periodical_title, 3),
        (exact_title, 4),
        (exact_title_without_issue, 5),
        (author_contains, 6),
        (title_contains, 7),
        (subtitle_contains, 8),
        (publisher_contains, 9),
        (collection_contains, 10),
        else_=11,
    )
    return matches, rank


def _record_identifier(record: BibliographicRecord) -> dict[str, Optional[str]]:
    value = record.isbn_value
    identifier_type = record.identifier_type
    return {
        "identifier_type": identifier_type,
        "identifier": value,
        "isbn": value if identifier_type == "isbn" else None,
        "issn": value if identifier_type == "issn" else None,
    }


def _issue_sort_key(value: str) -> tuple[int, Any]:
    try:
        return (0, int(value))
    except (TypeError, ValueError):
        return (1, value.casefold())


def _add_notice_selection_fields(
    db: Session,
    records: list[BibliographicRecord],
) -> list[dict[str, Any]]:
    """Enrich records with compact selection information in one item query."""
    if not records:
        return []

    summaries = availability_by_record(db, records, include_items=False)
    summaries_by_id = {summary["id"]: summary for summary in summaries}
    record_ids = [record.id for record in records]
    periodical_record_ids = {
        record.id for record in records if (record.isbn or "").lower().startswith("issn:")
    }
    items = (
        db.query(Item)
        .filter(Item.bibliographic_record_id.in_(record_ids))
        .order_by(Item.bibliographic_record_id, Item.id)
        .all()
    )
    issues_by_record: dict[int, list[str]] = {record_id: [] for record_id in record_ids}
    for item in items:
        # Periodical issue numbers are stored in the existing call_number
        # column and are shown with an explicit issue-number label in the UI.
        issue = item.call_number if item.bibliographic_record_id in periodical_record_ids else None
        if issue and issue not in issues_by_record[item.bibliographic_record_id]:
            issues_by_record[item.bibliographic_record_id].append(str(issue))

    result: list[dict[str, Any]] = []
    for record in records:
        summary = dict(summaries_by_id.get(record.id, {}))
        summary.update(_record_identifier(record))
        summary["notice_id"] = record.id
        summary["copies"] = summary.get("total_items", 0)
        summary["issues_present"] = sorted(issues_by_record.get(record.id, []), key=_issue_sort_key)
        summary["authors"] = decode_list(record.authors)
        # Keep the fields needed by the review form even though this is a
        # compact result rather than the full bibliographic response.
        summary["subtitle"] = record.subtitle
        summary["dewey_number"] = record.dewey_number
        summary["collection"] = record.collection
        summary["illustrators"] = decode_list(record.illustrators)
        result.append(summary)
    return result


def search_local_notices(
    db: Session,
    query: str,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int, CatalogInput]:
    """Search only the local catalog and return compact notice choices.

    No external service is imported or called from this function.  Exact
    identifier and item-barcode matches are ranked before title/author text;
    an issue suffix is also searched without its suffix.
    """
    classified = classify_catalog_input(query)
    raw = classified.raw
    if not raw:
        return [], 0, classified

    dialect_name = _register_sqlite_normalizer(db)

    # Search the raw barcode exactly.  The stored item ID does not include the
    # display prefix, so accept both forms configured in the singleton settings.
    settings_row = db.query(SystemSettings).first()
    prefix = getattr(settings_row, "item_barcode_prefix", ".") if settings_row else "."
    barcode_values = item_id_search_values(raw, prefix)
    exact_item_barcode = exists().where(
        and_(
            Item.bibliographic_record_id == BibliographicRecord.id,
            Item.item_id.in_(barcode_values),
        )
    )
    matches, rank = _local_match_expressions(raw, classified, exact_item_barcode, dialect_name)

    query_builder = db.query(BibliographicRecord).filter(or_(*matches))
    total = query_builder.count()
    records = (
        query_builder.order_by(rank, BibliographicRecord.title, BibliographicRecord.id)
        .offset(max(offset, 0))
        .limit(min(max(limit, 1), 100))
        .all()
    )
    return _add_notice_selection_fields(db, records), total, classified


def _normalised_external_data(
    data: Optional[dict[str, Any]], classified: CatalogInput, source: str
) -> Optional[dict[str, Any]]:
    if not data:
        return None
    result = dict(data)
    title = result.get("title")
    if not isinstance(title, str) or not title.strip():
        logger.info("Ignoring external catalog result without a title from %s", source)
        return None
    result["title"] = title.strip()
    reference_url = CATALOG_PROVIDER_DEFINITIONS[source].reference_url(result)
    if classified.normalized_identifier:
        result["isbn"] = classified.normalized_identifier
    if classified.identifier_type == "issn":
        result.pop("issn", None)
        result["medium_type"] = MediumType.PERIODIQUE.value
    elif result.get("issn") and not result.get("isbn"):
        result["isbn"] = f"issn:{result['issn']}"
        result["identifier_type"] = "issn"
        result["medium_type"] = MediumType.PERIODIQUE.value
    result["_source"] = source
    if reference_url:
        result["reference_url"] = reference_url
    return result


async def _call_source(
    source: str,
    classified: CatalogInput,
    timeout: int,
) -> Optional[dict[str, Any]] | list[dict[str, Any]]:
    async with asyncio.timeout(timeout):
        async with use_catalog_client(source) as client:
            if classified.kind == "text":
                return await client.search_by_text(classified.raw, timeout=timeout, limit=10)
            identifier = classified.identifier_value or ""
            identifier_type = classified.identifier_type or "isbn"
            definition = CATALOG_PROVIDER_DEFINITIONS[source]
            if identifier_type not in definition.identifier_types:
                raise ValidationError(
                    f"External source {source} does not search {identifier_type.upper()} values"
                )
            method = getattr(client, f"search_by_{identifier_type}", None)
            if not callable(method):
                raise ValidationError(
                    f"External source {source} does not implement {identifier_type.upper()} search"
                )
            return await method(identifier, timeout=timeout)


async def _lookup_external(
    source: str,
    classified: CatalogInput,
    timeout: int,
) -> dict[str, Any]:
    """Call one enabled provider and shape its result without database work."""
    started = time.perf_counter()
    try:
        data = await _call_source(source, classified, timeout)
    except Exception as exc:  # providers are optional and must not block manual entry
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        logger.warning("External catalog source %s failed: %s", source, exc)
        return {
            "status": "error",
            "source": source,
            "items": [],
            "total": 0,
            "input_type": classified.kind,
            "normalized_identifier": classified.normalized_identifier,
            "elapsed_ms": elapsed_ms,
            "error": str(exc) or type(exc).__name__,
        }

    elapsed_ms = round((time.perf_counter() - started) * 1000)
    if classified.kind == "text":
        items = [
            normalized
            for candidate in data or []
            if (normalized := _normalised_external_data(candidate, classified, source))
            and normalized.get("title")
        ]
        return {
            "status": "results" if items else "not_found",
            "source": source,
            "items": items[:10],
            "total": min(len(items), 10),
            "input_type": classified.kind,
            "normalized_identifier": classified.normalized_identifier,
            "elapsed_ms": elapsed_ms,
        }

    normalized = _normalised_external_data(data, classified, source)
    return {
        "status": "found" if normalized else "not_found",
        "source": source,
        "data": normalized,
        "items": [normalized] if normalized else [],
        "total": 1 if normalized else 0,
        "input_type": classified.kind,
        "normalized_identifier": classified.normalized_identifier,
        "elapsed_ms": elapsed_ms,
    }


async def lookup_notice_source(
    db: Session,
    query: str,
    source: str,
    *,
    include_external_on_local_match: bool = False,
) -> dict[str, Any]:
    """Perform one external source lookup, optionally alongside local matches.

    Identifier lookups normally stop at a local match to avoid unnecessary
    provider calls. Cataloging review can opt in to external alternatives while
    retaining its local candidates in the separate local-search response.
    Text lookups continue to return external candidates alongside local text
    matches.
    """
    source = source.strip().lower()
    if source not in EXTERNAL_SOURCES:
        raise ValidationError(f"Unknown external catalog source: {source}")

    local_items, local_total, classified = await run_in_threadpool(
        search_local_notices, db, query, limit=20
    )
    if local_total and classified.kind != "text" and not include_external_on_local_match:
        return {
            "status": "local",
            "source": "local",
            "items": local_items,
            "total": local_total,
            "input_type": classified.kind,
            "normalized_identifier": classified.normalized_identifier,
        }

    if source not in _capable_sources_for(classified):
        raise ValidationError(
            f"External source {source} is not applicable to {classified.kind} input"
        )

    if source not in external_sources_for(classified, db):
        return {
            "status": "disabled",
            "source": source,
            "items": [],
            "total": 0,
            "input_type": classified.kind,
            "normalized_identifier": classified.normalized_identifier,
        }

    enabled, timeout = await run_in_threadpool(_source_settings, db, source)
    if not enabled:
        return {
            "status": "disabled",
            "source": source,
            "items": [],
            "total": 0,
            "input_type": classified.kind,
            "normalized_identifier": classified.normalized_identifier,
        }

    return await _lookup_external(source, classified, timeout)


async def test_external_source(
    db: Session,
    source: str,
    query: Optional[str] = None,
) -> dict[str, Any]:
    """Make one explicit test request for the Settings screen."""
    source = source.strip().lower()
    if source not in EXTERNAL_SOURCES:
        raise ValidationError(f"Unknown external catalog source: {source}")
    value = (query or CATALOG_PROVIDER_DEFINITIONS[source].test_query).strip()
    classified = classify_catalog_input(value)
    if source not in _capable_sources_for(classified):
        raise ValidationError(f"Invalid test identifier for source {source}: {value}")
    enabled, timeout = await run_in_threadpool(_source_settings, db, source)
    if not enabled:
        return {"source": source, "status": "disabled", "ok": False}

    started = time.perf_counter()
    try:
        data = await _call_source(source, classified, timeout)
        status = "reachable" if data else "not_found"
        return {
            "source": source,
            "status": status,
            "ok": True,
            "found": bool(data),
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:
        return {
            "source": source,
            "status": "error",
            "ok": False,
            "error": str(exc) or type(exc).__name__,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
        }
