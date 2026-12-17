"""Generic asynchronous SPARQL 1.1 query client."""

import asyncio
import json
import random
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Optional

import httpx

from .errors import SparqlResponseError, SparqlTransportError
from .profile import SparqlLabelResolver, SparqlProfile, SparqlTargetConfig

_RETRYABLE_STATUS_CODES = {408, 429}


def _is_retryable_status(status_code: int) -> bool:
    return status_code in _RETRYABLE_STATUS_CODES or 500 <= status_code <= 599


@dataclass(frozen=True)
class SparqlTerm:
    """One RDF term from a SPARQL JSON result binding."""

    value: str
    type: str
    datatype: str = ""
    language: str = ""


@dataclass(frozen=True)
class SparqlResult:
    """Decoded SPARQL SELECT or ASK response."""

    variables: tuple[str, ...] = ()
    bindings: tuple[Mapping[str, SparqlTerm], ...] = ()
    boolean: Optional[bool] = None
    raw_json: bytes = b""

    @property
    def is_ask(self) -> bool:
        return self.boolean is not None


def _parse_result(content: bytes) -> SparqlResult:
    try:
        payload = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SparqlResponseError("SPARQL endpoint returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise SparqlResponseError("SPARQL JSON result must be an object")

    if isinstance(payload.get("boolean"), bool):
        return SparqlResult(boolean=payload["boolean"], raw_json=content)

    head = payload.get("head")
    results = payload.get("results")
    if not isinstance(head, dict) or not isinstance(results, dict):
        raise SparqlResponseError("SPARQL JSON result has no SELECT head/results")
    variables = head.get("vars", [])
    raw_bindings = results.get("bindings")
    if not isinstance(variables, list) or not all(isinstance(name, str) for name in variables):
        raise SparqlResponseError("SPARQL JSON result has invalid variable names")
    if not isinstance(raw_bindings, list):
        raise SparqlResponseError("SPARQL JSON result has invalid bindings")

    bindings: list[Mapping[str, SparqlTerm]] = []
    for row in raw_bindings:
        if not isinstance(row, dict):
            raise SparqlResponseError("SPARQL JSON result contains an invalid binding row")
        terms: dict[str, SparqlTerm] = {}
        for name, raw_term in row.items():
            if (
                not isinstance(name, str)
                or not isinstance(raw_term, dict)
                or not isinstance(raw_term.get("type"), str)
                or not isinstance(raw_term.get("value"), str)
            ):
                raise SparqlResponseError("SPARQL JSON result contains an invalid RDF term")
            terms[name] = SparqlTerm(
                value=raw_term["value"],
                type=raw_term["type"],
                datatype=(
                    raw_term.get("datatype", "")
                    if isinstance(raw_term.get("datatype", ""), str)
                    else ""
                ),
                language=(
                    raw_term.get("xml:lang", "")
                    if isinstance(raw_term.get("xml:lang", ""), str)
                    else ""
                ),
            )
        bindings.append(terms)
    return SparqlResult(tuple(variables), tuple(bindings), raw_json=content)


class AsyncSparqlClient:
    """Async SPARQL client with bounded concurrency and retry pacing.

    ``query`` returns decoded RDF terms for SELECT queries and a boolean for
    ASK queries. ``search`` uses the WHERE patterns declared by the profile.
    """

    def __init__(
        self,
        *,
        target: SparqlTargetConfig,
        profile: SparqlProfile,
        timeout: Optional[float] = None,
        rate_limit: Optional[float] = None,
        max_concurrency: int = 2,
        max_attempts: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        if max_concurrency < 1 or max_attempts < 1:
            raise ValueError("max_concurrency and max_attempts must be positive")
        if retry_base_delay < 0 or retry_max_delay < retry_base_delay:
            raise ValueError("Retry delays must be non-negative and max >= base")
        self.target = target
        self.profile = profile
        self.timeout = target.timeout if timeout is None else timeout
        self.rate_limit = target.rate_limit if rate_limit is None else rate_limit
        if self.timeout <= 0 or self.rate_limit < 0:
            raise ValueError("Invalid SPARQL timeout or rate limit")
        self.request_interval = 1.0 / self.rate_limit if self.rate_limit else 0.0
        self.max_concurrency = max_concurrency
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.transport = transport
        self._sleep = sleep or asyncio.sleep
        self._client: Optional[httpx.AsyncClient] = None
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._rate_lock: Optional[asyncio.Lock] = None
        self._next_request_at = 0.0

    async def __aenter__(self) -> "AsyncSparqlClient":
        if self._client is not None:
            raise RuntimeError(f"SPARQL profile {self.profile.name!r} is already open")
        headers = {"Accept": "application/sparql-results+json, application/json;q=0.9"}
        headers.update(self.target.headers)
        self._client = httpx.AsyncClient(
            transport=self.transport,
            timeout=self.timeout,
            headers=headers,
            auth=self.target.auth,
        )
        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._rate_lock = asyncio.Lock()
        self._next_request_at = 0.0
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        try:
            if self._client is not None:
                await self._client.aclose()
        finally:
            self._client = None
            self._semaphore = None
            self._rate_lock = None

    async def _pace(self) -> None:
        if self._rate_lock is None:
            raise RuntimeError("SPARQL client must be opened with 'async with'")
        if not self.request_interval:
            return
        async with self._rate_lock:
            now = time.monotonic()
            delay = max(0.0, self._next_request_at - now)
            self._next_request_at = max(now, self._next_request_at) + self.request_interval
            if delay:
                await self._sleep(delay)

    @staticmethod
    def _retry_after(value: Optional[str], maximum: float) -> Optional[float]:
        if not value:
            return None
        try:
            return min(maximum, max(0.0, float(value)))
        except ValueError:
            try:
                parsed = parsedate_to_datetime(value)
            except (TypeError, ValueError, OverflowError):
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return min(maximum, max(0.0, (parsed - datetime.now(timezone.utc)).total_seconds()))

    async def query(self, query: str, *, timeout: Optional[float] = None) -> SparqlResult:
        """Execute a SPARQL query and decode its JSON result set."""
        if self._client is None or self._semaphore is None:
            raise RuntimeError("SPARQL client must be opened with 'async with'")
        if not query or not query.strip():
            raise ValueError("SPARQL query must not be empty")
        request_timeout = self.timeout if timeout is None else timeout
        if request_timeout <= 0:
            raise ValueError("SPARQL timeout must be positive")
        data: dict[str, Any] = {"query": query}
        if self.target.default_graph_uris:
            data["default-graph-uri"] = list(self.target.default_graph_uris)

        async with self._semaphore:
            for attempt in range(self.max_attempts):
                await self._pace()
                try:
                    if self.target.method == "GET":
                        response = await self._client.get(
                            self.target.endpoint,
                            params=data,
                            timeout=request_timeout,
                        )
                    else:
                        response = await self._client.post(
                            self.target.endpoint,
                            data=data,
                            timeout=request_timeout,
                        )
                except httpx.TransportError as exc:
                    if attempt + 1 == self.max_attempts:
                        raise SparqlTransportError(
                            "SPARQL endpoint transport failed after retries"
                        ) from exc
                    delay = min(self.retry_max_delay, self.retry_base_delay * (2**attempt))
                    if delay:
                        await self._sleep(delay * random.uniform(0.8, 1.2))
                    continue

                if _is_retryable_status(response.status_code) and attempt + 1 < self.max_attempts:
                    delay = self._retry_after(
                        response.headers.get("Retry-After"), self.retry_max_delay
                    )
                    if delay is None:
                        delay = min(self.retry_max_delay, self.retry_base_delay * (2**attempt))
                        delay *= random.uniform(0.8, 1.2)
                    if delay:
                        await self._sleep(delay)
                    continue
                if response.is_error:
                    detail = response.text.strip().replace("\n", " ")[:300]
                    raise SparqlResponseError(
                        f"SPARQL endpoint returned HTTP {response.status_code}"
                        + (f": {detail}" if detail else ""),
                        status_code=response.status_code,
                    )
                return _parse_result(response.content)
        raise AssertionError("Unreachable retry state")

    async def select(self, query: str, *, timeout: Optional[float] = None) -> SparqlResult:
        """Execute a SELECT query and reject an ASK response."""
        result = await self.query(query, timeout=timeout)
        if result.is_ask:
            raise SparqlResponseError("Expected SPARQL SELECT results but received ASK boolean")
        return result

    async def ask(self, query: str, *, timeout: Optional[float] = None) -> bool:
        """Execute an ASK query and return its boolean value."""
        result = await self.query(query, timeout=timeout)
        if not result.is_ask:
            raise SparqlResponseError("Expected SPARQL ASK boolean but received SELECT results")
        return bool(result.boolean)

    async def search(
        self,
        field: str,
        value: str | tuple[str, ...] | list[str],
        *,
        limit: int = 20,
        offset: int = 0,
        timeout: Optional[float] = None,
        language: str | None = None,
    ) -> SparqlResult:
        """Search a named field supplied by the active provider profile."""
        query = self.profile.build_search_query(
            field, value, limit=limit, offset=offset, language=language
        )
        return await self._select_with_enrichment(query, timeout=timeout, language=language)

    async def search_by_fields(
        self,
        terms: Mapping[str, str],
        *,
        limit: int = 20,
        offset: int = 0,
        timeout: Optional[float] = None,
        language: str | None = None,
    ) -> SparqlResult:
        """Search multiple profile fields together with AND semantics."""
        query = self.profile.build_search_query(
            terms, limit=limit, offset=offset, language=language
        )
        return await self._select_with_enrichment(query, timeout=timeout, language=language)

    async def _select_with_enrichment(
        self, query: str, *, timeout: Optional[float], language: str | None
    ) -> SparqlResult:
        """Run a candidate query and then enrich only the returned entities."""
        if not self.profile.query.enrichment_pattern:
            return await self.select(query, timeout=timeout)
        candidates = await self.select(query, timeout=timeout)
        entity_uris = tuple(
            dict.fromkeys(
                item.value
                for row in candidates.bindings
                if (item := row.get("item")) is not None and item.type == "uri"
            )
        )
        if not entity_uris:
            return SparqlResult(variables=tuple(self.profile.query.enrichment_select_clause.split()))
        enrichment_query = self.profile.build_enrichment_query(entity_uris, language=language)
        return await self.select(enrichment_query, timeout=timeout)

    async def resolve_labels(
        self,
        resolver: SparqlLabelResolver,
        entity_uris: tuple[str, ...] | list[str],
        *,
        language: str,
        timeout: Optional[float] = None,
    ) -> dict[str, str]:
        """Resolve labels for a bounded set of entities using the profile's rules."""
        if not entity_uris:
            return {}
        query = self.profile.build_label_resolution_query(resolver, entity_uris, language=language)
        result = await self.select(query, timeout=timeout)
        labels = {}
        for row in result.bindings:
            entity = row.get("entity")
            if not entity:
                continue
            preferred = row.get("preferred")
            fallback = row.get("fallback")
            label = preferred.value.strip() if preferred and preferred.value.strip() else ""
            if not label and fallback:
                label = fallback.value.strip()
            if label:
                labels[entity.value] = label
        return labels
