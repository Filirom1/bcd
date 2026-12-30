"""Async Z39.50 catalogue client parameterized by endpoint and search profile.

This module intentionally implements only the supported Type-1 Search, Present,
and Close workflow. Provider and format behavior is supplied as profile data.
"""

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from typing import Optional, cast

from marc_records import canonical_isbn as _canonical_isbn
from marc_records import isbn_search_terms as _isbn_search_terms
from marc_records import normalize_isbns

from .client import AsyncZ3950Client, ConnectionFactory
from .connection import AsyncZ3950Connection
from .profile import Bib1Attributes, RecordParser, Z3950Profile, Z3950TargetConfig
from .query import AND, OR, BooleanOperator, BooleanQuery, Query, SearchTerm

MappedRecord = dict[str, object]

logger = logging.getLogger(__name__)


class AsyncZ3950CatalogClient:
    """Optional catalogue projection and semantic-search layer over raw Z39.50."""

    def __init__(
        self,
        *,
        target: Z3950TargetConfig,
        profile: Z3950Profile,
        timeout: Optional[float] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 1,
        page_size: int = 1000,
        max_pages: int = 100,
        max_results: Optional[int] = None,
        max_attempts: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        batch_size: Optional[int] = None,
        connection_factory: ConnectionFactory = AsyncZ3950Connection,
        sleep=None,
    ) -> None:
        if max_results is not None and (
            isinstance(max_results, bool) or not isinstance(max_results, int) or max_results < 1
        ):
            raise ValueError("max_results must be a positive integer when configured")
        self.target = target
        self.profile = profile
        self.max_results = max_results
        self.batch_size = profile.catalog.isbn_bulk_batch_size if batch_size is None else batch_size
        if not 1 <= self.batch_size <= profile.catalog.isbn_bulk_batch_size:
            raise ValueError(
                f"batch_size must be between 1 and {profile.catalog.isbn_bulk_batch_size}"
            )
        self._transport = AsyncZ3950Client(
            target=target,
            profile=profile,
            timeout=timeout,
            rate_limit=rate_limit,
            max_concurrency=max_concurrency,
            page_size=page_size,
            max_pages=max_pages,
            max_attempts=max_attempts,
            retry_base_delay=retry_base_delay,
            retry_max_delay=retry_max_delay,
            connection_factory=connection_factory,
            sleep=sleep,
        )
        self.timeout = self._transport.timeout
        self.max_concurrency = self._transport.max_concurrency
        self.page_size = self._transport.page_size
        self.max_pages = self._transport.max_pages
        self.max_attempts = self._transport.max_attempts
        self._opened = False

    async def __aenter__(self):
        if self._opened:
            raise RuntimeError(f"Z39.50 client profile {self.profile.name!r} is already open")
        await self._transport.__aenter__()
        self._opened = True
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        self._opened = False
        await self._transport.__aexit__(exc_type, exc_value, traceback)

    async def _search(
        self,
        query: Query,
        *,
        limit: Optional[int],
        timeout: Optional[float],
        max_pages: Optional[int] = None,
        record_filter: Optional[Callable[[MappedRecord], bool]] = None,
        record_parser: Optional[RecordParser] = None,
        parser_options: Optional[Mapping[str, object]] = None,
    ) -> list[MappedRecord]:
        if not self._opened:
            raise RuntimeError(f"Use profile {self.profile.name!r} inside 'async with'")
        parse_record = record_parser or self.profile.record.parser
        if parse_record is None:
            raise ValueError("Mapped searches require a record parser or record_parser override")
        raw_result_records = await self._transport.search(
            query,
            limit=limit,
            timeout=timeout,
            max_pages=max_pages,
        )
        effective_parser_options = (
            self.profile.record.parser_options if record_parser is None else (parser_options or {})
        )
        records: list[MappedRecord] = []
        for raw_record in raw_result_records:
            try:
                record = parse_record(
                    raw_record,
                    encoding=self.profile.record.encoding,
                    **effective_parser_options,
                )
            except Exception as exc:
                logger.warning("Skipping malformed %s record: %s", self.profile.name, exc)
                continue
            if record and (record_filter is None or record_filter(record)):
                records.append(record)
                if limit is not None and len(records) >= limit:
                    break
        return records

    def _validate_limit(self, limit: int) -> int:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("limit must be a positive integer")
        if self.max_results is not None and limit > self.max_results:
            raise ValueError(f"limit {limit} exceeds the configured max_results={self.max_results}")
        return limit

    def _attributes(self, semantic_index: str) -> Bib1Attributes:
        try:
            if self.profile.query is None:
                raise KeyError(semantic_index)
            return self.profile.query.index_attributes[semantic_index]
        except KeyError as exc:
            raise ValueError(
                f"Z39.50 profile {self.profile.name!r} does not define "
                f"the {semantic_index!r} search index"
            ) from exc

    async def search_by_isbn(
        self, isbn: str, *, timeout: Optional[float] = None
    ) -> Optional[MappedRecord]:
        try:
            normalized = normalize_isbns([isbn])
        except ValueError:
            logger.warning("Invalid ISBN for %s lookup: %r", self.profile.name, isbn)
            return None
        if not normalized:
            return None
        query = self.build_index_query("isbn", normalized[0], expand_isbn_forms=True)
        records = await self._search(query, limit=1, timeout=timeout, max_pages=1)
        return records[0] if records else None

    def _query_text(self, value: str) -> str:
        if self.profile.query is not None and self.profile.query.query_normalizer is not None:
            value = self.profile.query.query_normalizer(value or "")
        return _normalize_query_term(value)

    def _build_index_query(
        self,
        semantic_index: str,
        value: str,
        *,
        term_mode: str,
        normalize_with_profile: bool,
        max_terms: Optional[int],
    ) -> tuple[str, Query | None]:
        attributes = self._attributes(semantic_index)
        normalized = (
            self._query_text(value) if normalize_with_profile else _normalize_query_term(value)
        )
        if not normalized:
            return normalized, None
        if term_mode not in {"single", "and_words", "first_word"}:
            raise ValueError(f"Unsupported Z39.50 term mode: {term_mode!r}")
        if max_terms is not None and max_terms < 1:
            raise ValueError("max_terms must be positive")
        if term_mode == "and_words":
            words = normalized.split()
            terms = words if max_terms is None else words[:max_terms]
        elif term_mode == "first_word":
            terms = normalized.split()[:1]
        else:
            terms = [normalized]
        query: Query = SearchTerm(terms[0], attributes)
        if term_mode == "and_words":
            for term in terms[1:]:
                query = BooleanQuery(AND, query, SearchTerm(term, attributes))
        return normalized, query

    def build_index_query(
        self,
        semantic_index: str,
        value: str,
        *,
        term_mode: str = "single",
        expand_isbn_forms: bool = False,
        normalize_with_profile: bool = False,
        max_terms: Optional[int] = None,
    ) -> Query:
        """Build a Type-1 query term from a profile index without hidden policies.

        One term is the generic default. Word splitting, profile-specific query
        normalization and ISBN-10/13 expansion are explicit opt-ins; convenience
        methods such as ``search_by_text`` may use their profile defaults.
        """
        if semantic_index == "isbn" and expand_isbn_forms:
            attributes = self._attributes(semantic_index)
            normalized = (
                self._query_text(value) if normalize_with_profile else _normalize_query_term(value)
            )
            if not normalized:
                raise ValueError("A Z39.50 index query requires a non-empty search value")
            isbn_values = normalize_isbns([normalized])
            if not isbn_values:
                raise ValueError("An ISBN index query requires a valid ISBN")
            terms = [SearchTerm(form, attributes) for form in _isbn_search_terms(isbn_values)]
            query: Query = terms[0]
            for term in terms[1:]:
                query = BooleanQuery(OR, query, term)
            return query

        _normalized, query = self._build_index_query(
            semantic_index,
            value,
            term_mode=term_mode,
            normalize_with_profile=normalize_with_profile,
            max_terms=max_terms,
        )
        if query is None:
            raise ValueError("A Z39.50 index query requires a non-empty search value")
        return query

    async def search_by_query(
        self,
        query: Query,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
        record_filter: Optional[Callable[[MappedRecord], bool]] = None,
        record_parser: Optional[RecordParser] = None,
        parser_options: Optional[Mapping[str, object]] = None,
    ) -> list[MappedRecord]:
        """Execute a composed Type-1 query and parse records with the profile.

        Supply ``record_parser`` for another record form (for example, the
        profile's authority parser); the normal profile parser is used by default.
        """
        records = await self._search(
            query,
            limit=self._validate_limit(limit),
            timeout=timeout,
            record_filter=record_filter,
            record_parser=record_parser,
            parser_options=parser_options,
        )
        return cast(list[MappedRecord], records)

    async def search_raw_by_query(
        self, query: Query, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[bytes]:
        """Execute a Type-1 query and return original MARC/record bytes unchanged."""
        return await self._transport.search(
            query,
            limit=self._validate_limit(limit),
            timeout=timeout,
        )

    async def search_by_index(
        self,
        semantic_index: str,
        value: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[MappedRecord]:
        """Search one semantic index declared by the optional query profile."""
        if not isinstance(value, str) or not _normalize_query_term(value):
            return []
        query = self.build_index_query(semantic_index, value)
        return await self.search_by_query(query, limit=limit, timeout=timeout)

    async def search_by_issn(
        self, issn: str, *, timeout: Optional[float] = None
    ) -> Optional[MappedRecord]:
        """Search the configured ISSN index when the profile provides one."""
        normalized = (issn or "").strip().upper()
        if not re.fullmatch(r"\d{4}-\d{3}[\dX]", normalized):
            return None
        records = await self.search_by_index("issn", normalized, limit=1, timeout=timeout)
        return records[0] if records else None

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[MappedRecord]:
        limit = self._validate_limit(limit)
        query_profile = self.profile.query
        if query_profile is None:
            raise ValueError("Profile does not define semantic title indexes")
        title, query_tree = self._build_index_query(
            "title",
            query,
            term_mode=query_profile.title_search_mode,
            normalize_with_profile=True,
            max_terms=query_profile.max_title_terms,
        )
        if query_tree is None:
            return []
        records = await self._search(
            query_tree,
            limit=limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        )
        ranker = self.profile.catalog.result_ranker
        if ranker is not None:
            records = ranker(records, title, None)
        return records

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[MappedRecord]:
        limit = self._validate_limit(limit)
        query_profile = self.profile.query
        if query_profile is None:
            raise ValueError("Profile does not define semantic title/author indexes")
        clean_title, title_query = self._build_index_query(
            "title",
            title,
            term_mode=query_profile.title_search_mode,
            normalize_with_profile=True,
            max_terms=query_profile.max_title_terms,
        )
        author_term, author_query = self._build_index_query(
            "author",
            author_lastname,
            term_mode=query_profile.author_search_mode,
            normalize_with_profile=True,
            max_terms=None,
        )
        if title_query is None or author_query is None:
            return []
        query = BooleanQuery(AND, title_query, author_query)
        raw_limit = limit
        records = await self._search(
            query,
            limit=raw_limit,
            timeout=timeout,
            record_filter=lambda record: bool(record.get("title")),
        )
        ranker = self.profile.catalog.result_ranker
        return ranker(records, clean_title, author_term) if ranker is not None else records

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[MappedRecord]:
        query_limit = self.profile.catalog.isbn_query_batch_limit
        if not query_limit:
            normalized = normalize_isbns(isbns, strict=False)
            window_size = self.batch_size if batch_size is None else batch_size
            if not 1 <= window_size <= self.profile.catalog.isbn_bulk_batch_size:
                raise ValueError(
                    f"batch_size must be between 1 and {self.profile.catalog.isbn_bulk_batch_size}"
                )
            semaphore = asyncio.Semaphore(max(1, self.max_concurrency))

            async def lookup(isbn: str) -> Optional[MappedRecord]:
                async with semaphore:
                    return await self.search_by_isbn(isbn, timeout=timeout)

            for offset in range(0, len(normalized), window_size):
                tasks = [
                    asyncio.create_task(lookup(isbn))
                    for isbn in normalized[offset : offset + window_size]
                ]
                try:
                    results = await asyncio.gather(*tasks)
                except BaseException:
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    raise
                for record in results:
                    if record:
                        yield record
            return

        normalized = normalize_isbns(isbns, strict=False)
        configured_batch_size = self.batch_size
        window_size = configured_batch_size if batch_size is None else batch_size
        if not 1 <= window_size <= self.profile.catalog.isbn_bulk_batch_size:
            raise ValueError(
                f"batch_size must be between 1 and {self.profile.catalog.isbn_bulk_batch_size}"
            )

        query_profile = self.profile.query
        if query_profile is None:
            raise ValueError("Profile does not define an ISBN index")

        for offset in range(0, len(normalized), window_size):
            requested_batch = normalized[offset : offset + window_size]
            grouped_records: dict[str, list[MappedRecord]] = {}
            ungrouped_records = []
            requested_by_canonical: dict[str, list[str]] = {}
            for isbn in requested_batch:
                canonical = _canonical_isbn(isbn)
                if canonical:
                    requested_by_canonical.setdefault(canonical, []).append(isbn)

            query_batches = _chunk_isbn_inputs(requested_batch, query_limit)
            for query_batch in query_batches:
                query_terms = [
                    SearchTerm(form, self._attributes("isbn"))
                    for form in _isbn_search_terms(query_batch)
                ]
                query: Query = _combine_queries(OR, query_terms)
                for record in await self._search(query, limit=None, timeout=timeout):
                    record_isbns = [record.get("isbn") or ""]
                    isbns_value = record.get("isbns")
                    if isinstance(isbns_value, (list, tuple, set, frozenset)):
                        record_isbns.extend(
                            value for value in isbns_value if isinstance(value, str)
                        )
                    canonicals = {
                        canonical
                        for value in record_isbns
                        if (canonical := _canonical_isbn(value)) is not None
                    }
                    matching_isbns = {
                        requested
                        for canonical in canonicals
                        for requested in requested_by_canonical.get(canonical, ())
                    }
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

    async def search_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> list[MappedRecord]:
        """Collect matching records using bounded ISBN batches."""
        return [
            record async for record in self.iter_many(isbns, batch_size=batch_size, timeout=timeout)
        ]


def _combine_queries(operator: BooleanOperator, queries: list[Query]) -> Query:
    if not queries:
        raise ValueError("At least one query term is required")
    query = queries[0]
    for next_query in queries[1:]:
        query = BooleanQuery(operator, query, next_query)
    return query


def _chunk_isbn_inputs(isbns: list[str], max_query_terms: int) -> list[list[str]]:
    batches: list[list[str]] = []
    current: list[str] = []
    current_terms = 0
    for isbn in isbns:
        form_count = len(_isbn_search_terms([isbn]))
        if current and current_terms + form_count > max_query_terms:
            batches.append(current)
            current = []
            current_terms = 0
        current.append(isbn)
        current_terms += form_count
    if current:
        batches.append(current)
    return batches


def _normalize_query_term(value: str) -> str:
    """Normalize whitespace/control characters while preserving query punctuation."""
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", value or "").split())
