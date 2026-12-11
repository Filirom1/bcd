"""BNF SRU API Integration Service

This module provides async integration with the BNF (Bibliothèque nationale de
France) SRU API for bibliographic record lookup using UNIMARC. The reusable
``AsyncBNFClient`` supports batch retrieval and pagination.

Reference: /specs/001-school-library-system/contracts/bnf-sru-api.md
"""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterable
from typing import Optional
from urllib.parse import urlencode

import httpx

from ....shared.constants import MediumType, TargetAudience
from ....shared.validators import clean_call_number
from .catalog_client import AsyncHTTPProviderClient, _isbn_search_forms, normalize_isbns

logger = logging.getLogger(__name__)

# BNF SRU API endpoint (overridable via configure())
_BNF_URL = "https://catalogue.bnf.fr/api/SRU"

# Configured request cadence used by the async client (default: 1 request/s).
_MIN_REQUEST_INTERVAL = 1.0
_BNF_COVER_IMAGE_URL = "https://openapi.bnf.fr/couverture/image/image/recupererImage"
_BNF_ARK_PATTERN = re.compile(r"ark:/12148/cb\d{8}[0-9a-z]", re.IGNORECASE)


def _clean_cql_term(value: str) -> str:
    """Remove CQL operators and normalize user text before embedding a quoted term."""
    return " ".join(re.sub(r'["\\\\*?^]', " ", value or "").split())


def configure(url: str | None = None, rate_limit: int = 1) -> None:
    """Configure BNF service — call once at startup with values from settings.

    Args:
        url: Override the BNF SRU endpoint (useful for testing).
        rate_limit: Maximum requests per second (default: 1).
    """
    global _BNF_URL, _MIN_REQUEST_INTERVAL
    if url:
        _BNF_URL = url
    _MIN_REQUEST_INTERVAL = 1.0 / max(rate_limit, 1)


def _normalize_isbn(isbn: str) -> str:
    """
    Normalize ISBN by removing hyphens and spaces.

    Args:
        isbn: ISBN-10 or ISBN-13 (may include hyphens)

    Returns:
        Normalized ISBN (digits only)
    """
    return isbn.replace("-", "").replace(" ", "").strip()


def _extract_text(element, xpath: str, namespaces: dict) -> Optional[str]:
    """Extract text from XML element using XPath."""
    result = element.find(xpath, namespaces)
    return result.text if result is not None else None


def _extract_all_text(element, xpath: str, namespaces: dict) -> list[str]:
    """Extract all text values from XML elements using XPath."""
    results = element.findall(xpath, namespaces)
    return [r.text for r in results if r.text]


def _bnf_front_cover_url(marc_record, namespaces: dict) -> Optional[str]:
    """Build a remote BnF thumbnail URL only for an explicit first-cover reference."""
    has_front_cover = False
    for field in marc_record.findall('.//mxc:datafield[@tag="856"]', namespaces):
        if field.get("ind2") != "2":
            continue
        label = field.find('mxc:subfield[@code="b"]', namespaces)
        resource_id = field.find('mxc:subfield[@code="u"]', namespaces)
        if (
            label is not None
            and (label.text or "").strip().casefold() == "première de couverture"
            and resource_id is not None
            and (resource_id.text or "").strip()
        ):
            has_front_cover = True
            break

    if not has_front_cover:
        return None

    ark_field = marc_record.find('.//mxc:controlfield[@tag="003"]', namespaces)
    ark_match = _BNF_ARK_PATTERN.search(ark_field.text or "") if ark_field is not None else None
    if ark_match is None:
        return None

    return _bnf_cover_image_url(ark_match.group(0))


def _bnf_cover_image_url(ark: str) -> str:
    """Build the BnF image endpoint URL for a notice ARK."""
    query = urlencode({"idArk": ark, "couverture": "1"})
    return f"{_BNF_COVER_IMAGE_URL}?{query}"


def _parse_author_name(surname: Optional[str], forename: Optional[str]) -> Optional[str]:
    """Parse author name from surname and forename."""
    if surname and forename:
        return f"{surname}, {forename}"
    elif surname:
        return surname
    elif forename:
        return forename
    return None


def _parse_author_statement(statement: str) -> Optional[str]:
    """Extract author name from statement like 'une histoire de Dominique Petit'."""
    patterns = [
        r"(?:une histoire (?:de|par))\s+(.+?)(?:\s*;|$)",
        r"(?:écrit (?:par))\s+(.+?)(?:\s*;|$)",
        r"(?:par)\s+(.+?)(?:\s*;|$)",
        r"(?:de)\s+(.+?)(?:\s*;|$)",
    ]

    for pattern in patterns:
        match = re.search(pattern, statement, re.IGNORECASE)
        if match:
            return match.group(1).strip()

    if len(statement) < 50:
        return statement.strip()

    return None


def _parse_page_count(extent: str) -> Optional[int]:
    """Extract page count from extent field like '83 p.' or '1 vol. (352 p.)'."""
    patterns = [
        r"(\d+)\s*p\.",
        r"\((\d+)\s*p\.\)",
    ]

    for pattern in patterns:
        match = re.search(pattern, extent)
        if match:
            return int(match.group(1))

    return None


def _parse_binding_type(binding_code: str) -> Optional[str]:
    """Parse binding type from 010$b code."""
    binding_map = {
        "rel.": "hardcover",
        "relié": "hardcover",
        "cart.": "hardcover",
        "cartonné": "hardcover",
        "br.": "paperback",
        "broché": "paperback",
    }
    return binding_map.get(binding_code.lower().strip())


def _has_illustrations(illustration_field: str) -> bool:
    """Check if book has illustrations based on 215$c field."""
    return "ill" in illustration_field.lower()


def parse_unimarc_xml(xml_content: bytes) -> Optional[dict]:
    """
    Parse UNIMARC XML response from BNF SRU API.

    Args:
        xml_content: XML response bytes

    Returns:
        Dictionary with bibliographic data or None if parsing failed

    Reference: /specs/001-school-library-system/contracts/bnf-sru-api.md
    """
    try:
        from lxml import etree  # lazy — only loaded on first ISBN lookup

        root = etree.fromstring(xml_content)

        # Define namespaces
        ns = {"srw": "http://www.loc.gov/zing/srw/", "mxc": "info:lc/xmlns/marcxchange-v2"}

        # Check number of records
        num_records_elem = root.find(".//srw:numberOfRecords", ns)
        if num_records_elem is None:
            logger.error("No numberOfRecords element in BNF response")
            return None

        num_records = int(num_records_elem.text)
        if num_records == 0:
            logger.info("ISBN not found in BNF catalog (0 records)")
            return None

        # Get first record
        marc_record = root.find(".//mxc:record", ns)
        if marc_record is None:
            logger.error("No UNIMARC record found in response")
            return None

        # Extract bibliographic data
        data = {}

        # ISBN (010$a)
        isbn_elem = marc_record.find('.//mxc:datafield[@tag="010"]/mxc:subfield[@code="a"]', ns)
        if isbn_elem is not None:
            data["isbn"] = _normalize_isbn(isbn_elem.text)

        cover_url = _bnf_front_cover_url(marc_record, ns)
        if cover_url:
            data["cover_url"] = cover_url

        # Binding type (010$b)
        binding_elem = marc_record.find('.//mxc:datafield[@tag="010"]/mxc:subfield[@code="b"]', ns)
        if binding_elem is not None:
            data["binding_type"] = _parse_binding_type(binding_elem.text)

        # Language (101$a) — normalize ISO 639-2 (3-letter) to ISO 639-1 (2-letter)
        _iso3_to_2 = {
            "fre": "fr",
            "eng": "en",
            "ger": "de",
            "spa": "es",
            "ita": "it",
            "por": "pt",
            "ara": "ar",
            "chi": "zh",
            "rus": "ru",
            "dut": "nl",
            "pol": "pl",
        }
        lang_elem = marc_record.find('.//mxc:datafield[@tag="101"]/mxc:subfield[@code="a"]', ns)
        if lang_elem is not None:
            lang = lang_elem.text
            data["language"] = _iso3_to_2.get(lang, lang)

        # Country (102$a)
        country_elem = marc_record.find('.//mxc:datafield[@tag="102"]/mxc:subfield[@code="a"]', ns)
        if country_elem is not None:
            data["country_code"] = country_elem.text

        # Title and subtitle (200$a, 200$e)
        title_elem = marc_record.find('.//mxc:datafield[@tag="200"]/mxc:subfield[@code="a"]', ns)
        if title_elem is not None:
            data["title"] = title_elem.text

        subtitle_elem = marc_record.find('.//mxc:datafield[@tag="200"]/mxc:subfield[@code="e"]', ns)
        if subtitle_elem is not None:
            data["subtitle"] = subtitle_elem.text

        # Author statement (200$f)
        author_stmt_elem = marc_record.find(
            './/mxc:datafield[@tag="200"]/mxc:subfield[@code="f"]', ns
        )
        author_from_stmt = None
        if author_stmt_elem is not None:
            author_from_stmt = _parse_author_statement(author_stmt_elem.text)

        # Illustrator statement (200$g)
        illus_stmt_elem = marc_record.find(
            './/mxc:datafield[@tag="200"]/mxc:subfield[@code="g"]', ns
        )
        illus_from_stmt = None
        if illus_stmt_elem is not None:
            illus_text = illus_stmt_elem.text
            if "ill" in illus_text.lower():
                match = re.search(
                    r"(?:ill\.|illustré)\s*(?:par)?\s*(.+)", illus_text, re.IGNORECASE
                )
                if match:
                    illus_from_stmt = match.group(1).strip()

        # Publisher and year (210$c, 210$d)
        publisher_elem = marc_record.find(
            './/mxc:datafield[@tag="210"]/mxc:subfield[@code="c"]', ns
        )
        if publisher_elem is not None:
            data["publisher"] = publisher_elem.text

        year_elem = marc_record.find('.//mxc:datafield[@tag="210"]/mxc:subfield[@code="d"]', ns)
        if year_elem is not None:
            year_text = year_elem.text
            match = re.search(r"(\d{4})", year_text)
            if match:
                data["publication_year"] = int(match.group(1))

        # Physical description (215$a, 215$c, 215$d)
        extent_elem = marc_record.find('.//mxc:datafield[@tag="215"]/mxc:subfield[@code="a"]', ns)
        if extent_elem is not None:
            extent_text = extent_elem.text
            data["page_count"] = _parse_page_count(extent_text)

            physical_parts = [extent_text]

            # Illustrations (215$c)
            illus_elem = marc_record.find(
                './/mxc:datafield[@tag="215"]/mxc:subfield[@code="c"]', ns
            )
            if illus_elem is not None:
                illus_text = illus_elem.text
                data["has_illustrations"] = _has_illustrations(illus_text)
                physical_parts.append(illus_text)
            else:
                data["has_illustrations"] = False

            # Dimensions (215$d)
            dim_elem = marc_record.find('.//mxc:datafield[@tag="215"]/mxc:subfield[@code="d"]', ns)
            if dim_elem is not None:
                dim_text = dim_elem.text
                data["dimensions"] = dim_text
                physical_parts.append(dim_text)

            data["physical_size"] = ", ".join(physical_parts)

        # Series (225$a, 225$v)
        series_elem = marc_record.find('.//mxc:datafield[@tag="225"]/mxc:subfield[@code="a"]', ns)
        if series_elem is not None:
            data["collection"] = series_elem.text

        series_num_elem = marc_record.find(
            './/mxc:datafield[@tag="225"]/mxc:subfield[@code="v"]', ns
        )
        if series_num_elem is not None:
            data["series_number"] = series_num_elem.text

        # Summary (330$a)
        summary_elem = marc_record.find('.//mxc:datafield[@tag="330"]/mxc:subfield[@code="a"]', ns)
        if summary_elem is not None:
            data["description"] = summary_elem.text

        # Subject headings / keywords (606$a)
        keywords = _extract_all_text(
            marc_record, './/mxc:datafield[@tag="606"]/mxc:subfield[@code="a"]', ns
        )
        if keywords:
            data["keywords"] = keywords

        # Dewey classification number (676$a)
        dewey_elem = marc_record.find('.//mxc:datafield[@tag="676"]/mxc:subfield[@code="a"]', ns)
        if dewey_elem is not None and dewey_elem.text:
            data["dewey_number"] = clean_call_number(dewey_elem.text.strip())

        # Authors (700$a, 700$b, 701$a, 701$b)
        authors = []

        # Primary author (700)
        surname_700 = _extract_text(
            marc_record, './/mxc:datafield[@tag="700"]/mxc:subfield[@code="a"]', ns
        )
        forename_700 = _extract_text(
            marc_record, './/mxc:datafield[@tag="700"]/mxc:subfield[@code="b"]', ns
        )
        author_700 = _parse_author_name(surname_700, forename_700)
        if author_700:
            authors.append(author_700)

        # Additional authors (701)
        for datafield in marc_record.findall('.//mxc:datafield[@tag="701"]', ns):
            surname = _extract_text(datafield, './/mxc:subfield[@code="a"]', ns)
            forename = _extract_text(datafield, './/mxc:subfield[@code="b"]', ns)
            author = _parse_author_name(surname, forename)
            if author:
                authors.append(author)

        # Fallback to author from statement if no authors found
        if not authors and author_from_stmt:
            authors.append(author_from_stmt)

        if authors:
            data["authors"] = authors

        # Illustrators (702$a, 702$b)
        illustrators = []
        for datafield in marc_record.findall('.//mxc:datafield[@tag="702"]', ns):
            surname = _extract_text(datafield, './/mxc:subfield[@code="a"]', ns)
            forename = _extract_text(datafield, './/mxc:subfield[@code="b"]', ns)
            illustrator = _parse_author_name(surname, forename)
            if illustrator:
                illustrators.append(illustrator)

        # Fallback to illustrator from statement
        if not illustrators and illus_from_stmt:
            illustrators.append(illus_from_stmt)

        if illustrators:
            data["illustrators"] = illustrators

        # Default medium type (not in BNF data)
        data["medium_type"] = MediumType.LIVRE.value

        # Target audience (default for primary school books)
        data["target_audience"] = TargetAudience.CHILD.value

        logger.info(f"Successfully parsed BNF data for ISBN {data.get('isbn')}")
        return data

    except Exception as e:
        logger.exception(f"Error parsing UNIMARC XML: {e}")
        return None


class BNFClientError(RuntimeError):
    """Base error for malformed or unsuccessful BnF SRU responses."""


class BNFTransientError(BNFClientError):
    """SRU diagnostic indicating a temporary service failure."""


class BNFResponseError(BNFClientError):
    """Invalid or non-retryable SRU response."""


_SRW_NS = "http://www.loc.gov/zing/srw/"
_MXC_NS = "info:lc/xmlns/marcxchange-v2"
_SRW_NAMESPACES = {"srw": _SRW_NS, "mxc": _MXC_NS}
_MAX_SRU_RECORDS = 1000
_MAX_SRU_PAGES = 100


def _parse_sru_page(content: bytes) -> tuple[int, list[Optional[dict]], int]:
    """Return SRU total, parsed notices, and raw record count for pagination."""
    from lxml import etree

    try:
        root = etree.fromstring(content)
    except etree.XMLSyntaxError as exc:
        raise BNFResponseError("BnF returned invalid XML") from exc

    diagnostics = root.xpath(
        "/*[local-name()='searchRetrieveResponse']"
        "/*[local-name()='diagnostics']/*[local-name()='diagnostic']"
    )
    if diagnostics:
        diagnostic = diagnostics[0]
        uri = diagnostic.xpath("string(./*[local-name()='uri'])")
        details = diagnostic.xpath("string(./*[local-name()='details'])")
        message = diagnostic.xpath("string(./*[local-name()='message'])")
        description = ": ".join(part for part in (uri, details, message) if part)
        if uri.rstrip("/").endswith("/1/2"):
            raise BNFTransientError(f"Temporary BnF SRU diagnostic: {description}")
        raise BNFResponseError(f"BnF SRU diagnostic: {description or 'unspecified error'}")

    total_text = root.findtext(".//srw:numberOfRecords", namespaces=_SRW_NAMESPACES)
    try:
        total = int(total_text) if total_text is not None else None
    except ValueError as exc:
        raise BNFResponseError("BnF returned an invalid numberOfRecords") from exc
    if total is None or total < 0:
        raise BNFResponseError("BnF response has no valid numberOfRecords")

    raw_records = root.findall(".//srw:records/srw:record", namespaces=_SRW_NAMESPACES)
    parsed_records: list[Optional[dict]] = []
    for record in raw_records:
        marc_record = record.find(".//mxc:record", namespaces=_SRW_NAMESPACES)
        if marc_record is None:
            parsed_records.append(None)
            continue

        wrapper = etree.Element(
            f"{{{_SRW_NS}}}searchRetrieveResponse",
            nsmap={"srw": _SRW_NS, "mxc": _MXC_NS},
        )
        etree.SubElement(wrapper, f"{{{_SRW_NS}}}numberOfRecords").text = "1"
        records = etree.SubElement(wrapper, f"{{{_SRW_NS}}}records")
        srw_record = etree.SubElement(records, f"{{{_SRW_NS}}}record")
        record_data = etree.SubElement(srw_record, f"{{{_SRW_NS}}}recordData")
        record_data.append(marc_record)
        parsed_records.append(parse_unimarc_xml(etree.tostring(wrapper)))

    return total, parsed_records, len(raw_records)


class AsyncBNFClient(AsyncHTTPProviderClient):
    """Reusable asynchronous client for BnF SRU lookups and bulk ISBN retrieval.

    Use one instance for a whole job so HTTP connections are reused. The async
    context manager owns and closes its ``httpx.AsyncClient``. Bulk methods
    return parsed bibliographic dictionaries only; they never write to BCD's
    catalogue or create inventory items.
    """

    def __init__(
        self,
        *,
        url: Optional[str] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 2,
        batch_size: int = _MAX_SRU_RECORDS,
        page_size: int = _MAX_SRU_RECORDS,
        timeout: float = 20.0,
        max_attempts: int = 1,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        max_pages: int = _MAX_SRU_PAGES,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        if not 1 <= batch_size <= _MAX_SRU_RECORDS:
            raise ValueError(f"batch_size must be between 1 and {_MAX_SRU_RECORDS}")
        if not 1 <= page_size <= _MAX_SRU_RECORDS:
            raise ValueError(f"page_size must be between 1 and {_MAX_SRU_RECORDS}")
        if max_pages < 1:
            raise ValueError("max_pages must be positive")

        configured_rate = 1.0 / _MIN_REQUEST_INTERVAL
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
        self.url = url or _BNF_URL
        self.batch_size = batch_size
        self.page_size = page_size
        self.max_pages = max_pages

    def _is_retryable_error(self, error: Exception) -> bool:
        return isinstance(error, BNFTransientError) or super()._is_retryable_error(error)

    async def _fetch_page(
        self, params: dict[str, str], timeout: Optional[float] = None
    ) -> tuple[int, list[Optional[dict]], int]:
        result = await self._request(
            "POST",
            self.url,
            data=params,
            timeout=timeout,
            response_parser=lambda response: asyncio.to_thread(_parse_sru_page, response.content),
        )
        return result

    @staticmethod
    def _query_params(query: str, start_record: int, page_size: int) -> dict[str, str]:
        return {
            "version": "1.2",
            "operation": "searchRetrieve",
            "query": query,
            "recordSchema": "unimarcxchange",
            "maximumRecords": str(page_size),
            "startRecord": str(start_record),
        }

    async def _iter_query_records(
        self,
        query: str,
        *,
        page_size: int,
        maximum_results: Optional[int] = None,
        timeout: Optional[float] = None,
        max_pages: Optional[int] = None,
        raise_on_page_limit: bool = True,
        record_filter: Optional[Callable[[dict], bool]] = None,
    ) -> AsyncIterator[dict]:
        start_record = 1
        total_records: Optional[int] = None
        yielded = 0
        page_limit = self.max_pages if max_pages is None else min(max_pages, self.max_pages)
        if page_limit < 1:
            raise ValueError("max_pages must be positive")

        logger.info("BnF SRU search started")
        for _page_number in range(1, page_limit + 1):
            if total_records is not None and start_record > total_records:
                return
            total_records, records, raw_count = await self._fetch_page(
                self._query_params(query, start_record, page_size), timeout=timeout
            )
            if raw_count == 0 and start_record <= total_records:
                raise BNFResponseError(
                    f"BnF pagination stalled at startRecord={start_record} of {total_records}"
                )

            for record in records:
                if record is None or (record_filter is not None and not record_filter(record)):
                    continue
                record["_catalog_protocol"] = "sru"
                yield record
                yielded += 1
                if maximum_results is not None and yielded >= maximum_results:
                    return

            start_record += raw_count

        if raise_on_page_limit and total_records is not None and start_record <= total_records:
            raise BNFResponseError(
                f"BnF pagination exceeded the safety limit of {page_limit} pages"
            )

    _normalize_isbns = staticmethod(normalize_isbns)

    def _isbn_query(self, batch: list[str]) -> str:
        query_isbns = list(
            dict.fromkeys(form for isbn in batch for form in _isbn_search_forms(isbn))
        )
        return f'bib.isbn any "{" ".join(query_isbns)}"'

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Search one ISBN asynchronously and request at most one notice."""
        try:
            normalized = self._normalize_isbns([isbn])
        except ValueError:
            logger.warning("Invalid ISBN for BnF lookup: %r", isbn)
            return None
        if not normalized:
            return None
        query = self._isbn_query(normalized)
        async for record in self._iter_query_records(
            query,
            page_size=1,
            maximum_results=1,
            timeout=timeout,
            max_pages=1,
            raise_on_page_limit=False,
        ):
            return record
        return None

    async def find_covers(self, isbn: str, *, timeout: Optional[float] = None) -> list[str]:
        """Expose a parsed BnF notice cover through the shared cover interface."""
        notice = await self.search_by_isbn(isbn, timeout=timeout)
        cover_url = notice.get("cover_url") if notice else None
        return [cover_url] if cover_url else []

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search BnF by both title and author, returning bounded candidates."""
        clean_title = _clean_cql_term(title)
        clean_author = _clean_cql_term(author_lastname)
        if not clean_title or not clean_author:
            return []
        result_limit = min(max(int(limit), 1), 10)
        query = f'(bib.title all "{clean_title}") and (bib.author all "{clean_author}")'
        results = []
        async for record in self._iter_query_records(
            query,
            page_size=result_limit,
            maximum_results=result_limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        ):
            results.append(record)
        return results

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        """Search BnF title text asynchronously, capped at ten candidates."""
        clean_title = _clean_cql_term(query)
        if not clean_title:
            return []
        result_limit = min(max(int(limit), 1), 10)
        sru_query = f'bib.title all "{clean_title}"'
        results = []
        async for record in self._iter_query_records(
            sru_query,
            page_size=result_limit,
            maximum_results=result_limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        ):
            if record.get("title"):
                results.append(record)
        return results

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[dict]:
        """Yield notices batch-by-batch to keep memory bounded for large inputs."""
        normalized = self._normalize_isbns(isbns, strict=False)
        size = self.batch_size if batch_size is None else batch_size
        if not 1 <= size <= _MAX_SRU_RECORDS:
            raise ValueError(f"batch_size must be between 1 and {_MAX_SRU_RECORDS}")

        for offset in range(0, len(normalized), size):
            query = self._isbn_query(normalized[offset : offset + size])
            async for record in self._iter_query_records(
                query, page_size=self.page_size, timeout=timeout
            ):
                yield record

    async def search_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Fetch all matching notices in bounded-concurrency ISBN batches.

        Results are grouped in input-batch order. For inputs too large to keep
        all parsed notices in memory, consume :meth:`iter_many` instead.
        """
        normalized = self._normalize_isbns(isbns, strict=False)
        size = self.batch_size if batch_size is None else batch_size
        if not 1 <= size <= _MAX_SRU_RECORDS:
            raise ValueError(f"batch_size must be between 1 and {_MAX_SRU_RECORDS}")
        batches = [normalized[offset : offset + size] for offset in range(0, len(normalized), size)]

        async def fetch_batch(batch: list[str]) -> list[dict]:
            records = []
            async for record in self._iter_query_records(
                self._isbn_query(batch), page_size=self.page_size, timeout=timeout
            ):
                records.append(record)
            return records

        records = []
        work_window = max(1, self.max_concurrency * 4)
        for offset in range(0, len(batches), work_window):
            tasks = [
                asyncio.create_task(fetch_batch(batch))
                for batch in batches[offset : offset + work_window]
            ]
            try:
                batch_results = await asyncio.gather(*tasks)
            except BaseException:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            records.extend(record for batch in batch_results for record in batch)
        return records
