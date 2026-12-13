"""SUDOC SRU API Integration Service

Provides bibliographic lookup via the SUDOC (Système Universitaire de
Documentation) SRU API, as a third-level fallback after BNF and Google Books.
Specialised in French periodicals, older editions, and university collections.

Record format: Pica+ (different from UNIMARC used by BNF)
Protocol: SRU 1.1 — same as BNF but different indexes and record schema

Key SRU indexes:
    isb=<isbn>          ISBN lookup (books)
    isn=<issn>          ISSN lookup (periodicals)
    mti=<word>          Title word(s)
    aut=<word>          Author word(s)

Reference: /specs/001-school-library-system/contracts/sudoc-api.md

The async ``AsyncSudocClient`` implements the shared catalog-client contract;
ISSN and title/author searches are additional SUDOC-specific async operations.
"""

import logging
import re
from dataclasses import replace
from typing import Optional
from xml.etree import ElementTree as ET

import httpx
from async_sru import (
    SUDOC_PICA_QUERY_PROFILE,
    SUDOC_PICA_RECORD_PROFILE,
    AsyncSRUClient,
    SRUProfile,
    SRUTargetConfig,
)
from marc_records import (
    extract_isbns,
    isbn_search_terms,
    normalize_isbns,
    normalize_iso639_2,
    normalize_issn,
)

from src.bcd_api.services._catalog_utils import score_match
from src.shared.constants import MediumType, TargetAudience

from ...client import AsyncISBNBulkMixin
from .query import ISSUE_STRIP_RE

logger = logging.getLogger(__name__)

# SUDOC SRU endpoint
_SUDOC_URL = "https://www.sudoc.abes.fr/cbs/sru/"

# ISSN pattern: 4 digits, hyphen, 3 digits + check digit (0-9 or X)
ISSN_PATTERN = re.compile(r"^\d{4}-\d{3}[\dX]$")
PPN_PATTERN = re.compile(r"(?:^|/)(?:PPN)?(\d{8}[0-9X])/?$", re.IGNORECASE)


def _normalize_ppn(value: Optional[str]) -> Optional[str]:
    match = PPN_PATTERN.fullmatch((value or "").strip())
    return match.group(1) if match else None


def _pica_title(raw: str) -> str:
    """Strip the Pica+ sort indicator (@) from a title field.

    SUDOC stores titles as e.g. "L' @imagerie du corps" → "L'imagerie du corps"
    or "Les @P'tites princesses" → "Les P'tites princesses".
    The @ marks the sort start position.
    """
    if "@" not in raw:
        return raw.strip()

    idx = raw.index("@")
    prefix = raw[:idx].rstrip()  # Remove trailing whitespace from prefix
    rest = raw[idx + 1 :].lstrip()  # Remove leading whitespace from rest

    # Add space between prefix and rest if prefix doesn't end with punctuation
    if prefix and prefix[-1] not in ("'", "-", " "):
        return f"{prefix} {rest}"
    return prefix + rest


def _parse_year(date_str: Optional[str]) -> Optional[int]:
    """Extract 4-digit year from a Pica+ date field."""
    if not date_str:
        return None
    m = re.search(r"(\d{4})", date_str)
    return int(m.group(1)) if m else None


def _parse_pica_record(record_xml: str | bytes | ET.Element) -> Optional[dict]:
    """Parse a single Pica+ record from SUDOC SRU XML response.

    Pica+ field names use the format NNN@X where NNN is the field tag and
    X is the subfield code. In the SRU XML response they appear as
    <datafield tag="NNN@">...<subfield code="X">value</subfield>.

    Handles both namespaced (old test mocks) and non-namespaced (real API) XML.
    """
    try:
        root = (
            ET.fromstring(record_xml.encode() if isinstance(record_xml, str) else record_xml)
            if isinstance(record_xml, (str, bytes))
            else record_xml
        )

        def _local(element: ET.Element) -> str:
            return element.tag.rsplit("}", 1)[-1]

        def _sub(tag: str, code: str) -> Optional[str]:
            for field in root.iter():
                if _local(field) != "datafield" or field.get("tag") != tag:
                    continue
                for subfield in field:
                    if _local(subfield) == "subfield" and subfield.get("code") == code:
                        return subfield.text
            return None

        data: dict = {
            "medium_type": MediumType.LIVRE.value,
            "target_audience": TargetAudience.CHILD.value,
        }

        # PICA+ normally exposes the PPN in 003@ $0. Some SRU variants also
        # expose it as the record identifier or a MARC 001 control field.
        ppn_values = [_sub("003@", "0"), _sub("001@", "0")]
        for element in root.iter():
            local_name = _local(element)
            if local_name == "recordIdentifier":
                ppn_values.append(element.text)
            elif local_name == "controlfield" and element.get("tag") == "001":
                ppn_values.append(element.text)
        ppn = next(
            (normalized for value in ppn_values if (normalized := _normalize_ppn(value))),
            None,
        )
        if ppn:
            data["ppn"] = ppn

        # Title (021A$a) — strip @ sort indicator
        raw_title = _sub("021A", "a")
        if raw_title:
            data["title"] = _pica_title(raw_title)
        else:
            return None  # no title → discard

        # Subtitle (021A$d)
        raw_sub = _sub("021A", "d")
        if raw_sub:
            data["subtitle"] = _pica_title(raw_sub)

        # Authors (028A$8 is the full display name; also check 028B, 028C)
        authors = []
        for tag in ("028A", "028B", "028C"):
            name = _sub(tag, "8")
            if name:
                authors.append(name)
        if authors:
            data["authors"] = authors

        # Publisher (033A$n)
        publisher = _sub("033A", "n")
        if publisher:
            data["publisher"] = publisher

        # Publication year (011@$a)
        year = _parse_year(_sub("011@", "a"))
        if year:
            data["publication_year"] = year

        # Language (010@$a — ISO 639-2 code, e.g. "fre")
        lang = _sub("010@", "a")
        if lang:
            data["language"] = normalize_iso639_2(lang)

        # PICA+ stores ISBN in 004A$0; accept legacy $A/$B forms as well.
        isbn = (
            _sub("004A", "0")
            or _sub("004A", "A")
            or _sub("004A", "a")
            or _sub("004A", "B")
            or _sub("004A", "b")
        )
        if isbn:
            valid_isbns = extract_isbns([isbn])
            if valid_isbns:
                data["isbn"] = valid_isbns[0]

        # ISSN (005A$0 or 005A$e as fallback)
        issn = _sub("005A", "0") or _sub("005A", "e")
        if issn:
            normalized_issn = normalize_issn(issn)
            if normalized_issn:
                data["issn"] = normalized_issn
                data["medium_type"] = MediumType.PERIODIQUE.value

        # Series / collection (036C$a)
        series = _sub("036C", "a")
        if series:
            data["collection"] = _pica_title(series)

        return data

    except Exception:
        logger.exception("Error parsing Pica+ record")
        return None


def _parse_pica_record_data(record_data: ET.Element) -> Optional[dict]:
    """Map the PICA+ record wrapped by one SRU recordData element."""
    record = next(
        (child for child in record_data if child.tag.rsplit("}", 1)[-1] == "record"),
        None,
    )
    return _parse_pica_record(record_data) if record is not None else None


class AsyncSudocClient(AsyncISBNBulkMixin):
    """SUDOC implementation of the shared async catalog search contract."""

    def __init__(
        self,
        *,
        url: Optional[str] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 2,
        timeout: float = 10,
        max_attempts: int = 1,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        self.url = url or _SUDOC_URL
        target = SRUTargetConfig(
            endpoint=self.url,
            version="1.1",
            timeout=timeout,
            rate_limit=1.0 if rate_limit is None else rate_limit,
        )
        profile = SRUProfile(
            name="sudoc-pica",
            record=replace(SUDOC_PICA_RECORD_PROFILE, parser=_parse_pica_record_data),
            query=SUDOC_PICA_QUERY_PROFILE,
        )
        self._sru = AsyncSRUClient(
            target=target,
            profile=profile,
            max_concurrency=max_concurrency,
            page_size=100,
            max_page_size=1000,
            max_pages=100,
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            transport=transport,
            sleep=sleep,
        )

    def __getattr__(self, name: str):
        client = self.__dict__.get("_sru")
        if client is None:
            raise AttributeError(name)
        return getattr(client, name)

    async def __aenter__(self) -> "AsyncSudocClient":
        await self._sru.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        await self._sru.__aexit__(exc_type, exc_value, traceback)

    async def _search(self, query: str, limit: int, timeout: Optional[float]) -> list[dict]:
        records = await self.search_by_query(query, limit=limit, timeout=timeout, max_pages=1)
        for record in records:
            if isinstance(record, dict):
                record["catalog_protocol"] = "sru"
                record["source_name"] = "sudoc"
        return records

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Look up one book by ISBN."""
        try:
            normalized_values = normalize_isbns([isbn])
        except ValueError:
            logger.warning("Invalid ISBN: %s", isbn)
            return None
        if not normalized_values:
            return None
        normalized = normalized_values[0]
        query = self.build_cql_or_query("isbn", isbn_search_terms(normalized_values))
        records = await self._search(query, 1, timeout)
        if not records:
            logger.info("ISBN %s not found in SUDOC", normalized)
            return None
        return records[0]

    async def search_by_issn(self, issn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Look up one periodical by ISSN (SUDOC-specific capability)."""
        normalized = (issn or "").strip().upper()
        if not ISSN_PATTERN.fullmatch(normalized):
            logger.warning("Invalid ISSN: %s", issn)
            return None
        records = await self._search(self.build_cql_query("issn", normalized), 1, timeout)
        if not records:
            logger.info("ISSN %s not found in SUDOC", normalized)
            return None
        return records[0]

    def _title_query(self, title: str, author_lastname: str = "") -> tuple[str, str]:
        clean_title = ISSUE_STRIP_RE.sub("", (title or "")).strip()
        if not clean_title:
            return "", ""
        from src.bcd_api.services._catalog_utils import normalize as _normalize

        words = [word for word in _normalize(clean_title).split() if len(word) > 1]
        if not words:
            return clean_title, ""
        query_parts = [self.build_cql_query("title", word) for word in words[:4]]
        if author_lastname:
            author_words = _normalize(author_lastname).split()
            if author_words:
                query_parts.append(self.build_cql_query("author", author_words[0]))
        return clean_title, " and ".join(query_parts)

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str = "",
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search title/author candidates and apply the established confidence score."""
        clean_title, query = self._title_query(title, author_lastname)
        if not query:
            return []
        result_limit = min(max(int(limit), 1), 5)
        records = await self._search(query, result_limit, timeout)
        if not records:
            return []
        best_score = 0.0
        best_record = None
        for record in records:
            found_title = record.get("title", "")
            found_authors = " ".join(record.get("authors", []))
            score = score_match(clean_title, author_lastname, found_title, found_authors)
            if score > best_score:
                best_score, best_record = score, record
        if best_record is None or best_score < 0.45:
            logger.info("No confident SUDOC match for '%s' (score %.2f)", title, best_score)
            return []
        best_record["_confidence"] = "high" if best_score >= 0.75 else "low"
        best_record["_score"] = round(best_score, 3)
        return [best_record]

    async def search_by_text(
        self,
        query: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search SUDOC title words and return ranked bounded candidates."""
        clean_title, sru_query = self._title_query(query)
        if not sru_query:
            return []
        result_limit = min(max(int(limit), 1), 10)
        records = await self._search(sru_query, result_limit, timeout)
        records.sort(
            key=lambda record: score_match(
                clean_title,
                "",
                record.get("title", ""),
                " ".join(record.get("authors", [])),
            ),
            reverse=True,
        )
        for record in records:
            score = score_match(
                clean_title, "", record.get("title", ""), " ".join(record.get("authors", []))
            )
            record["_confidence"] = "high" if score >= 0.75 else "low"
            record["_score"] = round(score, 3)
        return records[:result_limit]
