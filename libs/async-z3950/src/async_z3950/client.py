"""Thin async Z39.50 Type-1 client returning complete record bytes."""

import asyncio
import logging
import random
from collections.abc import Callable
from typing import Optional

from .connection import AsyncZ3950Connection
from .errors import Z3950Error
from .profile import Z3950Profile, Z3950TargetConfig
from .query import Query

logger = logging.getLogger(__name__)
ConnectionFactory = Callable[..., AsyncZ3950Connection]


class AsyncZ3950Client:
    """Transport/query client with no MARC mapping or catalogue policy.

    Each association handles one request at a time. ``max_concurrency`` creates
    a pool of independent associations for callers that need parallel requests.
    """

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
        max_attempts: int = 2,
        retry_base_delay: float = 0.5,
        retry_max_delay: float = 30.0,
        error_type: type[Z3950Error] = Z3950Error,
        connection_factory: ConnectionFactory = AsyncZ3950Connection,
    ) -> None:
        effective_timeout = target.timeout if timeout is None else timeout
        effective_rate_limit = target.rate_limit if rate_limit is None else rate_limit
        if effective_timeout <= 0 or effective_rate_limit < 0:
            raise ValueError("Invalid Z39.50 client timeout or rate limit")
        if max_concurrency < 1 or max_attempts < 1:
            raise ValueError("Concurrency and attempts must be positive")
        if page_size < 1 or max_pages < 1:
            raise ValueError("Invalid Z39.50 pagination limits")
        if retry_base_delay < 0 or retry_max_delay < retry_base_delay:
            raise ValueError("Retry delays must be non-negative and max >= base")
        if not isinstance(error_type, type) or not issubclass(error_type, Z3950Error):
            raise ValueError("error_type must be a Z3950Error subclass")

        self.target = target
        self.profile = profile
        self.timeout = effective_timeout
        self.max_concurrency = max_concurrency
        self.page_size = page_size
        self.max_pages = max_pages
        self.max_attempts = max_attempts
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.error_type = error_type
        self.request_interval = 1.0 / effective_rate_limit if effective_rate_limit else 0.0
        self._connection_factory = connection_factory
        self._connections: list[AsyncZ3950Connection] = []
        self._available_connections: asyncio.Queue[AsyncZ3950Connection] | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._rate_lock: asyncio.Lock | None = None
        self._next_request_at = 0.0
        self._opened = False

    async def __aenter__(self) -> "AsyncZ3950Client":
        if self._opened:
            raise RuntimeError("Z39.50 client is already open")
        options = {
            "host": self.target.host,
            "port": self.target.port,
            "database": self.target.database,
            "authentication": self.target.authentication,
            "timeout": self.timeout,
            "record_syntax_oid": self.profile.record.syntax_oid,
            "attribute_set_oid": self.profile.attribute_set_oid,
            "query_encoding": self.profile.query_encoding,
            "element_set": self.profile.record.element_set,
        }
        self._connections = [
            self._connection_factory(**options) for _ in range(self.max_concurrency)
        ]
        pool: asyncio.Queue[AsyncZ3950Connection] = asyncio.Queue()
        for connection in self._connections:
            pool.put_nowait(connection)
        self._available_connections = pool
        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._rate_lock = asyncio.Lock()
        self._next_request_at = 0.0
        self._opened = True
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        self._opened = False
        connections, self._connections = self._connections, []
        self._available_connections = None
        self._semaphore = None
        self._rate_lock = None
        if connections:
            await asyncio.gather(*(connection.close() for connection in connections))

    async def search(
        self,
        query: Query,
        *,
        limit: Optional[int] = 10,
        timeout: Optional[float] = None,
        max_pages: Optional[int] = None,
    ) -> list[bytes]:
        """Search and return raw records without applying a MARC parser."""
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")
        if max_pages is not None and max_pages < 1:
            raise ValueError("max_pages must be positive")
        if not self._opened or self._semaphore is None or self._available_connections is None:
            raise RuntimeError("Use AsyncZ3950Client inside 'async with'")
        effective_timeout = self.timeout if timeout is None else timeout
        if effective_timeout <= 0:
            raise ValueError("timeout must be positive")
        effective_pages = self.max_pages if max_pages is None else min(max_pages, self.max_pages)

        async with self._semaphore:
            last_error: Optional[Z3950Error] = None
            for attempt in range(1, self.max_attempts + 1):
                try:
                    return await self._execute_query(
                        query,
                        limit=limit,
                        timeout=effective_timeout,
                        max_pages=effective_pages,
                    )
                except Z3950Error as exc:
                    if not exc.retryable:
                        raise self.error_type(str(exc), retryable=False) from exc
                    last_error = exc
                    if attempt == self.max_attempts:
                        logger.error(
                            "%s raw search failed after %s attempts: %s",
                            self.profile.catalog.log_label or self.profile.name,
                            attempt,
                            exc,
                        )
                        raise self.error_type(str(exc), retryable=True) from exc
                    backoff = min(
                        self.retry_base_delay * (2 ** (attempt - 1)), self.retry_max_delay
                    )
                    delay = min(
                        backoff + random.uniform(0, min(backoff * 0.1, 1)),
                        self.retry_max_delay,
                    )
                    logger.warning(
                        "Transient %s failure (attempt %s/%s); retrying in %.2fs: %s",
                        self.profile.catalog.log_label or self.profile.name,
                        attempt,
                        self.max_attempts,
                        delay,
                        exc,
                    )
                    await asyncio.sleep(delay)
            if last_error is not None:
                raise self.error_type(
                    str(last_error), retryable=last_error.retryable
                ) from last_error
            raise RuntimeError("Z39.50 search completed without a result or error")

    async def _execute_query(
        self,
        query: Query,
        *,
        limit: Optional[int],
        timeout: float,
        max_pages: int,
    ) -> list[bytes]:
        if self._rate_lock is None or self._available_connections is None:
            raise RuntimeError("Use AsyncZ3950Client inside 'async with'")
        loop = asyncio.get_running_loop()
        async with self._rate_lock:
            now = loop.time()
            delay = max(0.0, self._next_request_at - now)
            self._next_request_at = max(now, self._next_request_at) + self.request_interval
        if delay:
            await asyncio.sleep(delay)
        logger.info("%s search started", self.profile.log_label)
        connection = await self._available_connections.get()
        try:
            return await connection.search(
                query,
                limit=limit,
                page_size=self.page_size,
                max_pages=max_pages,
                timeout=timeout,
            )
        finally:
            self._available_connections.put_nowait(connection)
