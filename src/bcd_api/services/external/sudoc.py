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
from typing import Optional

import httpx
from async_z3950 import normalize_isbns

from ....shared.constants import MediumType, TargetAudience
from .._catalog_utils import score_match
from .catalog_client import AsyncHTTPProviderClient

logger = logging.getLogger(__name__)

# SUDOC SRU endpoint
_SUDOC_URL = "https://www.sudoc.abes.fr/cbs/sru/"

# Rate limiting: 1 request per second by default
_MIN_REQUEST_INTERVAL = 1.0

# ISSN pattern: 4 digits, hyphen, 3 digits + check digit (0-9 or X)
ISSN_PATTERN = re.compile(r"^\d{4}-\d{3}[\dX]$")

# Strip issue-number suffixes from periodical titles before title search
# e.g. "J'aime lire n° 228" → "J'aime lire"
_ISSUE_STRIP_RE = re.compile(
    r"\s*(?:n[°o]?\s*\d+|num[eé]ro\s*\d+|vol\.\s*\d+|fascicule\s*\d+|\d{4}/\d+).*$",
    re.IGNORECASE,
)


def configure(url: Optional[str] = None, rate_limit: int = 1) -> None:
    """Call once at startup with values from settings."""
    global _SUDOC_URL, _MIN_REQUEST_INTERVAL
    if url:
        _SUDOC_URL = url
    _MIN_REQUEST_INTERVAL = 1.0 / max(rate_limit, 1)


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


def _parse_pica_record(record_xml: str) -> Optional[dict]:
    """Parse a single Pica+ record from SUDOC SRU XML response.

    Pica+ field names use the format NNN@X where NNN is the field tag and
    X is the subfield code. In the SRU XML response they appear as
    <datafield tag="NNN@">...<subfield code="X">value</subfield>.

    Handles both namespaced (old test mocks) and non-namespaced (real API) XML.
    """
    try:
        from lxml import etree

        root = etree.fromstring(record_xml.encode() if isinstance(record_xml, str) else record_xml)

        # Handle both namespaced and non-namespaced XML
        ns_uri = root.nsmap.get(None)  # Default namespace
        ns_prefix = f"{{{ns_uri}}}" if ns_uri else ""

        def _sub(tag: str, code: str) -> Optional[str]:
            # Try with namespace first (for test mocks), then without (for real API)
            elem = root.find(
                f'.//{ns_prefix}datafield[@tag="{tag}"]/{ns_prefix}subfield[@code="{code}"]'
            )
            if elem is None and ns_prefix:
                # Try without namespace (real SUDOC API)
                elem = root.find(f'.//datafield[@tag="{tag}"]/subfield[@code="{code}"]')
            return elem.text if elem is not None else None

        data: dict = {
            "medium_type": MediumType.LIVRE.value,
            "target_audience": TargetAudience.CHILD.value,
        }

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
            # Normalise 3-letter ISO to 2-letter for consistency with Google/BNF
            _iso3_to_2 = {
                "fre": "fr",
                "eng": "en",
                "ger": "de",
                "spa": "es",
                "ita": "it",
                "por": "pt",
                "ara": "ar",
                "chi": "zh",
            }
            data["language"] = _iso3_to_2.get(lang, lang)

        # ISBN (004A$A or $B — both are stored without hyphens in SUDOC)
        isbn = _sub("004A", "A") or _sub("004A", "a") or _sub("004A", "B") or _sub("004A", "b")
        if isbn:
            data["isbn"] = isbn.replace("-", "").replace(" ", "")

        # ISSN (005A$0 or 005A$e as fallback)
        issn = _sub("005A", "0") or _sub("005A", "e")
        if issn:
            data["issn"] = issn
            data["medium_type"] = MediumType.PERIODIQUE.value

        # Series / collection (036C$a)
        series = _sub("036C", "a")
        if series:
            data["collection"] = _pica_title(series)

        return data

    except Exception:
        logger.exception("Error parsing Pica+ record")
        return None


def _parse_sudoc_response(xml_content: bytes) -> list[dict]:
    """Parse SUDOC SRU response and return list of parsed records."""
    try:
        from lxml import etree

        ns = {
            "srw": "http://www.loc.gov/zing/srw/",
        }
        root = etree.fromstring(xml_content)

        num_elem = root.find(".//srw:numberOfRecords", ns)
        if num_elem is None or int(num_elem.text or 0) == 0:
            return []

        records = []
        for record_data in root.findall(".//srw:record", ns):
            # SUDOC returns plain <record> without namespace (not <pica:record>)
            record_data_elem = record_data.find("srw:recordData", ns)
            if record_data_elem is None:
                continue

            # Find the <record> element (may have namespace in test mocks, no namespace in real API)
            record_content = None
            for child in record_data_elem:
                # Match both "record" and "{namespace}record"
                tag = child.tag
                if tag == "record" or tag.endswith("}record"):
                    record_content = child
                    break

            if record_content is None:
                continue

            record_bytes = etree.tostring(record_content)
            parsed = _parse_pica_record(record_bytes)
            if parsed:
                records.append(parsed)

        return records

    except Exception:
        logger.exception("Error parsing SUDOC SRU response")
        return []


class AsyncSudocClient(AsyncHTTPProviderClient):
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
        configured_rate = 1 / _MIN_REQUEST_INTERVAL
        super().__init__(
            rate_limit=configured_rate if rate_limit is None else rate_limit,
            max_concurrency=max_concurrency,
            timeout=timeout,
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            transport=transport,
            sleep=sleep,
        )
        self.url = url or _SUDOC_URL

    async def _search(self, query: str, limit: int, timeout: Optional[float]) -> list[dict]:
        params = {
            "version": "1.1",
            "operation": "searchRetrieve",
            "query": query,
            "recordSchema": "pica",
            "maximumRecords": str(limit),
        }
        response = await self._get(self.url, params=params, timeout=timeout)
        return _parse_sudoc_response(response.content)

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
        records = await self._search(f"isb={normalized}", 1, timeout)
        if not records:
            logger.info("ISBN %s not found in SUDOC", normalized)
            return None
        records[0]["source_name"] = "sudoc"
        return records[0]

    async def search_by_issn(self, issn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Look up one periodical by ISSN (SUDOC-specific capability)."""
        normalized = (issn or "").strip().upper()
        if not ISSN_PATTERN.fullmatch(normalized):
            logger.warning("Invalid ISSN: %s", issn)
            return None
        records = await self._search(f"isn={normalized}", 1, timeout)
        if not records:
            logger.info("ISSN %s not found in SUDOC", normalized)
            return None
        records[0]["source_name"] = "sudoc"
        return records[0]

    @staticmethod
    def _title_query(title: str, author_lastname: str = "") -> tuple[str, str]:
        clean_title = _ISSUE_STRIP_RE.sub("", (title or "")).strip()
        if not clean_title:
            return "", ""
        from .._catalog_utils import normalize as _normalize

        words = [word for word in _normalize(clean_title).split() if len(word) > 1]
        if not words:
            return clean_title, ""
        query_parts = [f"mti={word}" for word in words[:4]]
        if author_lastname:
            author_words = _normalize(author_lastname).split()
            if author_words:
                query_parts.append(f"aut={author_words[0]}")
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
        best_record["source_name"] = "sudoc"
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
            record["source_name"] = "sudoc"
        return records[:result_limit]
