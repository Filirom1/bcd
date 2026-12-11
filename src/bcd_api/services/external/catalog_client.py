"""Shared async contract and HTTP primitives for external catalog providers.

Provider clients remain distinct because their APIs, query languages, and
record formats differ. This module standardizes ISBN/text single searches,
ISBN bulk retrieval, client lifecycle, bounded concurrency and HTTP retries.
"""

import asyncio
import inspect
import logging
import random
import re
from collections.abc import AsyncIterator, Awaitable, Iterable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Optional, Protocol, TypeVar, runtime_checkable

import httpx

logger = logging.getLogger(__name__)
_RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}
_ResponseT = TypeVar("_ResponseT")


@runtime_checkable
class AsyncCatalogClient(Protocol):
    """Async ISBN/text search contract implemented by catalog providers."""

    max_concurrency: int

    async def __aenter__(self) -> "AsyncCatalogClient": ...

    async def __aexit__(self, exc_type, exc, traceback) -> None: ...

    async def search_by_isbn(
        self, isbn: str, *, timeout: Optional[float] = None
    ) -> Optional[dict]: ...

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]: ...

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        timeout: Optional[float] = None,
    ) -> list[dict]: ...

    async def search_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> list[dict]: ...

    def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[dict]: ...


def normalize_isbns(isbns: Iterable[str], *, strict: bool = True) -> list[str]:
    """Normalize and deduplicate ISBNs, optionally rejecting malformed values.

    Storage uses the historic ``isbn:`` prefix. Bulk callers are tolerant by
    default at their API boundary and skip invalid values with one aggregate
    warning; single-ISBN calls use strict validation.
    """
    if isinstance(isbns, str):
        raise ValueError("Pass an iterable of ISBNs, not a single string")

    normalized = []
    seen = set()
    invalid_count = 0
    for isbn in isbns:
        raw = str(isbn or "").strip()
        if not raw:
            continue
        if raw.lower().startswith("isbn:"):
            raw = raw[5:]
        value = re.sub(r"[-\s]", "", raw).upper()
        if not re.fullmatch(r"(?:[0-9]{9}[0-9X]|[0-9]{13})", value):
            invalid_count += 1
            if strict:
                raise ValueError(f"Invalid ISBN: {isbn!r}")
            continue
        if value not in seen:
            seen.add(value)
            normalized.append(value)

    if invalid_count:
        logger.warning("Skipped %d invalid ISBN value(s) in bulk catalog lookup", invalid_count)
    return normalized


def _isbn10_to_isbn13(isbn10: str) -> str:
    if len(isbn10) != 10:
        return isbn10
    base = "978" + isbn10[:9]
    total = sum((3 if index % 2 else 1) * int(digit) for index, digit in enumerate(base))
    return base + str((10 - total % 10) % 10)


def _isbn13_to_isbn10(isbn13: str) -> Optional[str]:
    if len(isbn13) != 13 or not isbn13.startswith("978"):
        return None
    base = isbn13[3:12]
    total = sum((10 - index) * int(digit) for index, digit in enumerate(base))
    check = (11 - total % 11) % 11
    return base + ("X" if check == 10 else str(check))


def _isbn_forms(isbn: str) -> tuple[Optional[str], Optional[str]]:
    """Return equivalent ISBN-10 and ISBN-13 forms when both exist."""
    try:
        normalized_values = normalize_isbns([isbn])
    except ValueError:
        return None, None
    if not normalized_values:
        return None, None
    normalized = normalized_values[0]
    if len(normalized) == 10:
        return normalized, _isbn10_to_isbn13(normalized)
    if normalized.startswith("978"):
        return _isbn13_to_isbn10(normalized), normalized
    return None, normalized


def _isbn_search_forms(isbn: str) -> list[str]:
    isbn10, isbn13 = _isbn_forms(isbn)
    return list(dict.fromkeys(form for form in (isbn, isbn10, isbn13) if form))


def _canonical_isbn(isbn: str) -> Optional[str]:
    isbn10, isbn13 = _isbn_forms(isbn)
    return isbn13 or isbn10


def retry_after_seconds(value: Optional[str]) -> Optional[float]:
    """Parse Retry-After seconds or an HTTP date."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


class AsyncISBNBulkMixin:
    """Common bounded bulk behavior for APIs without a native ISBN batch query.

    Subclasses provide ``search_by_isbn`` and ``max_concurrency``. Inputs are
    deduplicated and records are yielded in input-window order. The window size
    bounds queued work; the provider's request semaphore bounds active I/O.
    Provider-native bulk APIs may override these methods.
    """

    max_concurrency = 2

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[dict]:
        normalized = normalize_isbns(isbns, strict=False)
        window_size = max(1, self.max_concurrency * 4) if batch_size is None else batch_size
        if window_size < 1:
            raise ValueError("batch_size must be positive")
        concurrency = max(1, self.max_concurrency)
        semaphore = asyncio.Semaphore(concurrency)

        async def lookup(isbn: str) -> Optional[dict]:
            async with semaphore:
                return await self.search_by_isbn(isbn, timeout=timeout)

        for offset in range(0, len(normalized), window_size):
            window = normalized[offset : offset + window_size]
            tasks = [asyncio.create_task(lookup(isbn)) for isbn in window]
            try:
                records = await asyncio.gather(*tasks)
            except BaseException:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            for record in records:
                if record:
                    yield record

    async def search_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        """Collect matching notices for many ISBNs using bounded windows."""
        return [
            record async for record in self.iter_many(isbns, batch_size=batch_size, timeout=timeout)
        ]


class AsyncHTTPProviderClient(AsyncISBNBulkMixin):
    """Reusable async HTTP client with pacing, bounded retries, and bulk ISBNs."""

    def __init__(
        self,
        *,
        rate_limit: float = 1,
        max_concurrency: int = 2,
        timeout: float = 10,
        max_attempts: int = 1,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        sleep=None,
    ) -> None:
        if rate_limit < 0 or max_concurrency < 1 or timeout <= 0 or max_attempts < 1:
            raise ValueError("Invalid HTTP client limits")
        if retry_base_delay < 0 or retry_max_delay < retry_base_delay:
            raise ValueError("Retry delays must be non-negative and max >= base")
        self.rate_limit = float(rate_limit)
        self.request_interval = 1 / self.rate_limit if self.rate_limit else 0
        self.max_concurrency = max_concurrency
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.transport = transport
        self._sleep = sleep or asyncio.sleep
        self._client: Optional[httpx.AsyncClient] = None
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._rate_lock: Optional[asyncio.Lock] = None
        self._next_request_at = 0.0

    async def __aenter__(self):
        if self._client is not None:
            raise RuntimeError("HTTP provider client is already open")
        self._client = httpx.AsyncClient(
            transport=self.transport,
            timeout=self.timeout,
            limits=httpx.Limits(
                max_connections=self.max_concurrency,
                max_keepalive_connections=self.max_concurrency,
            ),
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

    async def _wait_for_rate_slot(self) -> None:
        if not self.request_interval:
            return
        if self._rate_lock is None:
            raise RuntimeError("Use the provider client inside 'async with'")
        loop = asyncio.get_running_loop()
        async with self._rate_lock:
            now = loop.time()
            delay = max(0.0, self._next_request_at - now)
            self._next_request_at = max(now, self._next_request_at) + self.request_interval
        if delay:
            await self._sleep(delay)

    def _is_retryable_error(self, error: Exception) -> bool:
        if isinstance(error, httpx.HTTPStatusError):
            return error.response.status_code in _RETRYABLE_STATUS_CODES
        return isinstance(error, httpx.TransportError)

    @staticmethod
    def _retry_after_header(error: Exception) -> Optional[str]:
        if isinstance(error, httpx.HTTPStatusError):
            return error.response.headers.get("Retry-After")
        return None

    def _retry_delay(self, attempt: int, retry_after: Optional[str]) -> float:
        requested = retry_after_seconds(retry_after)
        if requested is not None:
            return min(requested, self.retry_max_delay)
        backoff = min(self.retry_base_delay * (2 ** (attempt - 1)), self.retry_max_delay)
        jitter = random.uniform(0, min(backoff * 0.1, 1))
        return min(backoff + jitter, self.retry_max_delay)

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict] = None,
        data: Optional[dict] = None,
        timeout: Optional[float] = None,
        response_parser: Optional[
            Callable[[httpx.Response], _ResponseT | Awaitable[_ResponseT]]
        ] = None,
    ) -> httpx.Response | _ResponseT:
        if self._client is None or self._semaphore is None:
            raise RuntimeError("Use the provider client inside 'async with'")

        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                async with self._semaphore:
                    await self._wait_for_rate_slot()
                    response = await self._client.request(
                        method,
                        url,
                        params=params,
                        data=data,
                        timeout=self.timeout if timeout is None else timeout,
                    )
                response.raise_for_status()
                if response_parser is None:
                    return response
                parsed = response_parser(response)
                if inspect.isawaitable(parsed):
                    return await parsed
                return parsed
            except Exception as exc:
                if not self._is_retryable_error(exc):
                    raise
                last_error = exc
                retry_after = self._retry_after_header(exc)

            if attempt == self.max_attempts:
                logger.error(
                    "%s request failed after %s attempts: %s",
                    type(self).__name__,
                    attempt,
                    last_error,
                )
                raise last_error

            delay = self._retry_delay(attempt, retry_after)
            logger.warning(
                "Transient %s request failure (attempt %s/%s); retrying in %.2fs: %s",
                type(self).__name__,
                attempt,
                self.max_attempts,
                delay,
                last_error,
            )
            await self._sleep(delay)

        raise RuntimeError("HTTP request failed without a response")

    async def _get(
        self,
        url: str,
        *,
        params: dict,
        timeout: Optional[float] = None,
    ) -> httpx.Response:
        response = await self._request("GET", url, params=params, timeout=timeout)
        assert isinstance(response, httpx.Response)
        return response
