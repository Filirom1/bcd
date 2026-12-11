"""BnF Z39.50 client using the standalone asyncio library and INTERMARC records."""

import asyncio
import logging
import random
import re
from collections.abc import AsyncIterator, Callable, Iterable
from enum import StrEnum
from typing import Optional

import httpx
from async_z3950 import AsyncZ3950Connection, BooleanQuery, Query, SearchTerm, Z3950Error

from ....shared.constants import MediumType, TargetAudience
from ....shared.validators import clean_call_number
from .bnf import (
    _BNF_ARK_PATTERN,
    _bnf_cover_image_url,
    _has_illustrations,
    _parse_author_name,
    _parse_author_statement,
    _parse_binding_type,
    _parse_page_count,
)
from .catalog_client import (
    AsyncISBNBulkMixin,
    _canonical_isbn,
    _isbn_search_forms,
    normalize_isbns,
)

logger = logging.getLogger(__name__)

_DEFAULT_HOST = "z3950.bnf.fr"
_DEFAULT_PORT = 2211
_DEFAULT_DATABASE = "TOUT-UTF8"
_DEFAULT_USERNAME = "Z3950"
_DEFAULT_PASSWORD = "Z3950_BNF"
_DEFAULT_TIMEOUT = 20.0
_MAX_RESULTS = 10
_MAX_PAGE_SIZE = 1000
_MAX_PAGES = 100
_MAX_ISBN_BATCH = 25
_MAX_ISBN_BATCH_SIZE = 1000
_MIN_REQUEST_INTERVAL = 0.0
_HOST_PATTERN = re.compile(r"[A-Za-z0-9.-]+")
_ISO3_TO_ISO2 = {
    "ara": "ar",
    "chi": "zh",
    "dut": "nl",
    "eng": "en",
    "fre": "fr",
    "ger": "de",
    "ita": "it",
    "pol": "pl",
    "por": "pt",
    "rus": "ru",
    "spa": "es",
}
_MATERIAL_TYPES = frozenset({"am", "as", "c", "d", "e", "f", "j", "i", "g", "m", "l", "k"})
_SUBJECT_TAGS = frozenset(f"{tag:03d}" for tag in range(600, 611))
_AUTHOR_FUNCTION_CODES = frozenset({"0070", "0072"})


class BNFSearchIndex(StrEnum):
    """Search indexes exposed by the BnF Z39.50 profile."""

    TITLE_WORDS = "title_words"
    TITLE_PREFIX = "title_prefix"
    SERIES_WORDS = "series_words"
    SERIES_PREFIX = "series_prefix"
    ISBN = "isbn"
    ISSN = "issn"
    ISMN = "ismn"
    INTERNAL_NUMBER = "internal_number"
    DEWEY = "dewey"
    SUBJECT_HEADING = "subject_heading"
    PUBLICATION_DATE = "publication_date"
    LANGUAGE = "language"
    GEOGRAPHIC_AREA = "geographic_area"
    AUTHOR_WORDS = "author_words"
    AUTHOR_PREFIX = "author_prefix"
    PERSONAL_AUTHOR = "personal_author"
    CORPORATE_AUTHOR = "corporate_author"
    PERSONAL_AUTHOR_PREFIX = "personal_author_prefix"
    CORPORATE_AUTHOR_PREFIX = "corporate_author_prefix"
    ANY_BIBLIOGRAPHIC_WORD = "any_bibliographic_word"
    PUBLISHER = "publisher"
    ARK = "ark"
    ISRC = "isrc"
    URN = "urn"
    EAN = "ean"
    AUTHORITY_WORDS = "authority_words"
    AUTHORITY_FORM = "authority_form"


_PROFILE_INDEX_ATTRIBUTES: dict[BNFSearchIndex, tuple[tuple[int, int], ...]] = {
    BNFSearchIndex.TITLE_WORDS: ((1, 4), (4, 2)),
    BNFSearchIndex.TITLE_PREFIX: ((1, 4),),
    BNFSearchIndex.SERIES_WORDS: ((1, 5), (2, 3), (4, 2)),
    BNFSearchIndex.SERIES_PREFIX: ((1, 5), (2, 3), (4, 1)),
    BNFSearchIndex.ISBN: ((1, 7), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.ISSN: ((1, 8), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.ISMN: ((1, 9), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.INTERNAL_NUMBER: ((1, 12), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.DEWEY: ((1, 13),),
    BNFSearchIndex.SUBJECT_HEADING: ((1, 21), (4, 6)),
    BNFSearchIndex.PUBLICATION_DATE: ((1, 31), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.LANGUAGE: ((1, 54), (5, 1)),
    BNFSearchIndex.GEOGRAPHIC_AREA: ((1, 55), (2, 3), (4, 2)),
    BNFSearchIndex.AUTHOR_WORDS: ((1, 1003), (4, 2)),
    BNFSearchIndex.AUTHOR_PREFIX: ((1, 1003), (4, 1)),
    BNFSearchIndex.PERSONAL_AUTHOR: ((1, 1004), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.CORPORATE_AUTHOR: ((1, 1005), (2, 3), (3, 2), (4, 6)),
    BNFSearchIndex.PERSONAL_AUTHOR_PREFIX: ((1, 1004), (2, 3), (3, 3), (4, 1)),
    BNFSearchIndex.CORPORATE_AUTHOR_PREFIX: ((1, 1005), (2, 3), (3, 2), (4, 1)),
    BNFSearchIndex.ANY_BIBLIOGRAPHIC_WORD: ((1, 1016),),
    BNFSearchIndex.PUBLISHER: ((1, 1018),),
    BNFSearchIndex.ARK: ((1, 1032), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.ISRC: ((1, 1091), (2, 3), (3, 3), (4, 2)),
    BNFSearchIndex.URN: ((1, 1209), (2, 3), (3, 3), (4, 3)),
    BNFSearchIndex.EAN: ((1, 1214),),
    BNFSearchIndex.AUTHORITY_WORDS: ((1, 2016),),
    BNFSearchIndex.AUTHORITY_FORM: ((1, 2017),),
}
_AUTHORITY_INDICES = frozenset({BNFSearchIndex.AUTHORITY_WORDS, BNFSearchIndex.AUTHORITY_FORM})
_AUTHORITY_PREFERRED_TAGS = frozenset(
    {"100", "110", "123", "141", "144", "145"} | {f"{tag:03d}" for tag in range(160, 179)}
)

_host = _DEFAULT_HOST
_port = _DEFAULT_PORT
_database = _DEFAULT_DATABASE
_username = _DEFAULT_USERNAME
_password = _DEFAULT_PASSWORD
_minimum_request_interval = _MIN_REQUEST_INTERVAL


class BNFZ3950Error(Z3950Error):
    """The BnF profile or an INTERMARC record could not be decoded."""


def _describe_z3950_error(error: BaseException) -> str:
    causes = []
    seen = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        causes.append(current)
        current = current.__cause__

    cause = next((item for item in causes if isinstance(item, TimeoutError)), None)
    if cause is None:
        cause = next(
            (item for item in reversed(causes) if not isinstance(item, asyncio.CancelledError)),
            causes[-1],
        )
    detail = str(cause).strip() or repr(cause)
    return f"{type(cause).__name__}: {detail}"


def configure(
    *,
    host: str = _DEFAULT_HOST,
    port: int = _DEFAULT_PORT,
    database: str = _DEFAULT_DATABASE,
    username: str = _DEFAULT_USERNAME,
    password: str = _DEFAULT_PASSWORD,
    rate_limit: int = 0,
) -> None:
    """Configure the BnF target and its per-connection request rate."""
    global _host, _port, _database, _username, _password, _minimum_request_interval
    if rate_limit < 0:
        raise ValueError("BnF Z39.50 rate limit cannot be negative")
    if not _HOST_PATTERN.fullmatch(host):
        raise ValueError("Invalid BnF Z39.50 host")
    if not 1 <= port <= 65535:
        raise ValueError("BnF Z39.50 port must be between 1 and 65535")
    if not database or any(char.isspace() or char == "/" for char in database):
        raise ValueError("Invalid BnF Z39.50 database")
    if not username or not password or any(char in "\r\n" for char in username + password):
        raise ValueError("Invalid BnF Z39.50 credentials")
    _host = host
    _port = port
    _database = database
    _username = username
    _password = password
    _minimum_request_interval = 1.0 / rate_limit if rate_limit else 0.0


def _decode(value: bytes) -> str:
    return value.decode("utf-8", errors="replace").strip()


def _parse_intermarc_record(record: bytes) -> Optional[dict]:
    """Decode one ISO 2709 INTERMARC record into BCD catalog fields."""
    fields = _parse_iso2709_record(record)

    def values(tag: str, code: str) -> list[str]:
        return [
            value
            for field_tag, _indicators, subfields in fields
            if field_tag == tag
            for value in subfields.get(code, [])
            if value
        ]

    def first(tag: str, code: str) -> Optional[str]:
        return next(iter(values(tag, code)), None)

    title = first("245", "a")
    if not title:
        return None

    control_fields = {
        tag: subfields["_"][0]
        for tag, _indicators, subfields in fields
        if tag < "010" and subfields.get("_")
    }
    result: dict = {
        "title": title,
        "medium_type": MediumType.LIVRE.value,
        "target_audience": TargetAudience.CHILD.value,
    }

    ark_match = _BNF_ARK_PATTERN.search(control_fields.get("003", ""))
    if ark_match:
        result["ark"] = ark_match.group(0)

    isbn = first("020", "a")
    if isbn:
        try:
            normalized = normalize_isbns([isbn])
        except ValueError:
            logger.warning("Ignoring invalid ISBN in BnF INTERMARC record: %r", isbn)
        else:
            if normalized:
                result["isbn"] = normalized[0]

    issn = first("022", "a")
    if issn:
        result["issn"] = issn
        result["medium_type"] = MediumType.PERIODIQUE.value

    subtitle = first("245", "e")
    if subtitle:
        result["subtitle"] = subtitle

    binding = first("020", "b")
    if binding:
        binding_type = _parse_binding_type(binding)
        if binding_type:
            result["binding_type"] = binding_type

    publisher = first("260", "c")
    if publisher:
        result["publisher"] = publisher

    publication_date = first("260", "d")
    if publication_date:
        year = re.search(r"\b\d{4}\b", publication_date)
        if year:
            result["publication_year"] = int(year.group())

    extent = first("280", "a")
    if extent:
        result["page_count"] = _parse_page_count(extent)
        physical_parts = [extent]
        illustrations = first("280", "c")
        if illustrations:
            result["has_illustrations"] = _has_illustrations(illustrations)
            physical_parts.append(illustrations)
        else:
            result["has_illustrations"] = False
        dimensions = first("280", "d")
        if dimensions:
            result["dimensions"] = dimensions
            physical_parts.append(dimensions)
        result["physical_size"] = ", ".join(physical_parts)

    collection = first("290", "a")
    if collection:
        result["collection"] = collection
    series_number = first("290", "v")
    if series_number:
        result["series_number"] = series_number

    summary = first("830", "a") or first("330", "a")
    if summary:
        result["description"] = summary

    control_data = control_fields.get("008", "")
    country = control_data[29:31].strip() if len(control_data) >= 31 else ""
    if not country:
        country = first("102", "a") or ""
    if country:
        result["country_code"] = country.upper()

    language = control_data[31:34].strip() if len(control_data) >= 34 else ""
    language = language or first("041", "a")
    if language:
        result["language"] = _ISO3_TO_ISO2.get(language.lower(), language)

    dewey = first("676", "i")
    if dewey:
        result["dewey_number"] = clean_call_number(dewey)

    keywords = [
        value
        for field_tag, _indicators, subfields in fields
        if field_tag in _SUBJECT_TAGS
        for value in subfields.get("a", [])
        if value
    ]
    keywords.extend(values("689", "q") + values("689", "a"))
    if keywords:
        result["keywords"] = keywords

    authors = []
    for tag in ("100", "700"):
        for field_tag, _indicators, subfields in fields:
            if field_tag != tag:
                continue
            functions = {code.strip() for code in subfields.get("4", []) if code.strip()}
            if tag == "700" and functions and not functions.intersection(_AUTHOR_FUNCTION_CODES):
                continue
            surname = next(iter(subfields.get("a", [])), None)
            forename = next(iter(subfields.get("m", [])), None) or next(
                iter(subfields.get("b", [])), None
            )
            author = _parse_author_name(surname, forename)
            if author:
                authors.append(author)
    if not authors:
        for statement in values("245", "f"):
            author = _parse_author_statement(statement)
            if author:
                authors.append(author)
                break
    if authors:
        result["authors"] = authors

    illustrators = []
    if not illustrators:
        for statement in values("245", "g"):
            if "ill" not in statement.lower():
                continue
            match = re.search(r"(?:ill\.|illustré)\s*(?:par)?\s*(.+)", statement, re.IGNORECASE)
            if match:
                illustrators.append(match.group(1).strip())
                break
    if illustrators:
        result["illustrators"] = illustrators

    return result


def _parse_intermarc_authority_record(record: bytes) -> Optional[dict]:
    """Decode an INTERMARC authority record without treating it as a bib notice."""
    fields = _parse_iso2709_record(record)
    control_fields = {
        tag: subfields["_"][0]
        for tag, _indicators, subfields in fields
        if tag < "010" and subfields.get("_")
    }

    preferred_forms = [
        value
        for tag, _indicators, subfields in fields
        if tag in _AUTHORITY_PREFERRED_TAGS
        for value in subfields.get("a", [])
        if value
    ]
    if not preferred_forms:
        return None

    rejected_forms = [
        value
        for tag, _indicators, subfields in fields
        if "400" <= tag < "500"
        for value in subfields.get("a", [])
        if value
    ]
    ark_match = _BNF_ARK_PATTERN.search(control_fields.get("003", ""))
    return {
        "record_type": "authority",
        "authority_id": control_fields.get("001"),
        "ark": ark_match.group(0) if ark_match else None,
        "label": preferred_forms[0],
        "preferred_forms": preferred_forms,
        "rejected_forms": rejected_forms,
        "fields": [
            {"tag": tag, "indicators": indicators, "subfields": subfields}
            for tag, indicators, subfields in fields
        ],
    }


def _parse_iso2709_record(record: bytes) -> list[tuple[str, str, dict[str, list[str]]]]:
    if len(record) < 25 or not record[:5].isdigit():
        raise BNFZ3950Error("BnF returned a malformed ISO 2709 record")
    declared_length = int(record[:5])
    base_address = int(record[12:17]) if record[12:17].isdigit() else 0
    if (
        declared_length != len(record)
        or not 25 <= base_address < len(record)
        or record[base_address - 1 : base_address] != b"\x1e"
    ):
        raise BNFZ3950Error("BnF returned an invalid ISO 2709 record directory")

    directory = record[24 : base_address - 1]
    if len(directory) % 12:
        raise BNFZ3950Error("BnF returned a malformed ISO 2709 directory entry")

    parsed = []
    for offset in range(0, len(directory), 12):
        entry = directory[offset : offset + 12]
        tag = entry[:3].decode("ascii", errors="replace")
        try:
            field_length = int(entry[3:7])
            field_offset = int(entry[7:12])
        except ValueError as exc:
            raise BNFZ3950Error("BnF returned an invalid ISO 2709 field offset") from exc

        start = base_address + field_offset
        end = start + field_length
        if field_length < 1 or end > len(record) or record[end - 1 : end] != b"\x1e":
            raise BNFZ3950Error("BnF returned an invalid ISO 2709 field")
        content = record[start : end - 1]
        if tag < "010":
            parsed.append((tag, "", {"_": [_decode(content)]}))
            continue

        indicators = _decode(content[:2])
        subfields: dict[str, list[str]] = {}
        for part in content[2:].split(b"\x1f")[1:]:
            if not part:
                continue
            code = chr(part[0])
            subfields.setdefault(code, []).append(_decode(part[1:]))
        parsed.append((tag, indicators, subfields))

    return parsed


def _normalize_query_term(value: str) -> str:
    """Normalize whitespace while preserving punctuation meaningful to BnF indexes."""
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value or "")
    return " ".join(value.split())


class AsyncBNFIntermarcClient(AsyncISBNBulkMixin):
    """BnF profile adapter using the standalone asyncio Z39.50 library."""

    max_attempts = 1

    def __init__(
        self,
        *,
        timeout: float = _DEFAULT_TIMEOUT,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 1,
        batch_size: int = _MAX_ISBN_BATCH_SIZE,
        page_size: int = _MAX_PAGE_SIZE,
        max_pages: int = _MAX_PAGES,
        max_attempts: int = 1,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        cover_transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        if timeout <= 0 or (rate_limit is not None and rate_limit < 0):
            raise ValueError("Invalid BnF Z39.50 client limits")
        if max_concurrency < 1 or max_attempts < 1:
            raise ValueError("Concurrency and attempt limits must be positive")
        if not 1 <= batch_size <= _MAX_ISBN_BATCH_SIZE:
            raise ValueError(f"batch_size must be between 1 and {_MAX_ISBN_BATCH_SIZE}")
        if not 1 <= page_size <= _MAX_PAGE_SIZE or max_pages < 1:
            raise ValueError("Invalid BnF Z39.50 pagination limits")
        if retry_base_delay < 0 or retry_max_delay < retry_base_delay:
            raise ValueError("Retry delays must be non-negative and max >= base")
        self.timeout = timeout
        self.max_concurrency = max_concurrency
        self.batch_size = batch_size
        self.page_size = page_size
        self.max_pages = max_pages
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.cover_transport = cover_transport
        self.request_interval = (
            _minimum_request_interval
            if rate_limit is None
            else (1.0 / rate_limit if rate_limit else 0.0)
        )
        self._opened = False
        self._connection: Optional[AsyncZ3950Connection] = None
        self._cover_client: Optional[httpx.AsyncClient] = None
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._rate_lock: Optional[asyncio.Lock] = None
        self._next_request_at = 0.0

    async def __aenter__(self) -> "AsyncBNFIntermarcClient":
        if self._opened:
            raise RuntimeError("BnF Z39.50 client is already open")
        self._opened = True
        self._connection = AsyncZ3950Connection(
            host=_host,
            port=_port,
            database=_database,
            authentication=f"{_username}/{_password}",
            timeout=self.timeout,
        )
        self._cover_client = httpx.AsyncClient(
            timeout=self.timeout,
            follow_redirects=True,
            transport=self.cover_transport,
        )
        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._rate_lock = asyncio.Lock()
        self._next_request_at = 0.0
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        self._opened = False
        connection = self._connection
        self._connection = None
        self._semaphore = None
        self._rate_lock = None
        cover_client = self._cover_client
        self._cover_client = None
        try:
            if connection is not None:
                await connection.close()
        finally:
            if cover_client is not None:
                await cover_client.aclose()

    async def _search(
        self,
        query: Query,
        *,
        limit: Optional[int],
        timeout: Optional[float],
        max_pages: Optional[int] = None,
        record_filter: Optional[Callable[[dict], bool]] = None,
        record_parser: Optional[Callable[[bytes], Optional[dict]]] = None,
    ) -> list[dict]:
        if not self._opened or self._semaphore is None:
            raise RuntimeError("Use the BnF Z39.50 client inside 'async with'")
        logger.info("BnF Z39.50/INTERMARC search started")
        async with self._semaphore:
            effective_timeout = self.timeout if timeout is None else timeout
            if effective_timeout <= 0:
                raise ValueError("timeout must be positive")
            last_error: Optional[Z3950Error] = None
            for attempt in range(1, self.max_attempts + 1):
                try:
                    return await self._execute_query(
                        query, limit, effective_timeout, max_pages, record_filter, record_parser
                    )
                except Z3950Error as exc:
                    if not exc.retryable:
                        raise BNFZ3950Error(str(exc), retryable=False) from exc
                    last_error = exc
                    if attempt == self.max_attempts:
                        logger.error(
                            "BnF Z39.50 request failed after %s attempts: %s",
                            attempt,
                            _describe_z3950_error(exc),
                        )
                        raise BNFZ3950Error(str(exc), retryable=True) from exc
                    backoff = min(
                        self.retry_base_delay * (2 ** (attempt - 1)),
                        self.retry_max_delay,
                    )
                    delay = min(
                        backoff + random.uniform(0, min(backoff * 0.1, 1)),
                        self.retry_max_delay,
                    )
                    logger.warning(
                        "Transient BnF Z39.50 failure (attempt %s/%s); " "retrying in %.2fs: %s",
                        attempt,
                        self.max_attempts,
                        delay,
                        _describe_z3950_error(exc),
                    )
                    await asyncio.sleep(delay)
            if last_error:
                raise BNFZ3950Error(str(last_error), retryable=last_error.retryable) from last_error
            raise RuntimeError("BnF Z39.50 lookup failed without an error")

    async def _execute_query(
        self,
        query: Query,
        limit: Optional[int],
        timeout: float,
        max_pages: Optional[int],
        record_filter: Optional[Callable[[dict], bool]],
        record_parser: Optional[Callable[[bytes], Optional[dict]]],
    ) -> list[dict]:
        if self._rate_lock is None:
            raise RuntimeError("Use the BnF Z39.50 client inside 'async with'")
        loop = asyncio.get_running_loop()
        async with self._rate_lock:
            now = loop.time()
            delay = max(0.0, self._next_request_at - now)
            self._next_request_at = max(now, self._next_request_at) + self.request_interval
        if delay:
            await asyncio.sleep(delay)

        if self._connection is None:
            raise RuntimeError("Use the BnF Z39.50 client inside 'async with'")
        raw_records = await self._connection.search(
            query,
            limit=limit,
            page_size=self.page_size,
            max_pages=self.max_pages if max_pages is None else min(max_pages, self.max_pages),
            timeout=timeout,
        )
        records = []
        parse_record = record_parser or _parse_intermarc_record
        for raw_record in raw_records:
            try:
                record = parse_record(raw_record)
            except BNFZ3950Error as exc:
                logger.warning("Skipping malformed BnF INTERMARC record: %s", exc)
                continue
            if record:
                record["_catalog_protocol"] = "z3950-intermarc"
            if record and (record_filter is None or record_filter(record)):
                records.append(record)
                if limit is not None and len(records) >= limit:
                    break
        return records

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        try:
            normalized = normalize_isbns([isbn])
        except ValueError:
            logger.warning("Invalid ISBN for BnF Z39.50 lookup: %r", isbn)
            return None
        if not normalized:
            return None
        query = _isbn_query_batch([normalized[0]])
        records = await self._search(query, limit=1, timeout=timeout, max_pages=1)
        return records[0] if records else None

    async def search_by_issn(self, issn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Look up one periodical by ISSN in the BnF ISSN index."""
        normalized = (issn or "").strip().upper()
        if not re.fullmatch(r"\d{4}-\d{3}[\dX]", normalized):
            logger.warning("Invalid ISSN for BnF Z39.50 lookup: %r", issn)
            return None
        records = await self.search_by_bnf_index(
            BNFSearchIndex.ISSN, normalized, limit=1, timeout=timeout
        )
        if not records:
            logger.info("ISSN %s not found in BnF Z39.50", normalized)
            return None
        records[0]["_source"] = "bnf"
        return records[0]

    async def find_covers(self, isbn: str, *, timeout: Optional[float] = None) -> list[str]:
        """Return a BnF cover URL only when the image API confirms an image."""
        notice = await self.search_by_isbn(isbn, timeout=timeout)
        ark = notice.get("ark") if notice else None
        if not ark:
            return []
        cover_url = await self.find_cover_by_ark(ark, timeout=timeout)
        return [cover_url] if cover_url else []

    async def find_cover_by_ark(
        self, ark: str, *, timeout: Optional[float] = None
    ) -> Optional[str]:
        """Return a confirmed cover URL for a notice ARK."""
        if self._cover_client is None:
            raise RuntimeError("Use the BnF Z39.50 client inside 'async with'")
        ark_match = _BNF_ARK_PATTERN.search(ark)
        if ark_match is None:
            logger.warning("Ignoring invalid BnF ARK for cover lookup: %r", ark)
            return None
        ark = ark_match.group(0)
        cover_url = _bnf_cover_image_url(ark)
        try:
            async with self._cover_client.stream(
                "GET",
                cover_url,
                headers={"Range": "bytes=0-0"},
                timeout=self.timeout if timeout is None else timeout,
            ) as response:
                if response.status_code != 200:
                    logger.debug(
                        "BnF cover image unavailable for ARK %s (HTTP %s)",
                        ark,
                        response.status_code,
                    )
                    return None
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
                if not content_type.casefold().startswith("image/"):
                    logger.warning(
                        "BnF cover endpoint returned unexpected content type for %s: %s",
                        ark,
                        content_type or "missing",
                    )
                    return None
        except httpx.HTTPError as exc:
            logger.warning("BnF cover lookup failed for ARK %s: %s", ark, exc)
            return None
        return cover_url

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        return await self.search_by_bnf_index(
            BNFSearchIndex.TITLE_WORDS, query, limit=limit, timeout=timeout
        )

    async def search_by_bnf_index(
        self,
        index: BNFSearchIndex | str,
        term: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
        material_type: Optional[str] = None,
    ) -> list[dict]:
        """Search any BnF primary index listed in its Z39.50 profile."""
        try:
            search_index = BNFSearchIndex(index)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Unsupported BnF search index: {index!r}") from exc

        normalized_term = _normalize_query_term(term)
        if not normalized_term:
            return []
        query: Query = SearchTerm(normalized_term, _PROFILE_INDEX_ATTRIBUTES[search_index])
        if material_type is not None:
            if search_index in _AUTHORITY_INDICES:
                raise ValueError("Material type can only be combined with bibliographic indexes")
            normalized_type = _normalize_query_term(material_type).lower()
            if normalized_type not in _MATERIAL_TYPES:
                raise ValueError(
                    f"Unsupported BnF material type {material_type!r}; "
                    f"expected one of {', '.join(sorted(_MATERIAL_TYPES))}"
                )
            query = BooleanQuery("and", query, SearchTerm(normalized_type, ((1, 1031),)))
        result_limit = min(max(int(limit), 1), _MAX_RESULTS)
        return await self._search(
            query,
            limit=result_limit,
            timeout=timeout,
            record_filter=(
                (lambda record: bool(record.get("label")))
                if search_index in _AUTHORITY_INDICES
                else (lambda record: bool(record.get("title")))
            ),
            record_parser=(
                _parse_intermarc_authority_record if search_index in _AUTHORITY_INDICES else None
            ),
        )

    async def search_by_any_word(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        """Search all bibliographic words using the BnF-specific index."""
        return await self.search_by_bnf_index(
            BNFSearchIndex.ANY_BIBLIOGRAPHIC_WORD, query, limit=limit, timeout=timeout
        )

    async def search_by_title_material_type(
        self,
        title: str,
        material_type: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search title words with the BnF profile's secondary material-type filter."""
        return await self.search_by_bnf_index(
            BNFSearchIndex.TITLE_WORDS,
            title,
            limit=limit,
            timeout=timeout,
            material_type=material_type,
        )

    async def search_by_authority_words(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        """Search all words in BnF authority records."""
        return await self.search_by_bnf_index(
            BNFSearchIndex.AUTHORITY_WORDS, query, limit=limit, timeout=timeout
        )

    async def search_by_authority_form(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        """Search preferred and rejected forms in BnF authority records."""
        return await self.search_by_bnf_index(
            BNFSearchIndex.AUTHORITY_FORM, query, limit=limit, timeout=timeout
        )

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        title_term = _normalize_query_term(title)
        author_term = _normalize_query_term(author_lastname)
        if not title_term or not author_term:
            return []
        result_limit = min(max(int(limit), 1), _MAX_RESULTS)
        query = BooleanQuery(
            "and",
            SearchTerm(title_term, _PROFILE_INDEX_ATTRIBUTES[BNFSearchIndex.TITLE_WORDS]),
            SearchTerm(author_term, _PROFILE_INDEX_ATTRIBUTES[BNFSearchIndex.AUTHOR_WORDS]),
        )
        return await self._search(
            query,
            limit=result_limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        )

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[dict]:
        normalized = normalize_isbns(isbns, strict=False)
        requested_batch_size = self.batch_size if batch_size is None else batch_size
        if not 1 <= requested_batch_size <= _MAX_ISBN_BATCH_SIZE:
            raise ValueError(f"batch_size must be between 1 and {_MAX_ISBN_BATCH_SIZE}")
        for offset in range(0, len(normalized), requested_batch_size):
            requested_batch = normalized[offset : offset + requested_batch_size]
            grouped_records: dict[str, list[dict]] = {}
            ungrouped_records = []
            requested_by_canonical: dict[str, list[str]] = {}
            for isbn in requested_batch:
                canonical = _canonical_isbn(isbn)
                if canonical:
                    requested_by_canonical.setdefault(canonical, []).append(isbn)
            for batch in _isbn_query_batches(requested_batch):
                query = _isbn_query_batch(batch)
                for record in await self._search(query, limit=None, timeout=timeout):
                    canonical = _canonical_isbn(record.get("isbn") or "")
                    matching_isbns = requested_by_canonical.get(canonical or "")
                    if matching_isbns:
                        for isbn in matching_isbns:
                            grouped_records.setdefault(isbn, []).append(record)
                    else:
                        ungrouped_records.append(record)
            for isbn in requested_batch:
                for record in grouped_records.get(isbn, []):
                    yield record
            for record in ungrouped_records:
                yield record


def _isbn_query(isbn: str) -> SearchTerm:
    return SearchTerm(isbn, ((1, 7), (2, 3), (3, 3), (4, 2)))


def _isbn_query_batches(isbns: list[str]) -> Iterable[list[str]]:
    batch = []
    query_term_count = 0
    for isbn in isbns:
        term_count = len(_isbn_search_forms(isbn))
        if batch and query_term_count + term_count > _MAX_ISBN_BATCH:
            yield batch
            batch = []
            query_term_count = 0
        batch.append(isbn)
        query_term_count += term_count
    if batch:
        yield batch


def _isbn_query_batch(isbns: list[str]) -> Query:
    query_terms = [_isbn_query(form) for isbn in isbns for form in _isbn_search_forms(isbn)]
    query = query_terms[0]
    for term in query_terms[1:]:
        query = BooleanQuery("or", query, term)
    return query
