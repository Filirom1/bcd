"""Preview and apply external metadata enrichment for bibliographic records."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import HttpUrl, TypeAdapter, ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.schemas.cover_picker import CoverSelection
from src.bcd_api.schemas.notice_enrichment import (
    NoticeEnrichmentAppliedRecord,
    NoticeEnrichmentApplyRequest,
    NoticeEnrichmentApplyResponse,
    NoticeEnrichmentCandidate,
    NoticeEnrichmentField,
    NoticeEnrichmentFieldPreview,
    NoticeEnrichmentPreviewResponse,
    NoticeEnrichmentRecordPreview,
    NoticeEnrichmentRejectedField,
)
from src.bcd_api.services._catalog_utils import score_match, token_overlap
from src.bcd_api.services.catalog._serialization import decode_list, encode_record_lists
from src.bcd_api.services.catalog.cover_picker import (
    save_selected_cover,
    save_selected_enrichment_cover,
    snapshot_picker_settings,
)
from src.bcd_api.services.catalog.notice_lookup import source_settings
from src.bcd_api.services.external.catalog.configuration import (
    CATALOG_PROVIDER_DEFINITIONS,
    CATALOG_PROVIDER_IDS,
)
from src.bcd_api.services.external.catalog.registry import use_bulk_catalog_client
from src.bcd_api.utils.catalog_input import classify_catalog_input
from src.shared.constants import (
    NOTICE_ENRICHMENT_LOT_SIZE,
    BindingType,
)

logger = logging.getLogger(__name__)

_HTTP_URL_ADAPTER = TypeAdapter(HttpUrl)
PROVIDER_WORK_WINDOW = 8
TITLE_AUTHOR_MIN_SCORE = 0.75
LIST_FIELDS = {"authors", "illustrators", "keywords"}
SEARCHABLE_ENRICHMENT_FIELDS = set(NoticeEnrichmentField.__args__)
STRING_MAX_LENGTHS = {
    "subtitle": 500,
    "publisher": 200,
    "collection": 200,
    "series_number": 50,
    "language": 10,
    "country_code": 5,
    "dimensions": 50,
    "physical_size": 100,
    "external_links": 8192,
}
STRING_FIELDS = {
    "subtitle",
    "publisher",
    "collection",
    "series_number",
    "language",
    "country_code",
    "dimensions",
    "physical_size",
    "description",
    "external_links",
}
ProgressCallback = Callable[[dict[str, Any]], None] | None


def _report_progress(
    callback: ProgressCallback,
    phase: str,
    provider: str,
    status: str,
    **details: Any,
) -> None:
    if callback is not None:
        callback({"phase": phase, "provider": provider, "status": status, **details})


def _isbn13_key(value: str | None) -> str | None:
    """Return a validated ISBN-13 comparison key, including valid ISBN-10 values."""
    raw = re.sub(r"(?i)^\s*isbn\s*:\s*", "", value or "")
    normalized = re.sub(r"[^0-9Xx]", "", raw).upper()
    if re.fullmatch(r"\d{13}", normalized):
        if not normalized.startswith(("978", "979")):
            return None
        if (
            sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(normalized))
            % 10
        ):
            return None
        return normalized
    if not re.fullmatch(r"\d{9}[0-9X]", normalized):
        return None
    weighted_sum = sum(int(digit) * (10 - index) for index, digit in enumerate(normalized[:9]))
    check_value = 10 if normalized[-1] == "X" else int(normalized[-1])
    if (weighted_sum + check_value) % 11:
        return None
    base = "978" + normalized[:9]
    check13 = (
        10 - sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(base)) % 10
    ) % 10
    return f"{base}{check13}"


def _issn_key(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"[^0-9Xx]", "", value).upper()
    if len(digits) != 8 or not re.fullmatch(r"\d{7}[\dX]", digits):
        return None
    check = 10 if digits[-1] == "X" else int(digits[-1])
    if (sum(int(digit) * (8 - index) for index, digit in enumerate(digits[:7])) + check) % 11:
        return None
    return digits


def _valid_issn(value: str | None) -> bool:
    return _issn_key(value) is not None


def _empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return not value
    return False


def _decode_record_field(field: str, value: Any) -> Any:
    if field in LIST_FIELDS:
        return decode_list(value)
    if field == "external_links" and isinstance(value, str):
        return "\n".join(line.strip() for line in value.splitlines() if line.strip())
    return value


def _normalise_external_value(field: str, value: Any) -> Any:
    """Keep only usable metadata compatible with the BCD column."""
    if field == "binding_type":
        allowed = {binding.value for binding in BindingType}
        return value if isinstance(value, str) and value in allowed else None
    if field in LIST_FIELDS:
        if not isinstance(value, (list, tuple)):
            return None
        cleaned = list(
            dict.fromkeys(item.strip() for item in value if isinstance(item, str) and item.strip())
        )
        return cleaned or None
    if field in {"publication_year", "page_count"}:
        if isinstance(value, bool):
            return None
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        if isinstance(value, float) and not value.is_integer():
            return None
        if field == "publication_year" and not 1000 <= number <= 2100:
            return None
        if field == "page_count" and number <= 0:
            return None
        return number
    if field == "has_illustrations":
        return value if isinstance(value, bool) else None
    if field in STRING_FIELDS:
        if not isinstance(value, str) or not value.strip():
            return None
        normalized = value.strip()
        if len(normalized) > STRING_MAX_LENGTHS.get(field, len(normalized)):
            return None
        if field == "external_links":
            links = list(
                dict.fromkeys(
                    line.strip() for line in normalized.splitlines() if line.strip()
                )
            )
            if not links or any(not _valid_external_link(link) for link in links):
                return None
            return "\n".join(links)
        return normalized
    return None


def _valid_external_link(value: str) -> bool:
    """Return whether a link is an absolute credential-free HTTP(S) URL."""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
    )


def _load_records(db: Session, record_ids: list[int]) -> list[dict[str, Any]]:
    records = (
        db.query(BibliographicRecord)
        .filter(BibliographicRecord.id.in_(record_ids))
        .order_by(BibliographicRecord.id)
        .all()
    )
    return [
        {
            "record_id": record.id,
            "title": record.title or "",
            "identifier": record.isbn,
            "authors": decode_list(record.authors),
            "values": {
                field: _decode_record_field(field, getattr(record, field))
                for field in NoticeEnrichmentField.__args__
            },
        }
        for record in records
    ]


def _load_source_settings(db: Session) -> dict[str, tuple[bool, int]]:
    return {source: source_settings(db, source) for source in CATALOG_PROVIDER_IDS}


def _providers_for_identifier(
    identifier_type: str | None,
    provider_order: list[str] | None = None,
) -> list[str]:
    ordered_sources = provider_order or list(CATALOG_PROVIDER_IDS)
    return [
        source
        for source in ordered_sources
        if source in CATALOG_PROVIDER_DEFINITIONS
        and (
            identifier_type is None
            or identifier_type in CATALOG_PROVIDER_DEFINITIONS[source].identifier_types
        )
    ]


def _load_catalog_provider_order(db: Session) -> list[str]:
    from ..external.catalog.configuration import effective_provider_order

    system_settings = db.query(SystemSettings).filter(SystemSettings.id == 1).first()
    return effective_provider_order(system_settings)


def _load_cover_source_settings(db: Session) -> dict[str, bool]:
    system_settings = db.query(SystemSettings).filter(SystemSettings.id == 1).first()
    picker_settings = snapshot_picker_settings(system_settings)
    from ..external.catalog.configuration import effective_provider_settings

    provider_settings = effective_provider_settings(system_settings)
    return {
        source: bool(provider_settings[source]["enabled"])
        and all(bool(picker_settings.get(field, True)) for field in provider.cover_setting_fields)
        for source, provider in CATALOG_PROVIDER_DEFINITIONS.items()
        if provider.cover_resolver_method or provider.cover_setting_fields
    }


def _load_cover_apply_context(db: Session, request: NoticeEnrichmentApplyRequest):
    record_ids = [item.record_id for item in request.records]
    records = db.query(BibliographicRecord).filter(BibliographicRecord.id.in_(record_ids)).all()
    system_settings = db.query(SystemSettings).filter(SystemSettings.id == 1).first()
    context = {
        record.id: {
            "isbn": record.isbn,
            "cover_image": record.cover_image,
            "title": record.title or "",
            "authors": decode_list(record.authors),
        }
        for record in records
    }
    provider_settings = snapshot_picker_settings(system_settings)
    db.rollback()
    return provider_settings, context


def _records_by_identifier(
    records: list[dict[str, Any]],
) -> tuple[dict[str, list[int]], dict[str, list[int]], set[int]]:
    isbn_ids: dict[str, list[int]] = defaultdict(list)
    issn_ids: dict[str, list[int]] = defaultdict(list)
    invalid: set[int] = set()
    for record in records:
        classification = classify_catalog_input(str(record["identifier"] or ""))
        record_id = record["record_id"]
        if classification.identifier_type == "isbn":
            key = _isbn13_key(classification.identifier_value)
            if key:
                isbn_ids[key].append(record_id)
            else:
                invalid.add(record_id)
        elif classification.identifier_type == "issn" and _issn_key(
            classification.identifier_value
        ):
            issn_ids[_issn_key(classification.identifier_value)].append(record_id)
        else:
            invalid.add(record_id)
    return isbn_ids, issn_ids, invalid


def _map_notices_to_isbns(records: list[dict], requested: set[str]) -> dict[str, dict]:
    found = {}
    for notice in records:
        identifiers = notice.get("isbns") or [notice.get("isbn")]
        if isinstance(identifiers, str):
            identifiers = [identifiers]
        if not notice.get("title"):
            continue
        for identifier in identifiers:
            key = _isbn13_key(str(identifier or ""))
            if key in requested and key not in found:
                matched_notice = dict(notice)
                matched_notice["_matched_isbn"] = key
                found[key] = matched_notice
    return found


async def _attach_provider_cover_urls(
    source: str, client, notices: list[dict], timeout: int
) -> None:
    provider = CATALOG_PROVIDER_DEFINITIONS[source]
    if not provider.cover_resolver_method or not provider.cover_resolver_identifier_field:
        return
    resolver = getattr(client, provider.cover_resolver_method, None)
    if not callable(resolver):
        return

    notices_by_identifier: dict[str, list[dict]] = defaultdict(list)
    for notice in notices:
        identifier = str(notice.get(provider.cover_resolver_identifier_field) or "")
        if identifier and not notice.get("cover_url"):
            notices_by_identifier[identifier].append(notice)
    if not notices_by_identifier:
        return

    concurrency = max(1, min(int(getattr(client, "max_concurrency", 2)), 4))
    semaphore = asyncio.Semaphore(concurrency)

    async def resolve(identifier: str) -> tuple[str, str | None]:
        async with semaphore:
            return identifier, await resolver(identifier, timeout=timeout)

    for identifier, cover_url in await asyncio.gather(
        *(resolve(identifier) for identifier in notices_by_identifier)
    ):
        if cover_url:
            for notice in notices_by_identifier[identifier]:
                notice["cover_url"] = cover_url


async def _find_isbn_notices(
    isbn_keys: list[str],
    settings_by_source: dict[str, tuple[bool, int]],
    progress_callback: ProgressCallback = None,
    *,
    cover_sources_enabled: dict[str, bool] | None = None,
    provider_order: list[str] | None = None,
) -> tuple[dict[str, list[tuple[dict, str]]], dict[str, str], set[str], dict[str, set[str]]]:
    notices: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    errors: dict[str, str] = {}
    failed_providers: dict[str, set[str]] = defaultdict(set)
    requested = list(dict.fromkeys(isbn_keys))
    if not requested:
        return notices, errors, set(), {}
    applicable = _providers_for_identifier("isbn", provider_order)
    providers = [source for source in applicable if settings_by_source.get(source, (False, 0))[0]]
    if not providers:
        return notices, errors, set(requested), {}

    async def search_provider(source: str):
        timeout = settings_by_source[source][1]
        _report_progress(progress_callback, "identifier", source, "searching", total=len(requested))
        try:
            async with use_bulk_catalog_client(source) as client:
                results = await client.search_many(
                    requested, batch_size=len(requested), timeout=timeout
                )
                found = _map_notices_to_isbns(results, set(requested))
                if (cover_sources_enabled or {}).get(source, False):
                    await _attach_provider_cover_urls(source, client, list(found.values()), timeout)
                provider_errors = {}
        except Exception as exc:
            logger.warning(
                "%s ISBN enrichment failed for %d ISBN(s): %s", source, len(requested), exc
            )
            found = {}
            provider_errors = {isbn: str(exc) or type(exc).__name__ for isbn in requested}

        _report_progress(
            progress_callback,
            "identifier",
            source,
            "found" if found else "error" if provider_errors else "not_found",
            completed=len(requested),
            total=len(requested),
            found=len(found),
            errors=len(provider_errors),
            error="; ".join(dict.fromkeys(provider_errors.values())) or None,
        )
        return found, provider_errors

    results = await asyncio.gather(*(search_provider(source) for source in providers))
    for source, (found, provider_errors) in zip(providers, results):
        for isbn, notice in found.items():
            notices[isbn].append((notice, source))
        for isbn, error in provider_errors.items():
            failed_providers[isbn].add(source)
            errors[isbn] = f"{errors.get(isbn, '')}; {source}: {error}".strip("; ")

    return notices, errors, set(), dict(failed_providers)


async def _find_issn_notices(
    issn_keys: list[str],
    settings_by_source: dict[str, tuple[bool, int]],
    progress_callback: ProgressCallback = None,
    provider_order: list[str] | None = None,
) -> tuple[dict[str, list[tuple[dict, str]]], dict[str, str], set[str], dict[str, set[str]]]:
    notices = {}
    errors = {}
    if not issn_keys:
        return notices, errors, set(), {}
    applicable = _providers_for_identifier("issn", provider_order)
    providers = [source for source in applicable if settings_by_source.get(source, (False, 0))[0]]
    if not providers:
        return notices, errors, set(issn_keys), {}
    failed_providers: dict[str, set[str]] = defaultdict(set)

    async def search_provider(source: str):
        timeout = settings_by_source[source][1]
        _report_progress(progress_callback, "identifier", source, "searching", total=len(issn_keys))
        provider_notices = {}
        provider_errors = {}
        try:
            async with use_bulk_catalog_client(source) as client:
                method = getattr(client, "search_by_issn", None)
                if not callable(method):
                    raise ValueError(f"Provider {source} does not implement ISSN search")

                async def lookup(issn: str):
                    try:
                        return issn, await method(issn, timeout=timeout), None
                    except Exception as exc:
                        return issn, None, str(exc) or type(exc).__name__

                results = []
                for offset in range(0, len(issn_keys), PROVIDER_WORK_WINDOW):
                    results.extend(
                        await asyncio.gather(
                            *(
                                lookup(issn)
                                for issn in issn_keys[offset : offset + PROVIDER_WORK_WINDOW]
                            )
                        )
                    )
            for issn, notice, error in results:
                if error:
                    provider_errors[issn] = error
                    continue
                returned_issn = _issn_key(str((notice or {}).get("issn") or ""))
                if notice and notice.get("title") and returned_issn == _issn_key(issn):
                    provider_notices[issn] = notice
        except Exception as exc:
            logger.warning("Unable to open %s enrichment client: %s", source, exc)
            provider_errors = {issn: str(exc) or type(exc).__name__ for issn in issn_keys}
        _report_progress(
            progress_callback,
            "identifier",
            source,
            "found" if provider_notices else "error" if provider_errors else "not_found",
            completed=len(issn_keys),
            total=len(issn_keys),
            found=len(provider_notices),
            errors=len(provider_errors),
            error="; ".join(dict.fromkeys(provider_errors.values())) or None,
        )
        return provider_notices, provider_errors

    results = await asyncio.gather(*(search_provider(source) for source in providers))
    for source, (provider_notices, provider_errors) in zip(providers, results):
        for issn, notice in provider_notices.items():
            notices.setdefault(issn, []).append((notice, source))
        for issn, error in provider_errors.items():
            errors[issn] = f"{errors.get(issn, '')}; {source}: {error}".strip("; ")
            failed_providers[issn].add(source)
    return notices, errors, set(), dict(failed_providers)


def _author_last_name(authors: list[str]) -> str | None:
    if not authors:
        return None
    first_author = next(
        (author.strip() for author in authors if isinstance(author, str) and author.strip()), ""
    )
    if not first_author:
        return None
    if "," in first_author:
        return first_author.split(",", 1)[0].strip() or None
    return first_author.split()[-1]


def _candidate_identifier(candidate: dict) -> str | None:
    return candidate.get("_matched_isbn") or candidate.get("isbn") or candidate.get("issn")


def _candidate_reference_url(source: str, candidate: dict) -> str | None:
    """Build a stable public record URL from a provider control identifier."""
    provider = CATALOG_PROVIDER_DEFINITIONS.get(source)
    return provider.reference_url(candidate) if provider else None


def _normalise_cover_url(value: Any) -> str | None:
    """Keep only absolute HTTP(S) cover URLs suitable for browser previews."""
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip()
    try:
        parsed = urlsplit(candidate)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        return str(_HTTP_URL_ADAPTER.validate_python(candidate))
    except (ValueError, ValidationError):
        return None


def _candidate_score(record: dict, candidate: dict, author_last_name: str) -> float:
    found_authors = candidate.get("authors") or []
    if isinstance(found_authors, str):
        found_authors = [found_authors]
    found_authors_text = " ".join(str(author) for author in found_authors)
    if token_overlap(author_last_name, found_authors_text) < 0.5:
        return 0.0
    return score_match(
        str(record.get("title") or ""),
        author_last_name,
        str(candidate.get("title") or ""),
        found_authors_text,
    )


def _candidate_id(source: str, criterion: str, candidate: dict, index: int) -> str:
    identity = "|".join(
        (
            source,
            criterion,
            str(_candidate_identifier(candidate) or ""),
            str(candidate.get("title") or ""),
            str(index),
        )
    )
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:12]
    return f"{source}:{criterion}:{digest}"


def _build_candidate(
    record: dict,
    external: dict,
    source: str,
    criterion: str,
    score: float,
    fields: list[str],
    candidate_index: int,
    cover_sources_enabled: dict[str, bool] | None = None,
) -> NoticeEnrichmentCandidate | None:
    cover_sources_enabled = cover_sources_enabled or {}
    title = str(external.get("title") or "").strip()
    if not title:
        return None
    external_identifier = _candidate_identifier(external)
    reference_url = _candidate_reference_url(source, external)
    cover_url = _normalise_cover_url(external.get("cover_url"))
    cover_source_enabled = cover_sources_enabled.get(source, False)
    values = {}
    for field in fields:
        current = record["values"].get(field)
        if field == "cover_image":
            proposed = cover_url if cover_source_enabled else None
        elif field == "external_links":
            proposed = _normalise_external_value(field, reference_url)
        else:
            proposed = _normalise_external_value(field, external.get(field))
        if not _empty(proposed):
            values[field] = NoticeEnrichmentFieldPreview(
                current=current,
                proposed=proposed,
                source=source,
                identifier_type=criterion,
                match_score=round(max(0.0, min(score, 1.0)), 3),
            )
    if not values and not reference_url:
        return None
    authors = external.get("authors") or []
    if isinstance(authors, str):
        authors = [authors]
    return NoticeEnrichmentCandidate(
        candidate_id=_candidate_id(source, criterion, external, candidate_index),
        title=title,
        title_language=external.get("title_language"),
        authors=[str(author) for author in authors if str(author).strip()],
        publication_year=_normalise_external_value(
            "publication_year", external.get("publication_year")
        ),
        external_identifier=external_identifier,
        reference_url=reference_url,
        cover_url=cover_url,
        source=source,
        catalog_protocol=external.get("catalog_protocol"),
        fields=values,
        field_count=len(values),
    )


async def _search_title_author_source(
    source: str,
    records: list[dict],
    timeout: int,
    progress_callback: ProgressCallback = None,
    *,
    cover_enabled: bool = False,
) -> tuple[dict[int, list[dict]], dict[int, str]]:
    """Search one source for bounded local title/author query records."""
    candidates: dict[int, list[dict]] = defaultdict(list)
    errors: dict[int, str] = {}
    _report_progress(
        progress_callback,
        "title_author",
        source,
        "searching",
        total=len(records),
    )
    try:
        async with use_bulk_catalog_client(source) as client:

            async def lookup(record: dict):
                author_last_name = _author_last_name(record.get("authors") or [])
                try:
                    results = await client.search_by_title_author(
                        str(record.get("title") or ""), author_last_name or "", timeout=timeout
                    )
                    return record["record_id"], results or [], None
                except Exception as exc:
                    return record["record_id"], [], str(exc) or type(exc).__name__

            for offset in range(0, len(records), PROVIDER_WORK_WINDOW):
                results = await asyncio.gather(
                    *(lookup(record) for record in records[offset : offset + PROVIDER_WORK_WINDOW])
                )
                for record_id, found, error in results:
                    candidates[record_id].extend(found)
                    if error:
                        errors[record_id] = f"{errors.get(record_id, '')}; {source}: {error}".strip(
                            "; "
                        )
            if cover_enabled:
                await _attach_provider_cover_urls(
                    source,
                    client,
                    [notice for notices in candidates.values() for notice in notices],
                    timeout,
                )
    except Exception as exc:
        error = str(exc) or type(exc).__name__
        for record in records:
            errors[record["record_id"]] = (
                f"{errors.get(record['record_id'], '')}; {source}: {error}".strip("; ")
            )
    found_count = sum(len(items) for items in candidates.values())
    _report_progress(
        progress_callback,
        "title_author",
        source,
        "found" if found_count else "error" if errors else "not_found",
        completed=len(records),
        total=len(records),
        found=found_count,
        errors=len(errors),
        error="; ".join(dict.fromkeys(errors.values())) or None,
    )
    return candidates, errors


def _title_author_sources(
    identifier_type: str | None,
    settings_by_source: dict[str, tuple[bool, int]],
    provider_order: list[str] | None = None,
) -> list[str]:
    return [
        source
        for source in _providers_for_identifier(identifier_type, provider_order)
        if CATALOG_PROVIDER_DEFINITIONS[source].supports_text_search
        and settings_by_source.get(source, (False, 0))[0]
    ]


def _same_candidate_document(
    left: NoticeEnrichmentCandidate, right: NoticeEnrichmentCandidate
) -> bool:
    if left.source != right.source or not left.external_identifier or not right.external_identifier:
        return False
    left_input = classify_catalog_input(left.external_identifier)
    right_input = classify_catalog_input(right.external_identifier)
    if left_input.identifier_type != right_input.identifier_type:
        return False
    if left_input.identifier_type == "isbn":
        return _isbn13_key(left_input.identifier_value) == _isbn13_key(right_input.identifier_value)
    if left_input.identifier_type == "issn":
        return _issn_key(left_input.identifier_value) == _issn_key(right_input.identifier_value)
    return False


def _candidate_rank(
    candidate: NoticeEnrichmentCandidate,
    preferred_fields: list[str] | None = None,
    provider_order: list[str] | None = None,
) -> tuple:
    score = max(field.match_score for field in candidate.fields.values())
    criterion = next(iter(candidate.fields.values())).identifier_type
    criterion_priority = 0 if criterion in {"isbn", "issn"} else 1
    preferred = set(preferred_fields or [])
    provided_preferred_count = len(preferred.intersection(candidate.fields))
    satisfies_all_preferences = bool(preferred) and provided_preferred_count == len(preferred)
    priority = {source: index for index, source in enumerate(provider_order or [])}
    return (
        -int(satisfies_all_preferences),
        -provided_preferred_count,
        -score,
        -candidate.field_count,
        criterion_priority,
        priority.get(candidate.source, 99),
        candidate.candidate_id,
    )


async def preview_notice_enrichment(
    db: Session,
    record_ids: list[int],
    fields: list[str],
    progress_callback: ProgressCallback = None,
    preferred_fields: list[str] | None = None,
    providers: list[str] | None = None,
    use_identifiers: bool = True,
    use_title_author: bool = True,
    minimum_match_score: float = TITLE_AUTHOR_MIN_SCORE,
) -> NoticeEnrichmentPreviewResponse:
    """Fetch candidates using the selected identifier and/or title-author methods."""
    if len(record_ids) > NOTICE_ENRICHMENT_LOT_SIZE:
        raise ValueError(
            f"This preview lot exceeds the fixed limit of {NOTICE_ENRICHMENT_LOT_SIZE} notices"
        )
    if not use_identifiers and not use_title_author:
        raise ValueError("At least one search method must be enabled")
    if not 0.5 <= minimum_match_score <= 1.0:
        raise ValueError("minimum_match_score must be between 0.5 and 1.0")
    preferred_fields = list(dict.fromkeys(preferred_fields or []))
    settings = await run_in_threadpool(_load_source_settings, db)
    provider_order = await run_in_threadpool(_load_catalog_provider_order, db)
    if providers is not None:
        selected_providers = set(providers)
        settings = {
            source: (enabled and source in selected_providers, timeout)
            for source, (enabled, timeout) in settings.items()
        }
    cover_sources_enabled = await run_in_threadpool(_load_cover_source_settings, db)
    records = await run_in_threadpool(_load_records, db, record_ids)
    # Provider I/O must not hold a database transaction or pooled connection.
    await run_in_threadpool(db.rollback)
    by_id = {record["record_id"]: record for record in records}
    records = [by_id[record_id] for record_id in record_ids if record_id in by_id]

    isbn_ids, issn_ids, invalid_ids = _records_by_identifier(records)
    isbn_keys = list(isbn_ids)
    issn_keys = list(issn_ids)

    if use_identifiers:
        if isbn_keys:
            for provider in _providers_for_identifier("isbn", provider_order):
                enabled = settings[provider][0]
                _report_progress(
                    progress_callback,
                    "identifier",
                    provider,
                    "waiting" if enabled else "disabled",
                    total=len(isbn_keys),
                )
        if issn_keys:
            for provider in _providers_for_identifier("issn", provider_order):
                enabled = settings.get(provider, (False, 0))[0]
                _report_progress(
                    progress_callback,
                    "identifier",
                    provider,
                    "waiting" if enabled else "disabled",
                    total=len(issn_keys),
                )

        (
            (isbn_notices, isbn_errors, disabled_isbns, isbn_failed_providers),
            (issn_notices, issn_errors, disabled_issns, issn_failed_providers),
        ) = await asyncio.gather(
            _find_isbn_notices(
                isbn_keys,
                settings,
                progress_callback,
                cover_sources_enabled=cover_sources_enabled,
                provider_order=provider_order,
            ),
            _find_issn_notices(
                issn_keys, settings, progress_callback, provider_order=provider_order
            ),
        )
    else:
        isbn_notices, isbn_errors, disabled_isbns, isbn_failed_providers = {}, {}, set(), {}
        issn_notices, issn_errors, disabled_issns, issn_failed_providers = {}, {}, set(), {}
    identifier_errors = {**isbn_errors, **issn_errors}
    disabled_keys = disabled_isbns | disabled_issns
    record_to_key = {
        record_id: key for key, ids in (*isbn_ids.items(), *issn_ids.items()) for record_id in ids
    }
    provider_failures_by_key = {**isbn_failed_providers, **issn_failed_providers}
    failed_providers_by_record = {
        record_id: provider_failures_by_key.get(key, set())
        for record_id, key in record_to_key.items()
    }
    issn_record_ids = {record_id for ids in issn_ids.values() for record_id in ids}
    lookup_errors: dict[int, str] = {}
    disabled_record_ids = set()
    for key, ids in (*isbn_ids.items(), *issn_ids.items()):
        if key in identifier_errors:
            for record_id in ids:
                lookup_errors[record_id] = identifier_errors[key]
        if key in disabled_keys:
            disabled_record_ids.update(ids)

    candidates_by_record: dict[int, list[NoticeEnrichmentCandidate]] = defaultdict(list)
    exact_field_names: dict[int, set[str]] = defaultdict(set)
    for record in records:
        record_id = record["record_id"]
        key = record_to_key.get(record_id)
        if not key:
            continue
        if record_id in issn_record_ids:
            exact_matches = issn_notices.get(key, [])
        else:
            exact_matches = isbn_notices.get(key, [])
        criterion = "issn" if record_id in issn_record_ids else "isbn"
        exact_field_sets = []
        for candidate_index, (external, source) in enumerate(exact_matches):
            exact_candidate = _build_candidate(
                record,
                external,
                source,
                criterion,
                1.0,
                fields,
                candidate_index,
                cover_sources_enabled,
            )
            if exact_candidate:
                candidates_by_record[record_id].append(exact_candidate)
                exact_field_sets.append(set(exact_candidate.fields))
        if exact_field_sets:
            exact_field_names[record_id] = max(exact_field_sets, key=len)

    fallback_records_by_source: dict[str, list[dict]] = defaultdict(list)
    low_confidence_ids: set[int] = set()
    no_author_ids: set[int] = set()
    for record in records:
        record_id = record["record_id"]
        if not use_title_author:
            continue
        searchable_fields = set(fields) & SEARCHABLE_ENRICHMENT_FIELDS
        if searchable_fields <= exact_field_names.get(record_id, set()):
            continue
        classification = classify_catalog_input(str(record["identifier"] or ""))
        author = _author_last_name(record.get("authors") or [])
        if not str(record.get("title") or "").strip() or not author:
            no_author_ids.add(record_id)
            continue
        for source in _title_author_sources(
            classification.identifier_type, settings, provider_order
        ):
            if source not in failed_providers_by_record.get(record_id, set()):
                fallback_records_by_source[source].append(record)

    for source, fallback_records in fallback_records_by_source.items():
        _report_progress(
            progress_callback,
            "title_author",
            source,
            "waiting",
            total=len(fallback_records),
        )
    fallback_sources = list(fallback_records_by_source.items())
    provider_outputs = await asyncio.gather(
        *(
            _search_title_author_source(
                source,
                fallback_records,
                settings[source][1],
                progress_callback,
                cover_enabled=cover_sources_enabled.get(source, False),
            )
            for source, fallback_records in fallback_sources
        )
    )
    for (source, fallback_records), (provider_results, provider_errors) in zip(
        fallback_sources, provider_outputs
    ):
        for record in fallback_records:
            record_id = record["record_id"]
            author = _author_last_name(record.get("authors") or []) or ""
            for candidate_index, external in enumerate(provider_results.get(record_id, [])):
                score = _candidate_score(record, external, author)
                if score < minimum_match_score:
                    low_confidence_ids.add(record_id)
                    continue
                candidate = _build_candidate(
                    record,
                    external,
                    source,
                    "title_author",
                    score,
                    fields,
                    candidate_index,
                    cover_sources_enabled,
                )
                if not candidate:
                    continue
                if any(
                    _same_candidate_document(existing, candidate)
                    for existing in candidates_by_record[record_id]
                ):
                    continue
                candidates_by_record[record_id].append(candidate)
            if record_id in provider_errors:
                lookup_errors[record_id] = (
                    f"{lookup_errors.get(record_id, '')}; {provider_errors[record_id]}".strip("; ")
                )

    results = []
    for record in records:
        record_id = record["record_id"]
        candidates = sorted(
            candidates_by_record.get(record_id, []),
            key=lambda candidate: _candidate_rank(candidate, preferred_fields, provider_order),
        )
        if candidates:
            status = "found"
        elif use_identifiers and record_id in invalid_ids:
            status = "invalid_identifier"
        elif record_id in no_author_ids:
            status = "no_author"
        elif record_id in disabled_record_ids:
            status = "disabled"
        elif record_id in lookup_errors:
            status = "error"
        elif record_id in low_confidence_ids:
            status = "low_confidence"
        else:
            status = "no_candidates"
        results.append(
            NoticeEnrichmentRecordPreview(
                record_id=record_id,
                title=record["title"],
                identifier=record["identifier"],
                current_cover_image=record["values"].get("cover_image"),
                status=status,
                candidates=candidates,
                selected_candidate_id=candidates[0].candidate_id if candidates else None,
                error=lookup_errors.get(record_id) if not candidates else None,
            )
        )

    results_by_id = {result.record_id: result for result in results}
    for missing_id in record_ids:
        if missing_id not in results_by_id:
            results_by_id[missing_id] = NoticeEnrichmentRecordPreview(
                record_id=missing_id,
                title="",
                status="missing_record",
                error="Bibliographic record not found",
            )

    return NoticeEnrichmentPreviewResponse(
        requested_records=len(record_ids),
        records=[results_by_id[record_id] for record_id in record_ids],
    )


def _apply_approved_enrichment(
    db: Session,
    request: NoticeEnrichmentApplyRequest,
    saved_covers: dict[int, Path] | None = None,
) -> NoticeEnrichmentApplyResponse:
    saved_covers = saved_covers or {}
    if len(request.records) > NOTICE_ENRICHMENT_LOT_SIZE:
        raise ValueError(
            f"This apply lot exceeds the fixed limit of {NOTICE_ENRICHMENT_LOT_SIZE} notices"
        )
    record_ids = [record.record_id for record in request.records]
    records = {
        record.id: record
        for record in db.query(BibliographicRecord)
        .filter(BibliographicRecord.id.in_(record_ids))
        .all()
    }
    records_by_id = {item.record_id: item for item in request.records}
    updated_records = set()
    fields_updated = 0
    records_not_found = 0
    fields_skipped_changed = 0
    fields_skipped_existing = 0
    changed_record_ids = set()
    rejected = []
    applied_records = []

    try:
        for record_id, approved in records_by_id.items():
            record = records.get(record_id)
            if record is None:
                records_not_found += 1
                continue
            record_changed = False
            applied_values = {}
            for field, update in approved.values.items():
                current = _decode_record_field(field, getattr(record, field))
                has_snapshot = "expected_current" in update.model_fields_set
                if not has_snapshot:
                    if update.apply_mode == "overwrite":
                        rejected.append(
                            NoticeEnrichmentRejectedField(
                                record_id=record_id,
                                field=field,
                                reason="missing_snapshot",
                            )
                        )
                        continue
                elif current != update.expected_current:
                    fields_skipped_changed += 1
                    changed_record_ids.add(record_id)
                    continue
                if update.apply_mode == "fill_missing" and not _empty(current):
                    fields_skipped_existing += 1
                    continue
                if field == "cover_image":
                    cover_path = saved_covers.get(record_id)
                    if cover_path is None:
                        rejected.append(
                            NoticeEnrichmentRejectedField(
                                record_id=record_id,
                                field=field,
                                reason="cover_download_failed",
                            )
                        )
                        continue
                    value = cover_path.name
                else:
                    value = _normalise_external_value(field, update.value)
                if _empty(value):
                    rejected.append(
                        NoticeEnrichmentRejectedField(
                            record_id=record_id,
                            field=field,
                            reason="invalid_value",
                        )
                    )
                    continue
                setattr(record, field, encode_record_lists({field: value})[field])
                applied_values[field] = value
                fields_updated += 1
                record_changed = True
            if record_changed:
                updated_records.add(record_id)
                applied_records.append(
                    NoticeEnrichmentAppliedRecord(record_id=record_id, values=applied_values)
                )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return NoticeEnrichmentApplyResponse(
        records_updated=len(updated_records),
        fields_updated=fields_updated,
        records_not_found=records_not_found,
        fields_skipped_changed=fields_skipped_changed,
        fields_skipped_existing=fields_skipped_existing,
        rejected=rejected,
        applied=applied_records,
        records_skipped_changed=len(changed_record_ids),
    )


async def apply_notice_enrichment(
    db: Session,
    request: NoticeEnrichmentApplyRequest,
) -> NoticeEnrichmentApplyResponse:
    """Apply an authenticated UI approval only while field snapshots still match.

    Provider, identifier, score, and candidate ID values are descriptive client-supplied
    provenance labels, not authorization evidence. The service validates field names,
    values, policy, and current-value snapshots before updating; approval itself is the
    user's confirmation in the client review step.
    """
    approved_covers = {
        item.record_id: item.values["cover_image"]
        for item in request.records
        if "cover_image" in item.values
    }
    if not approved_covers:
        return await run_in_threadpool(_apply_approved_enrichment, db, request)

    provider_settings, current_values = await run_in_threadpool(
        _load_cover_apply_context, db, request
    )

    async def download_cover(record_id, update):
        snapshot = current_values.get(record_id)
        if snapshot is None:
            return record_id, None
        current_cover = snapshot["cover_image"]
        if current_cover != update.expected_current:
            return record_id, None
        if update.apply_mode == "fill_missing" and not _empty(current_cover):
            return record_id, None
        try:
            cover_identifier = update.cover_selection.identifier
            if (
                update.cover_selection.identifier_type == "isbn"
                and cover_identifier
                and _isbn13_key(cover_identifier)
            ):
                selected_cover = CoverSelection(
                    source=update.cover_selection.source,
                    identifier=cover_identifier,
                    cover_url=update.cover_selection.cover_url,
                )
                saved_path = await save_selected_cover(
                    record_id,
                    snapshot["isbn"] or "",
                    selected_cover,
                    provider_settings,
                )
            else:
                saved_path = await save_selected_enrichment_cover(
                    record_id,
                    snapshot["title"],
                    _author_last_name(snapshot["authors"]) or "",
                    update.cover_selection,
                    provider_settings,
                )
            return record_id, saved_path
        except Exception as exc:
            logger.warning(
                "Bulk enrichment cover download failed for record %s from %s: %s",
                record_id,
                update.source,
                type(exc).__name__,
            )
            return record_id, None

    download_results = await asyncio.gather(
        *(download_cover(record_id, update) for record_id, update in approved_covers.items())
    )
    saved_covers = {record_id: path for record_id, path in download_results if path is not None}
    try:
        result = await run_in_threadpool(
            _apply_approved_enrichment,
            db,
            request,
            saved_covers,
        )
    except Exception:
        for path in saved_covers.values():
            await asyncio.to_thread(path.unlink, missing_ok=True)
        raise

    applied_cover_names = {
        values.get("cover_image")
        for applied in result.applied
        if (values := applied.values).get("cover_image")
    }
    for path in saved_covers.values():
        if path.name not in applied_cover_names:
            await asyncio.to_thread(path.unlink, missing_ok=True)
    return result
