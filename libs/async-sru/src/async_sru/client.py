"""Generic asynchronous SRU searchRetrieve and Explain client."""

import asyncio
import logging
import random
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Any, Optional, TypeVar
from xml.etree import ElementTree as ET

import httpx

from .errors import (
    SRUDiagnostic,
    SRUDiagnosticError,
    SRUResponseError,
    SRUTransientError,
)
from .profile import (
    SRUProfile,
    SRURecordParser,
    SRUTargetConfig,
    is_cql_relation,
    quote_cql_term,
)

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}
_ResponseT = TypeVar("_ResponseT")


def _local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _child(element: ET.Element, name: str) -> Optional[ET.Element]:
    return next(
        (node for node in element if _local_name(node) == name),
        None,
    )


def _text(element: Optional[ET.Element]) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def _fields(element: Optional[ET.Element]) -> dict[str, str]:
    if element is None:
        return {}
    return {
        _local_name(child): _text(child)
        for child in element
        if _text(child)
    }


@dataclass(frozen=True)
class SRURecord:
    """One raw SRU record, including its schema and parsed XML payload."""

    record_schema: str
    record_position: Optional[int]
    data: Optional[ET.Element]
    parsed_data: Any = None
    diagnostic: Optional[SRUDiagnostic] = None

    @property
    def raw_xml(self) -> bytes:
        return ET.tostring(self.data, encoding="utf-8") if self.data is not None else b""


@dataclass(frozen=True)
class SRUResponse:
    """Parsed searchRetrieve response envelope."""

    version: str
    number_of_records: int
    records: tuple[SRURecord, ...]
    next_record_position: Optional[int] = None
    raw_xml: bytes = b""


@dataclass(frozen=True)
class SRUExplainIndex:
    name: str
    title: str = ""
    set_name: str = ""
    set_identifier: str = ""
    relation_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class SRUExplainSchema:
    identifier: str
    name: str = ""
    title: str = ""
    location: str = ""


@dataclass(frozen=True)
class SRUExplainRecord:
    """Useful Explain metadata plus the original Explain XML record."""

    version: str
    server_info: Mapping[str, str]
    database_info: Mapping[str, str]
    indexes: tuple[SRUExplainIndex, ...]
    schemas: tuple[SRUExplainSchema, ...]
    raw_xml: bytes

    @property
    def index_names(self) -> tuple[str, ...]:
        return tuple(index.name for index in self.indexes)

    @property
    def schema_identifiers(self) -> tuple[str, ...]:
        return tuple(schema.identifier for schema in self.schemas)

    def supports_index(self, name: str) -> bool:
        return any(index.name == name for index in self.indexes)

    def supports_schema(self, identifier: str) -> bool:
        return identifier in self.schema_identifiers


def _parse_xml(content: bytes, operation: str) -> ET.Element:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise SRUResponseError("SRU server returned invalid XML") from exc
    diagnostics = [
        diagnostic
        for container in root
        if _local_name(container) == "diagnostics"
        for diagnostic in container
        if _local_name(diagnostic) == "diagnostic"
    ]
    if diagnostics:
        diagnostic = diagnostics[0]
        values = {_local_name(node): _text(node) for node in diagnostic}
        parsed = SRUDiagnostic(
            uri=values.get("uri", ""),
            message=values.get("message", ""),
            details=values.get("details", ""),
        )
        error_type = SRUTransientError if parsed.retryable else SRUDiagnosticError
        raise error_type(parsed)
    expected_root = (
        "searchRetrieveResponse" if operation == "searchRetrieve" else "explainResponse"
    )
    if _local_name(root) != expected_root:
        raise SRUResponseError(
            f"SRU {operation} response has unexpected root element {_local_name(root)!r}"
        )
    return root


def _parse_search_response(
    content: bytes,
    *,
    record_parser: Optional[SRURecordParser] = None,
    parser_options: Optional[Mapping[str, object]] = None,
    record_packing: str = "xml",
) -> SRUResponse:
    root = _parse_xml(content, "searchRetrieve")
    total_text = _text(_child(root, "numberOfRecords"))
    try:
        total = int(total_text)
    except (TypeError, ValueError) as exc:
        raise SRUResponseError("SRU response has no valid numberOfRecords") from exc
    if total < 0:
        raise SRUResponseError("SRU response has a negative numberOfRecords")

    records_container = _child(root, "records")
    records: list[SRURecord] = []
    if records_container is not None:
        for record in records_container:
            if _local_name(record) != "record":
                continue
            schema = _text(_child(record, "recordSchema"))
            position_text = _text(_child(record, "recordPosition"))
            try:
                position = int(position_text) if position_text else None
            except ValueError as exc:
                raise SRUResponseError("SRU response has an invalid recordPosition") from exc
            data = _child(record, "recordData")
            parsed = None
            diagnostic = None
            if schema.rstrip("/").endswith("diagnostics-v1.1"):
                diagnostic_container = _child(data, "diagnostics") if data is not None else None
                diagnostic_node = _child(data, "diagnostic") if data is not None else None
                if diagnostic_node is None and diagnostic_container is not None:
                    diagnostic_node = _child(diagnostic_container, "diagnostic")
                if diagnostic_node is not None:
                    values = {_local_name(node): _text(node) for node in diagnostic_node}
                    diagnostic = SRUDiagnostic(
                        uri=values.get("uri", ""),
                        message=values.get("message", ""),
                        details=values.get("details", ""),
                    )
            packing = _text(_child(record, "recordPacking")) or record_packing
            if data is not None and diagnostic is None and packing == "string":
                packed_xml = "".join(data.itertext()).strip()
                try:
                    data = ET.fromstring(packed_xml)
                except ET.ParseError as exc:
                    logger.warning("Skipping malformed string-packed SRU record: %s", exc)
                    data = None
            if data is not None and record_parser is not None and diagnostic is None:
                try:
                    parsed = record_parser(data, **(parser_options or {}))
                except Exception as exc:
                    logger.warning("Skipping malformed SRU record: %s", exc)
            records.append(SRURecord(schema, position, data, parsed, diagnostic))

    next_text = _text(_child(root, "nextRecordPosition"))
    try:
        next_position = int(next_text) if next_text else None
    except ValueError as exc:
        raise SRUResponseError("SRU response has an invalid nextRecordPosition") from exc
    return SRUResponse(
        _text(_child(root, "version")),
        total,
        tuple(records),
        next_position,
        content,
    )


def _parse_explain_response(content: bytes) -> tuple[str, Optional[ET.Element]]:
    root = _parse_xml(content, "explain")
    version = _text(_child(root, "version"))
    record = _child(root, "record")
    data = _child(record, "recordData") if record is not None else None
    explain = _child(data, "explain") if data is not None else None
    return version, explain if explain is not None else data


def _explain_record(version: str, element: ET.Element) -> SRUExplainRecord:
    server = _child(element, "serverInfo")
    database = _child(element, "databaseInfo")
    set_info = _child(element, "setInfo")
    index_info = _child(element, "indexInfo")
    schema_info = _child(element, "schemaInfo")

    set_identifiers = {
        node.get("name", ""): node.get("identifier", "")
        for node in (set_info if set_info is not None else ())
        if _local_name(node) == "set" and node.get("name")
    }
    if index_info is not None:
        set_identifiers.update(
            {
                node.get("name", ""): node.get("identifier", "")
                for node in index_info
                if _local_name(node) == "indexSet" and node.get("name")
            }
        )

    indexes: list[SRUExplainIndex] = []
    if index_info is not None:
        for index in index_info:
            if _local_name(index) != "index":
                continue
            map_node = _child(index, "map")
            name_node = _child(map_node, "name") if map_node is not None else None
            local_name = _text(name_node)
            title = _text(_child(index, "title"))
            set_node = _child(map_node, "set") if map_node is not None else None
            set_name = (
                name_node.get("set", "") or name_node.get("indexSet", "")
                if name_node is not None
                else set_node.get("name", "") if set_node is not None else ""
            )
            name = (
                f"{set_name}.{local_name}"
                if set_name and local_name and not local_name.startswith(f"{set_name}.")
                else local_name
            )
            relations = _child(index, "configInfo")
            relation_names = tuple(
                _text(node) or node.get("type", "")
                for node in (relations if relations is not None else ())
                if _local_name(node) == "supports"
                and (_text(node) or node.get("type"))
            )
            indexes.append(
                SRUExplainIndex(
                    name=name,
                    title=title,
                    set_name=set_name,
                    set_identifier=(
                        set_node.get("identifier", "")
                        if set_node is not None
                        else set_identifiers.get(set_name, "")
                    ),
                    relation_names=relation_names,
                )
            )

    schemas: list[SRUExplainSchema] = []
    if schema_info is not None:
        for schema in schema_info:
            if _local_name(schema) != "schema":
                continue
            location = _child(schema, "location")
            schemas.append(
                SRUExplainSchema(
                    identifier=schema.get("identifier", ""),
                    name=schema.get("name", ""),
                    title=_text(_child(schema, "title")),
                    location=" ".join(
                        _text(node) or node.get("href", "")
                        for node in (location if location is not None else ())
                        if _text(node) or node.get("href")
                    ),
                )
            )
    else:
        # Some SRU/Z39.50 gateways publish the supported MARC syntaxes in
        # Explain's non-standard retrievalinfo section instead of schemaInfo.
        retrieval_info = _child(element, "retrievalinfo")
        if retrieval_info is not None:
            for retrieval in retrieval_info:
                if _local_name(retrieval) != "retrieval":
                    continue
                syntax = retrieval.get("syntax", "")
                name = retrieval.get("name", "")
                schemas.append(
                    SRUExplainSchema(
                        identifier=retrieval.get("identifier", "") or syntax,
                        name=name or syntax,
                        title=name or syntax,
                    )
                )

    return SRUExplainRecord(
        version=version,
        server_info=_fields(server),
        database_info=_fields(database),
        indexes=tuple(indexes),
        schemas=tuple(schemas),
        raw_xml=ET.tostring(element, encoding="utf-8"),
    )


class AsyncSRUClient:
    """Reusable asynchronous SRU client driven by endpoint and record profiles.

    ``search_retrieve`` returns raw XML records. ``search_by_query`` applies
    the optional record-profile parser. Explain metadata is cached per open
    client and can be refreshed on demand.
    """

    def __init__(
        self,
        *,
        target: SRUTargetConfig,
        profile: SRUProfile,
        timeout: Optional[float] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 2,
        page_size: int = 100,
        max_page_size: int = 1000,
        max_pages: int = 100,
        max_attempts: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        if max_concurrency < 1 or max_attempts < 1:
            raise ValueError("max_concurrency and max_attempts must be positive")
        if not 1 <= page_size <= max_page_size or max_page_size < 1 or max_pages < 1:
            raise ValueError("Invalid SRU page size or pagination limit")
        if retry_base_delay < 0 or retry_max_delay < retry_base_delay:
            raise ValueError("Retry delays must be non-negative and max >= base")
        self.target = target
        self.profile = profile
        self.timeout = target.timeout if timeout is None else timeout
        self.rate_limit = target.rate_limit if rate_limit is None else rate_limit
        if self.timeout <= 0 or self.rate_limit < 0:
            raise ValueError("Invalid SRU timeout or rate limit")
        self.request_interval = 1.0 / self.rate_limit if self.rate_limit else 0.0
        self.max_concurrency = max_concurrency
        self.page_size = page_size
        self.max_page_size = max_page_size
        self.max_pages = max_pages
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.transport = transport
        self._sleep = sleep or asyncio.sleep
        self._client: Optional[httpx.AsyncClient] = None
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._rate_lock: Optional[asyncio.Lock] = None
        self._next_request_at = 0.0
        self._explain_cache: Optional[SRUExplainRecord] = None

    async def __aenter__(self) -> "AsyncSRUClient":
        if self._client is not None:
            raise RuntimeError(f"SRU profile {self.profile.name!r} is already open")
        self._client = httpx.AsyncClient(
            transport=self.transport,
            timeout=self.timeout,
            headers=dict(self.target.headers),
            auth=self.target.auth,
        )
        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._rate_lock = asyncio.Lock()
        self._next_request_at = 0.0
        self._explain_cache = None
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        try:
            if self._client is not None:
                await self._client.aclose()
        finally:
            self._client = None
            self._semaphore = None
            self._rate_lock = None
            self._explain_cache = None

    async def _run_parser(self, parser: Callable[..., _ResponseT], *args, **kwargs) -> _ResponseT:
        if self._client is None:
            raise RuntimeError(f"Use SRU profile {self.profile.name!r} inside 'async with'")
        return parser(*args, **kwargs)

    async def _pace(self) -> None:
        assert self._rate_lock is not None
        async with self._rate_lock:
            delay = self._next_request_at - time.monotonic()
            if delay > 0:
                await self._sleep(delay)
            self._next_request_at = time.monotonic() + self.request_interval

    async def _request(
        self,
        params: Mapping[str, str],
        *,
        response_parser: Callable[[bytes], _ResponseT],
        timeout: Optional[float] = None,
    ) -> _ResponseT:
        if self._client is None or self._semaphore is None:
            raise RuntimeError(f"Use SRU profile {self.profile.name!r} inside 'async with'")
        for attempt in range(self.max_attempts):
            try:
                async with self._semaphore:
                    await self._pace()
                    request_timeout = self.timeout if timeout is None else timeout
                    if self.target.method == "POST":
                        response = await self._client.post(
                            self.target.endpoint, data=params, timeout=request_timeout
                        )
                    else:
                        response = await self._client.get(
                            self.target.endpoint, params=params, timeout=request_timeout
                        )
                    response.raise_for_status()
                # Release the network slot before doing CPU-bound parsing.
                return await self._run_parser(response_parser, response.content)
            except SRUTransientError:
                if attempt + 1 >= self.max_attempts:
                    raise
                delay = self._retry_delay(attempt)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in _RETRYABLE_STATUS_CODES or attempt + 1 >= self.max_attempts:
                    raise SRUResponseError(
                        f"SRU server returned HTTP {exc.response.status_code}"
                    ) from exc
                delay = self._retry_after(exc.response.headers.get("Retry-After"))
                if delay is None:
                    delay = self._retry_delay(attempt)
            except httpx.TransportError as exc:
                if attempt + 1 >= self.max_attempts:
                    raise SRUResponseError(f"SRU transport failed: {exc}") from exc
                delay = self._retry_delay(attempt)
            await self._sleep(delay)
        raise AssertionError("retry loop exited unexpectedly")

    def _retry_delay(self, attempt: int) -> float:
        return min(self.retry_max_delay, self.retry_base_delay * 2**attempt) * random.uniform(0.8, 1.2)

    def _retry_after(self, value: Optional[str]) -> Optional[float]:
        if not value:
            return None
        try:
            return min(self.retry_max_delay, max(0.0, float(value)))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return min(
                    self.retry_max_delay,
                    max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds()),
                )
            except (TypeError, ValueError, OverflowError):
                return None

    async def search_retrieve(
        self,
        query: str,
        *,
        start_record: int = 1,
        maximum_records: Optional[int] = None,
        record_schema: Optional[str] = None,
        record_parser: Optional[SRURecordParser] = None,
        parser_options: Optional[Mapping[str, object]] = None,
        sort_keys: Optional[str] = None,
        record_packing: str = "xml",
        extra_request_data: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> SRUResponse:
        """Request one SRU searchRetrieve page and return raw parsed records."""
        return await self._search_retrieve(
            query,
            response_parser=partial(
                _parse_search_response,
                record_parser=record_parser,
                parser_options=parser_options,
                record_packing=record_packing,
            ),
            start_record=start_record,
            maximum_records=maximum_records,
            record_schema=record_schema,
            sort_keys=sort_keys,
            record_packing=record_packing,
            extra_request_data=extra_request_data,
            timeout=timeout,
        )

    async def search_retrieve_parsed(
        self,
        query: str,
        *,
        response_parser: Callable[[bytes], _ResponseT],
        start_record: int = 1,
        maximum_records: Optional[int] = None,
        record_schema: Optional[str] = None,
        sort_keys: Optional[str] = None,
        record_packing: str = "xml",
        extra_request_data: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> _ResponseT:
        """Request one page and decode its complete SRU response with a callback."""
        return await self._search_retrieve(
            query,
            response_parser=response_parser,
            start_record=start_record,
            maximum_records=maximum_records,
            record_schema=record_schema,
            sort_keys=sort_keys,
            record_packing=record_packing,
            extra_request_data=extra_request_data,
            timeout=timeout,
        )

    async def _search_retrieve(
        self,
        query: str,
        *,
        response_parser: Callable[[bytes], _ResponseT],
        start_record: int,
        maximum_records: Optional[int],
        record_schema: Optional[str],
        sort_keys: Optional[str],
        record_packing: str,
        extra_request_data: Optional[Mapping[str, str]],
        timeout: Optional[float],
    ) -> _ResponseT:
        """Shared validated searchRetrieve request path."""
        if not query or not query.strip():
            raise ValueError("SRU query must not be empty")
        if isinstance(start_record, bool) or not isinstance(start_record, int) or start_record < 1:
            raise ValueError("start_record must be positive")
        count = self.page_size if maximum_records is None else maximum_records
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 1 <= count <= self.max_page_size
        ):
            raise ValueError(f"maximum_records must be between 1 and {self.max_page_size}")
        if record_packing not in {"xml", "string"}:
            raise ValueError("record_packing must be 'xml' or 'string'")
        params = {
            "version": self.target.version,
            "operation": "searchRetrieve",
            "query": query,
            "recordSchema": record_schema or self.profile.record.record_schema,
            "maximumRecords": str(count),
            "startRecord": str(start_record),
            "recordPacking": record_packing,
        }
        if sort_keys:
            params["sortKeys"] = sort_keys
        for name, value in (extra_request_data or {}).items():
            if not isinstance(name, str) or not name.lower().startswith("x-"):
                raise ValueError("SRU extension request parameters must use the x-* prefix")
            if name in params or not isinstance(value, str):
                raise ValueError(f"Invalid SRU extension request parameter {name!r}")
            params[name] = value
        return await self._request(
            params,
            response_parser=response_parser,
            timeout=timeout,
        )

    async def search_raw_by_query(
        self,
        query: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
        max_pages: Optional[int] = None,
        sort_keys: Optional[str] = None,
        record_packing: str = "xml",
        extra_request_data: Optional[Mapping[str, str]] = None,
    ) -> list[SRURecord]:
        """Return matching SRU XML records without applying a MARC mapper."""
        return await self._search_pages(
            query,
            limit=limit,
            timeout=timeout,
            max_pages=max_pages,
            sort_keys=sort_keys,
            record_packing=record_packing,
            extra_request_data=extra_request_data,
        )

    async def search_by_query(
        self,
        query: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
        max_pages: Optional[int] = None,
        sort_keys: Optional[str] = None,
        record_packing: str = "xml",
        extra_request_data: Optional[Mapping[str, str]] = None,
    ) -> list[Any]:
        """Search with the configured parser, returning mapped records."""
        parser = self.profile.record.parser
        if parser is None:
            raise ValueError("Mapped searches require a parser in the SRU record profile")
        raw_records = await self._search_pages(
            query,
            limit=limit,
            timeout=timeout,
            max_pages=max_pages,
            record_parser=parser,
            parser_options=self.profile.record.parser_options,
            sort_keys=sort_keys,
            record_packing=record_packing,
            extra_request_data=extra_request_data,
        )
        results = []
        for record in raw_records:
            parsed = record.parsed_data
            if parsed is not None and record.diagnostic is None:
                results.append(parsed)
                if len(results) >= limit:
                    break
        return results

    async def _search_pages(
        self,
        query: str,
        *,
        limit: int,
        timeout: Optional[float],
        max_pages: Optional[int],
        record_parser: Optional[SRURecordParser] = None,
        parser_options: Optional[Mapping[str, object]] = None,
        sort_keys: Optional[str] = None,
        record_packing: str = "xml",
        extra_request_data: Optional[Mapping[str, str]] = None,
    ) -> list[SRURecord]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        explicit_limit = max_pages is not None
        page_limit = self.max_pages if max_pages is None else min(max_pages, self.max_pages)
        if page_limit < 1:
            raise ValueError("max_pages must be positive")
        records: list[SRURecord] = []
        start = 1
        total: Optional[int] = None
        for _ in range(page_limit):
            valid_count = (
                sum(record.parsed_data is not None and record.diagnostic is None for record in records)
                if record_parser is not None
                else len(records)
            )
            if total is not None and (start > total or valid_count >= limit):
                break
            response = await self.search_retrieve(
                query,
                start_record=start,
                maximum_records=min(self.page_size, max(1, limit - valid_count)),
                record_parser=record_parser,
                parser_options=parser_options,
                sort_keys=sort_keys,
                record_packing=record_packing,
                extra_request_data=extra_request_data,
                timeout=timeout,
            )
            total = response.number_of_records
            if not response.records:
                if start <= total:
                    raise SRUResponseError(
                        f"SRU pagination stalled at startRecord={start} of {total}"
                    )
                break
            records.extend(response.records)
            valid_count = (
                sum(record.parsed_data is not None and record.diagnostic is None for record in records)
                if record_parser is not None
                else len(records)
            )
            if valid_count >= limit:
                break
            next_start = response.next_record_position or (start + len(response.records))
            if next_start <= start:
                raise SRUResponseError(
                    f"SRU pagination did not advance beyond startRecord={start}"
                )
            start = next_start
        valid_count = (
            sum(record.parsed_data is not None and record.diagnostic is None for record in records)
            if record_parser is not None
            else len(records)
        )
        if total is not None and start <= total and valid_count < limit and not explicit_limit:
            raise SRUResponseError(
                f"SRU pagination exceeded the safety limit of {page_limit} pages"
            )
        return records if record_parser is not None else records[:limit]

    async def search_by_index(
        self,
        semantic_index: str,
        value: str,
        *,
        relation: Optional[str] = None,
        limit: int = 10,
        timeout: Optional[float] = None,
        max_pages: Optional[int] = None,
    ) -> list[Any]:
        """Build a CQL query from a named profile index and search it."""
        query = self.build_cql_query(semantic_index, value, relation=relation)
        return await self.search_by_query(
            query,
            limit=limit,
            timeout=timeout,
            max_pages=max_pages,
        )

    def build_cql_query(
        self, semantic_index: str, value: str, *, relation: Optional[str] = None
    ) -> str:
        """Build one escaped CQL term using the named profile index."""
        if self.profile.query is None or semantic_index not in self.profile.query.indexes:
            raise ValueError(
                f"SRU profile {self.profile.name!r} does not define index {semantic_index!r}"
            )
        index = self.profile.query.indexes[semantic_index]
        selected_relation = relation or self.profile.query.relations.get(semantic_index, "=")
        if not is_cql_relation(selected_relation):
            raise ValueError(f"Unsupported CQL relation: {selected_relation!r}")
        return f"{index} {selected_relation} {quote_cql_term(value)}"

    def build_cql_or_query(
        self,
        semantic_index: str,
        values: Iterable[str],
        *,
        relation: Optional[str] = None,
    ) -> str:
        """Build one CQL query matching any of the supplied values at an index."""
        if isinstance(values, str):
            raise ValueError("Pass an iterable of CQL values, not a single string")
        clauses = list(
            dict.fromkeys(
                self.build_cql_query(semantic_index, value, relation=relation) for value in values
            )
        )
        if not clauses:
            raise ValueError("At least one CQL value is required")
        if len(clauses) == 1:
            return clauses[0]
        return "(" + " or ".join(clauses) + ")"

    async def explain(
        self,
        *,
        timeout: Optional[float] = None,
        refresh: bool = False,
    ) -> Optional[SRUExplainRecord]:
        """Fetch and cache the target's Explain record and advertised capabilities."""
        if self._client is None:
            raise RuntimeError(f"Use SRU profile {self.profile.name!r} inside 'async with'")
        if self._explain_cache is not None and not refresh:
            return self._explain_cache
        version, element = await self._request(
            {"version": self.target.version, "operation": "explain"},
            response_parser=_parse_explain_response,
            timeout=timeout,
        )
        self._explain_cache = _explain_record(version, element) if element is not None else None
        return self._explain_cache
