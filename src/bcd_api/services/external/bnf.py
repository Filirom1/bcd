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
from async_z3950 import isbn_search_forms, normalize_isbns, parse_unimarc_record_xml

from .bnf_marc_policy import (
    has_illustrations as _bnf_has_illustrations,
)
from .bnf_marc_policy import (
    parse_author_statement as _parse_bnf_author_statement,
)
from .bnf_marc_policy import (
    parse_binding_type as _parse_bnf_binding_type,
)
from .bnf_marc_policy import (
    parse_illustrator_statement as _parse_bnf_illustrator_statement,
)
from .catalog_client import AsyncHTTPProviderClient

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


def parse_unimarc_xml(xml_content: bytes) -> Optional[dict]:
    """Map BnF SRU UNIMARC and attach BnF-only front-cover metadata."""
    from lxml import etree

    namespaces = {
        "srw": "http://www.loc.gov/zing/srw/",
        "mxc": "info:lc/xmlns/marcxchange-v2",
    }
    try:
        root = etree.fromstring(xml_content)
    except etree.XMLSyntaxError as exc:
        logger.warning("Could not parse BnF SRU XML notice: %s", exc)
        return None
    total = root.findtext(".//srw:numberOfRecords", namespaces=namespaces)
    if total is not None:
        try:
            if int(total) == 0:
                return None
        except ValueError:
            logger.warning("BnF SRU response has an invalid numberOfRecords value %r", total)
            return None
    marc_record = root.find(".//mxc:record", namespaces)
    if marc_record is None:
        return None
    data = parse_unimarc_record_xml(
        marc_record,
        book_medium_type="Livre",
        periodical_medium_type="Périodique",
        default_target_audience="child",
        binding_type_parser=_parse_bnf_binding_type,
        author_statement_parser=_parse_bnf_author_statement,
        illustrator_statement_parser=_parse_bnf_illustrator_statement,
        illustration_detector=_bnf_has_illustrations,
    )
    if data is None:
        return None
    cover_url = _bnf_front_cover_url(marc_record, namespaces)
    if cover_url:
        data["cover_url"] = cover_url
    return data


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

        parsed_records.append(
            parse_unimarc_record_xml(
                marc_record,
                book_medium_type="Livre",
                periodical_medium_type="Périodique",
                default_target_audience="child",
            )
        )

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
                record["catalog_protocol"] = "sru"
                record["source_name"] = "bnf"
                yield record
                yielded += 1
                if maximum_results is not None and yielded >= maximum_results:
                    return

            start_record += raw_count

        if raise_on_page_limit and total_records is not None and start_record <= total_records:
            raise BNFResponseError(
                f"BnF pagination exceeded the safety limit of {page_limit} pages"
            )

    def _isbn_query(self, batch: list[str]) -> str:
        query_isbns = list(
            dict.fromkeys(form for isbn in batch for form in isbn_search_forms(isbn))
        )
        return f'bib.isbn any "{" ".join(query_isbns)}"'

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Search one ISBN asynchronously and request at most one notice."""
        try:
            normalized = normalize_isbns([isbn])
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
        normalized = normalize_isbns(isbns, strict=False)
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
        normalized = normalize_isbns(isbns, strict=False)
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
