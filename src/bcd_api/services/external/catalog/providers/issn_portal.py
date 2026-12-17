"""ISSN Portal client using its negotiated JSON-LD record representation."""

from __future__ import annotations

import logging
import re
from typing import Optional

import httpx
from marc_records import normalize_iso639_2, normalize_issn

from src.shared.catalog_providers import CatalogProviderDefinition
from src.shared.constants import MediumType

from ..client import AsyncHTTPProviderClient

logger = logging.getLogger(__name__)

ISSN_PORTAL_URL = "https://portal.issn.org/resource/ISSN/{issn}"

CATALOG_PROVIDER = CatalogProviderDefinition(
    source="issn_portal",
    default_timeout=5,
    default_enabled_languages=frozenset(),
    identifier_types=frozenset({"issn"}),
    default_identifier_types=frozenset({"issn"}),
    profile_id="issn_portal",
    label_key="cataloging.source_issn_portal",
    coverage_label="International",
    test_query="1297-8671",
    supports_text_search=False,
    control_identifier_field="issn",
    control_identifier_pattern=r"\d{4}-\d{3}[0-9X]",
    reference_url_template="https://portal.issn.org/resource/ISSN/{identifier}",
)


def _text(value) -> Optional[str]:
    """Unwrap the common JSON-LD literal forms returned by the ISSN Portal."""
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        return _text(
            value.get("@value")
            or value.get("value")
            or value.get("name")
            or value.get("mainTitle")
        )
    if isinstance(value, list):
        return next((parsed for item in value if (parsed := _text(item))), None)
    return None


def _publication_year(payload: dict) -> Optional[int]:
    for field in ("publicationYear", "datePublished", "publicationDate", "dateIssued"):
        value = _text(payload.get(field))
        match = re.search(r"\b(?:1\d{3}|20\d{2}|2100)\b", value or "")
        if match:
            return int(match.group(0))
    return None


def _language(payload: dict) -> Optional[str]:
    value = payload.get("inLanguage") or payload.get("language")
    if isinstance(value, dict):
        value = value.get("@id") or value.get("id") or _text(value)
    raw = str(value or "").strip()
    if not raw:
        return None
    code = re.split(r"[/#]", raw)[-1].split("-", 1)[0].lower()
    if code in {"und", "mul", "zxx"}:
        return None
    return normalize_iso639_2(code)


def _country_code(payload: dict) -> Optional[str]:
    spatial = payload.get("spatial")
    values = spatial if isinstance(spatial, list) else [spatial]
    for value in values:
        raw = str(value or "")
        match = re.search(r"iso:code:3166:([A-Za-z]{2})$", raw)
        if match:
            return match.group(1).upper()
        match = re.search(r"/countries/([A-Za-z]{2})\.html(?:$|[?#])", raw)
        if match:
            return match.group(1).upper()
    return None


def _record_issn(payload: dict) -> Optional[str]:
    identified_by = payload.get("identifiedBy")
    candidates = [
        payload.get("identifier"),
        payload.get("issnBibo"),
        payload.get("issnSchema"),
        (
            identified_by.get("#ISSN", {}).get("value")
            if isinstance(identified_by, dict)
            else None
        ),
    ]
    return next(
        (value for item in candidates if (value := normalize_issn(str(item or "")))),
        None,
    )


def _parse_record(payload: object, requested_issn: str) -> Optional[dict]:
    if not isinstance(payload, dict):
        return None
    record_issn = _record_issn(payload)
    if record_issn != requested_issn:
        return None
    title = _text(payload.get("mainTitle")) or _text(payload.get("name"))
    if not title:
        return None
    record = {
        "title": title,
        "issn": record_issn,
        "medium_type": MediumType.PERIODIQUE.value,
        "source_name": "issn_portal",
        "catalog_protocol": "jsonld",
    }
    publisher = _text(payload.get("publisher"))
    if publisher:
        record["publisher"] = publisher
    year = _publication_year(payload)
    if year:
        record["publication_year"] = year
    language = _language(payload)
    if language:
        record["language"] = language
    country_code = _country_code(payload)
    if country_code:
        record["country_code"] = country_code
    return record


class AsyncISSNPortalClient(AsyncHTTPProviderClient):
    """Retrieve periodical title records from the ISSN Portal."""

    def __init__(
        self,
        *,
        rate_limit: float = 1,
        max_concurrency: int = 2,
        timeout: float = 5,
        max_attempts: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 5,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        super().__init__(
            rate_limit=rate_limit,
            max_concurrency=max_concurrency,
            timeout=timeout,
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            transport=transport,
            sleep=sleep,
        )

    async def search_by_issn(
        self, issn: str, *, timeout: Optional[float] = None
    ) -> Optional[dict]:
        """Fetch one ISSN Portal notice and normalize its title and identifier."""
        normalized = normalize_issn(issn or "")
        if not normalized:
            logger.warning("Invalid ISSN for ISSN Portal lookup: %r", issn)
            return None
        response = await self._get(
            ISSN_PORTAL_URL.format(issn=normalized),
            params={},
            headers={"Accept": "application/ld+json"},
            timeout=timeout,
        )
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type not in {"application/ld+json", "application/json"}:
            raise ValueError(
                f"ISSN Portal returned {content_type or 'no content type'} instead of JSON-LD"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ValueError("ISSN Portal returned invalid JSON-LD") from exc
        return _parse_record(payload, normalized)

    async def search_by_isbn(
        self, isbn: str, *, timeout: Optional[float] = None
    ) -> Optional[dict]:
        """This provider only looks up periodicals by ISSN."""
        return None

    async def search_by_text(
        self,
        query: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """The resource endpoint does not provide general text search."""
        return []

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str = "",
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """The resource endpoint does not provide general text search."""
        return []
