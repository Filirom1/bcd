"""Lifecycle and selection for the three distinct external catalog clients."""

import asyncio
import logging
from collections.abc import Iterable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, AsyncIterator, Optional

from .catalog_client import AsyncCatalogClient, normalize_isbns

_shared_clients: dict[str, AsyncCatalogClient] = {}
_shared_bulk_clients: dict[str, AsyncCatalogClient] = {}
_shared_stack: AsyncExitStack | None = None
_active_bnf_protocol: str | None = None
logger = logging.getLogger(__name__)

_BNF_Z3950_MIN_PRIMARY_TIMEOUT = 5.0
_BNF_Z3950_FAILURE_COOLDOWN = 30.0


class _InteractiveClientView:
    """Expose single-lookups while preventing bulk work on interactive clients."""

    def __init__(self, client: AsyncCatalogClient) -> None:
        self._client = client

    def __getattr__(self, name: str):
        if name in {"iter_many", "search_many"}:
            raise RuntimeError("Bulk catalog work requires use_bulk_catalog_client()")
        return getattr(self._client, name)


class _FailoverCatalogClient:
    """Retryable BnF Z39.50 failures fall back lazily to BnF SRU."""

    def __init__(self, primary: AsyncCatalogClient) -> None:
        self._primary = primary
        self._fallback_context = None
        self._fallback_client = None
        self._fallback_lock = asyncio.Lock()
        self._primary_lock = asyncio.Lock()
        self._primary_unavailable_until = 0.0
        self._primary_failure: Optional[Exception] = None
        self.max_concurrency = getattr(primary, "max_concurrency", 2)

    async def __aenter__(self) -> "_FailoverCatalogClient":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        await self.aclose()

    async def _get_fallback(self) -> AsyncCatalogClient:
        async with self._fallback_lock:
            if self._fallback_client is None:
                context = _create_sru_bnf_client()
                self._fallback_client = await context.__aenter__()
                self._fallback_context = context
            return self._fallback_client

    async def aclose(self) -> None:
        context = self._fallback_context
        self._fallback_context = None
        self._fallback_client = None
        if context is not None:
            await context.__aexit__(None, None, None)

    async def _invoke(self, method_name: str, *args, **kwargs):
        from .bnf_z3950 import BNFZ3950Error, _describe_z3950_error

        loop = asyncio.get_running_loop()
        failure: Optional[BNFZ3950Error] = None
        async with self._primary_lock:
            now = loop.time()
            if now < self._primary_unavailable_until:
                failure = self._primary_failure
                logger.info(
                    "BnF Z39.50 temporarily bypassed after %s; using SRU for %s",
                    (
                        _describe_z3950_error(failure)
                        if failure is not None
                        else "a previous retryable failure"
                    ),
                    method_name,
                )
            else:
                primary_kwargs = dict(kwargs)
                requested_timeout = primary_kwargs.get("timeout")
                if requested_timeout is None:
                    requested_timeout = getattr(self._primary, "timeout", None)
                if requested_timeout is None:
                    requested_timeout = _BNF_Z3950_MIN_PRIMARY_TIMEOUT
                primary_kwargs["timeout"] = max(
                    float(requested_timeout), _BNF_Z3950_MIN_PRIMARY_TIMEOUT
                )
                try:
                    result = await getattr(self._primary, method_name)(*args, **primary_kwargs)
                except BNFZ3950Error as exc:
                    if not exc.retryable:
                        raise
                    failure = exc
                    self._primary_failure = exc
                    self._primary_unavailable_until = loop.time() + _BNF_Z3950_FAILURE_COOLDOWN
                    logger.warning(
                        "BnF Z39.50 failed for %s (%s); switching to SRU for %ss",
                        method_name,
                        _describe_z3950_error(exc),
                        int(_BNF_Z3950_FAILURE_COOLDOWN),
                    )
                else:
                    self._primary_failure = None
                    self._primary_unavailable_until = 0.0
                    return result

        fallback = await self._get_fallback()
        fallback_method = getattr(fallback, method_name, None)
        if not callable(fallback_method):
            if failure is not None:
                raise failure
            raise RuntimeError(f"SRU fallback does not support {method_name}")
        return await fallback_method(*args, **kwargs)

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        return await self._invoke("search_by_isbn", isbn, timeout=timeout)

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        return await self._invoke("search_by_text", query, limit=limit, timeout=timeout)

    async def search_by_title_author(
        self, title: str, author_lastname: str, *, timeout: Optional[float] = None
    ) -> list[dict]:
        return await self._invoke("search_by_title_author", title, author_lastname, timeout=timeout)

    async def find_covers(self, isbn: str, *, timeout: Optional[float] = None) -> list[str]:
        return await self._invoke("find_covers", isbn, timeout=timeout)

    def __getattr__(self, name: str):
        primary_attribute = getattr(self._primary, name)
        if name.startswith("search_") and callable(primary_attribute):

            async def failover_method(*args, **kwargs):
                return await self._invoke(name, *args, **kwargs)

            return failover_method
        return primary_attribute

    async def search_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        values = tuple(isbns)
        return await self._invoke("search_many", values, batch_size=batch_size, timeout=timeout)

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[dict]:
        normalized = normalize_isbns(isbns, strict=False)
        if batch_size is not None and batch_size < 1:
            raise ValueError("batch_size must be positive")
        window_size = batch_size or max(
            1, min(getattr(self._primary, "batch_size", self.max_concurrency * 4), 1000)
        )
        for offset in range(0, len(normalized), window_size):
            batch = normalized[offset : offset + window_size]
            records = await self.search_many(batch, batch_size=len(batch), timeout=timeout)
            for record in records:
                yield record


def _create_sru_bnf_client():
    from .bnf import AsyncBNFClient

    return AsyncBNFClient(max_attempts=1)


def _configured_bnf_protocol() -> str:
    from src.bcd_api.core.config import settings

    return _active_bnf_protocol or settings.bnf_catalog_protocol


def _wrap_bnf_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    if source == "bnf" and _configured_bnf_protocol() == "z3950-intermarc":
        return _FailoverCatalogClient(client)
    return client


def create_catalog_client(source: str, **client_options: Any) -> AsyncCatalogClient:
    """Create a provider-specific client, optionally with job-specific limits."""
    # Failover-bound BnF lookups try Z39.50 once before switching to SRU.
    options = dict(client_options)
    if source == "bnf":
        protocol = _configured_bnf_protocol()
        options.setdefault("max_attempts", 1)
        if protocol == "z3950-intermarc":
            from .bnf_z3950 import AsyncBNFIntermarcClient

            return AsyncBNFIntermarcClient(**options)
        from .bnf import AsyncBNFClient

        return AsyncBNFClient(**options)
    options.setdefault("max_attempts", 1)
    if source == "google_books":
        from .google_books import AsyncGoogleBooksClient

        return AsyncGoogleBooksClient(**options)
    if source == "sudoc":
        from .sudoc import AsyncSudocClient

        return AsyncSudocClient(**options)
    raise ValueError(f"Unknown external catalog source: {source}")


async def start_shared_clients() -> None:
    """Open reusable interactive and bulk instances per provider for app lifespan."""
    global _active_bnf_protocol, _shared_clients, _shared_bulk_clients, _shared_stack
    if _shared_stack is not None:
        return

    from src.bcd_api.core.config import settings

    _active_bnf_protocol = settings.bnf_catalog_protocol
    stack = AsyncExitStack()
    clients = {}
    bulk_clients = {}
    try:
        for source in ("bnf", "google_books", "sudoc"):
            client = create_catalog_client(source)
            bulk_client = create_catalog_client(source)
            opened_client = await stack.enter_async_context(client)
            opened_bulk_client = await stack.enter_async_context(bulk_client)
            if source == "bnf" and _active_bnf_protocol == "z3950-intermarc":
                opened_client = _wrap_bnf_client(source, opened_client)
                opened_bulk_client = _wrap_bnf_client(source, opened_bulk_client)
                if isinstance(opened_client, _FailoverCatalogClient):
                    stack.push_async_callback(opened_client.aclose)
                if isinstance(opened_bulk_client, _FailoverCatalogClient):
                    stack.push_async_callback(opened_bulk_client.aclose)
                logger.info("BnF Z39.50 will connect lazily; SRU fallback is enabled")
            clients[source] = opened_client
            bulk_clients[source] = opened_bulk_client
    except BaseException:
        await stack.aclose()
        _active_bnf_protocol = None
        raise
    _shared_stack = stack
    _shared_clients = clients
    _shared_bulk_clients = bulk_clients


async def close_shared_clients() -> None:
    """Close all provider clients at application shutdown."""
    global _active_bnf_protocol, _shared_clients, _shared_bulk_clients, _shared_stack
    stack = _shared_stack
    _shared_stack = None
    _active_bnf_protocol = None
    _shared_clients = {}
    _shared_bulk_clients = {}
    if stack is not None:
        await stack.aclose()


@asynccontextmanager
async def use_catalog_client(source: str) -> AsyncIterator[AsyncCatalogClient]:
    """Borrow an app-scoped interactive client or open one outside lifespan."""
    shared = _shared_clients.get(source)
    if shared is not None:
        yield _InteractiveClientView(shared)
        return

    client = create_catalog_client(source)
    async with client as opened:
        wrapped = _wrap_bnf_client(source, opened)
        try:
            yield _InteractiveClientView(wrapped)
        finally:
            if isinstance(wrapped, _FailoverCatalogClient):
                await wrapped.aclose()


@asynccontextmanager
async def use_bulk_catalog_client(
    source: str, **client_options: Any
) -> AsyncIterator[AsyncCatalogClient]:
    """Borrow the app-scoped bulk client, or create one outside app lifespan."""
    shared = _shared_bulk_clients.get(source)
    if shared is not None:
        if client_options:
            raise ValueError("App-scoped bulk clients do not accept per-job client options")
        yield shared
        return

    client = create_catalog_client(source, **client_options)
    async with client as opened:
        wrapped = _wrap_bnf_client(source, opened)
        try:
            yield wrapped
        finally:
            if isinstance(wrapped, _FailoverCatalogClient):
                await wrapped.aclose()
