"""BNF SRU API Integration Service

This module provides async integration with the BNF (Bibliothèque nationale de
France) SRU API for bibliographic record lookup using UNIMARC. The reusable
``AsyncBNFClient`` supports batch retrieval and pagination.

Reference: /specs/001-school-library-system/contracts/bnf-sru-api.md
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import replace
from typing import Optional

import httpx
from async_sru import (
    BNF_UNIMARCXCHANGE_RECORD_PROFILE,
    AsyncSRUClient,
    SRUProfile,
    SRUQueryProfile,
    SRUTargetConfig,
)
from async_sru.errors import SRUResponseError, SRUTransientError
from marc_records import (
    MARCRecordError,
    isbn_search_terms,
    normalize_isbns,
    normalize_issn,
    parse_marcxml_record,
)

from .covers import BNFCoverLookup
from .records import map_bnf_unimarc_record

logger = logging.getLogger(__name__)

_BNF_URL = "https://catalogue.bnf.fr/api/SRU"


def _parse_bnf_unimarc_record_xml(
    xml_content,
    *,
    book_medium_type: str = "book",
    periodical_medium_type: str = "periodical",
    default_target_audience: Optional[str] = None,
) -> Optional[dict]:
    """Map BnF MarcXchange through the same UNIMARC pipeline as Z39.50."""
    try:
        record = parse_marcxml_record(xml_content)
        if record is None:
            return None
        return map_bnf_unimarc_record(
            record,
            book_medium_type=book_medium_type,
            periodical_medium_type=periodical_medium_type,
            default_target_audience=default_target_audience,
        )
    except MARCRecordError as exc:
        logger.warning("Could not parse BnF MarcXchange record: %s", exc)
        return None


def parse_unimarc_xml(xml_content: bytes) -> Optional[dict]:
    """Parse one BnF SRU result with the shared BnF UNIMARC projection."""
    return _parse_bnf_unimarc_record_xml(
        xml_content,
        book_medium_type="Livre",
        periodical_medium_type="Périodique",
        default_target_audience="child",
    )


class BNFClientError(RuntimeError):
    """Base error for malformed or unsuccessful BnF SRU responses."""


class BNFTransientError(BNFClientError):
    """SRU diagnostic indicating a temporary service failure."""


class BNFResponseError(BNFClientError):
    """Invalid or non-retryable SRU response."""


_MAX_SRU_RECORDS = 1000
_MAX_SRU_PAGES = 100


class AsyncBNFClient:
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
        cover_transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        if not 1 <= batch_size <= _MAX_SRU_RECORDS:
            raise ValueError(f"batch_size must be between 1 and {_MAX_SRU_RECORDS}")
        if not 1 <= page_size <= _MAX_SRU_RECORDS:
            raise ValueError(f"page_size must be between 1 and {_MAX_SRU_RECORDS}")
        if max_pages < 1:
            raise ValueError("max_pages must be positive")

        self.url = url or _BNF_URL
        target = SRUTargetConfig(
            endpoint=self.url,
            version="1.2",
            timeout=timeout,
            rate_limit=1.0 if rate_limit is None else rate_limit,
        )
        profile = SRUProfile(
            name="bnf-unimarcxchange",
            record=replace(
                BNF_UNIMARCXCHANGE_RECORD_PROFILE,
                parser=_parse_bnf_unimarc_record_xml,
                parser_options={
                    "book_medium_type": "Livre",
                    "periodical_medium_type": "Périodique",
                    "default_target_audience": "child",
                },
            ),
            query=SRUQueryProfile(
                indexes={
                    "isbn": "bib.isbn",
                    "issn": "bib.issn",
                    "title": "bib.title",
                    "author": "bib.author",
                },
                relations={"isbn": "any", "issn": "any", "title": "all", "author": "all"},
            ),
        )
        self._sru = AsyncSRUClient(
            target=target,
            profile=profile,
            max_concurrency=max_concurrency,
            page_size=page_size,
            max_page_size=_MAX_SRU_RECORDS,
            max_pages=max_pages,
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            transport=transport,
            sleep=sleep,
        )
        self.batch_size = batch_size
        self._cover_lookup = BNFCoverLookup(timeout=timeout, transport=cover_transport)

    def __getattr__(self, name: str):
        client = self.__dict__.get("_sru")
        if client is None:
            raise AttributeError(name)
        return getattr(client, name)

    async def __aenter__(self) -> "AsyncBNFClient":
        await self._sru.__aenter__()
        try:
            await self._cover_lookup.__aenter__()
        except BaseException:
            await self._sru.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        try:
            await self._sru.__aexit__(exc_type, exc_value, traceback)
        finally:
            await self._cover_lookup.__aexit__(None, None, None)

    async def _query_records(
        self,
        query: str,
        *,
        maximum_results: Optional[int] = None,
        timeout: Optional[float] = None,
        max_pages: Optional[int] = None,
        record_filter: Optional[Callable[[dict], bool]] = None,
    ) -> list[dict]:
        page_limit = self.max_pages if max_pages is None else min(max_pages, self.max_pages)
        if page_limit < 1:
            raise ValueError("max_pages must be positive")
        requested_limit = (
            maximum_results
            if maximum_results is not None
            else self.page_size * page_limit + (1 if max_pages is None else 0)
        )
        logger.info("BnF SRU search started")
        try:
            records = await self.search_by_query(
                query,
                limit=requested_limit,
                timeout=timeout,
                max_pages=max_pages,
            )
        except SRUTransientError as exc:
            raise BNFTransientError(str(exc)) from exc
        except SRUResponseError as exc:
            raise BNFResponseError(str(exc)) from exc
        selected = []
        for record in records:
            if not isinstance(record, dict) or (
                record_filter is not None and not record_filter(record)
            ):
                continue
            record["catalog_protocol"] = "sru"
            record["source_name"] = "bnf"
            selected.append(record)
            if maximum_results is not None and len(selected) >= maximum_results:
                break
        return selected

    def _isbn_query(self, batch: list[str]) -> str:
        query_isbns = isbn_search_terms(batch)
        return self.build_cql_query("isbn", " ".join(query_isbns))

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
        records = await self._query_records(
            query,
            maximum_results=1,
            timeout=timeout,
            max_pages=1,
        )
        return records[0] if records else None

    async def search_by_issn(self, issn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        """Search one ISSN asynchronously and request at most one notice."""
        normalized = normalize_issn(issn or "")
        if not normalized:
            logger.warning("Invalid ISSN for BnF lookup: %r", issn)
            return None
        records = await self._query_records(
            self.build_cql_query("issn", normalized),
            maximum_results=1,
            timeout=timeout,
            max_pages=1,
        )
        return records[0] if records else None

    async def find_covers(self, isbn: str, *, timeout: Optional[float] = None) -> list[str]:
        """Expose a parsed BnF notice cover through the shared cover interface."""
        notice = await self.search_by_isbn(isbn, timeout=timeout)
        ark = notice.get("ark") if notice else None
        cover_url = (
            await self._cover_lookup.find_cover_by_ark(ark, timeout=timeout) if ark else None
        )
        return [cover_url] if cover_url else []

    async def find_cover_by_ark(
        self, ark: str, *, timeout: Optional[float] = None
    ) -> Optional[str]:
        return await self._cover_lookup.find_cover_by_ark(ark, timeout=timeout)

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Search BnF by both title and author, returning bounded candidates."""
        if not title.strip() or not author_lastname.strip():
            return []
        result_limit = min(max(int(limit), 1), 10)
        query = (
            f'({self.build_cql_query("title", title)}) and '
            f'({self.build_cql_query("author", author_lastname)})'
        )
        results = await self._query_records(
            query,
            maximum_results=result_limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        )
        return results

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        """Search BnF title text asynchronously, capped at ten candidates."""
        if not query.strip():
            return []
        result_limit = min(max(int(limit), 1), 10)
        sru_query = self.build_cql_query("title", query)
        results = await self._query_records(
            sru_query,
            maximum_results=result_limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        )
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
            for record in await self._query_records(query, timeout=timeout):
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
            return await self._query_records(self._isbn_query(batch), timeout=timeout)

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
