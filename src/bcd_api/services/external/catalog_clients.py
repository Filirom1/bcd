"""Lifecycle and selection for the three distinct external catalog clients."""

import asyncio
import logging
from collections.abc import Callable, Iterable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, AsyncIterator, Optional

from async_z3950 import (
    AsyncZ3950CatalogClient,
    Z3950Error,
    Z3950TargetConfig,
    describe_z3950_error,
    normalize_isbns,
)

from .catalog_client import AsyncCatalogClient

_shared_clients: dict[str, AsyncCatalogClient] = {}
_shared_bulk_clients: dict[str, AsyncCatalogClient] = {}
_shared_stack: AsyncExitStack | None = None
_active_bnf_protocol: str | None = None
_active_sudoc_protocol: str | None = None
logger = logging.getLogger(__name__)

_BNF_Z3950_PROTOCOLS = frozenset({"z3950-intermarc", "z3950-unimarc"})
_BNF_Z3950_MIN_PRIMARY_TIMEOUT = 5.0
_DEFAULT_Z3950_FAILURE_COOLDOWN = 30.0


class _InteractiveClientView:
    """Expose single-lookups while preventing bulk work on interactive clients."""

    def __init__(self, client: AsyncCatalogClient) -> None:
        self._client = client

    def __getattr__(self, name: str):
        if name in {"iter_many", "search_many"}:
            raise RuntimeError("Bulk catalog work requires use_bulk_catalog_client()")
        return getattr(self._client, name)


class _FailoverCatalogClient:
    """Use an injected fallback after retryable failures of a primary catalog client."""

    def __init__(
        self,
        primary: AsyncCatalogClient,
        *,
        fallback_factory: Callable[[], AsyncCatalogClient],
        retryable_error_type: type[Exception] | tuple[type[Exception], ...] = Z3950Error,
        error_describer=None,
        service_name: str = "catalog",
        minimum_primary_timeout: float = 0.0,
        failure_cooldown: float = 30.0,
        bulk_batch_size: int = 100,
        max_concurrency: int = 2,
    ) -> None:
        self._primary = primary
        self._fallback_factory = fallback_factory
        self._retryable_error_type = retryable_error_type
        self._error_describer = error_describer or describe_z3950_error
        self._service_name = service_name
        self._minimum_primary_timeout = minimum_primary_timeout
        self._failure_cooldown = failure_cooldown
        if bulk_batch_size < 1 or max_concurrency < 1:
            raise ValueError("bulk_batch_size and max_concurrency must be positive")
        self.bulk_batch_size = bulk_batch_size
        self._fallback_context = None
        self._fallback_client = None
        self._fallback_lock = asyncio.Lock()
        self._primary_lock = asyncio.Lock()
        self._primary_unavailable_until = 0.0
        self._primary_failure: Optional[Exception] = None
        self.max_concurrency = max_concurrency

    async def __aenter__(self) -> "_FailoverCatalogClient":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        await self.aclose()

    async def _get_fallback(self) -> AsyncCatalogClient:
        async with self._fallback_lock:
            if self._fallback_client is None:
                context = self._fallback_factory()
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
        error_type = self._retryable_error_type
        loop = asyncio.get_running_loop()
        primary_kwargs = dict(kwargs)
        requested_timeout = primary_kwargs.get("timeout")
        if requested_timeout is None:
            requested_timeout = getattr(self._primary, "timeout", None)
        if requested_timeout is None and self._minimum_primary_timeout > 0:
            requested_timeout = self._minimum_primary_timeout
        if requested_timeout is not None:
            primary_kwargs["timeout"] = max(float(requested_timeout), self._minimum_primary_timeout)

        async with self._primary_lock:
            bypass_primary = loop.time() < self._primary_unavailable_until
            failure: Optional[Exception] = self._primary_failure if bypass_primary else None

        if bypass_primary:
            logger.info(
                "%s primary temporarily bypassed after %s; using fallback for %s",
                self._service_name,
                (
                    self._error_describer(failure)
                    if failure is not None
                    else "a previous retryable failure"
                ),
                method_name,
            )
        else:
            try:
                result = await getattr(self._primary, method_name)(*args, **primary_kwargs)
            except error_type as exc:
                if not getattr(exc, "retryable", False):
                    raise
                failure = exc
                async with self._primary_lock:
                    self._primary_failure = exc
                    self._primary_unavailable_until = loop.time() + self._failure_cooldown
                logger.warning(
                    "%s primary failed for %s (%s); switching to fallback for %ss",
                    self._service_name,
                    method_name,
                    self._error_describer(exc),
                    int(self._failure_cooldown),
                )
            else:
                async with self._primary_lock:
                    self._primary_failure = None
                    self._primary_unavailable_until = 0.0
                return result

        fallback = await self._get_fallback()
        fallback_method = getattr(fallback, method_name, None)
        if not callable(fallback_method):
            if failure is not None:
                raise failure
            raise RuntimeError(f"Fallback does not support {method_name}")
        return await fallback_method(*args, **kwargs)

    async def search_by_isbn(self, isbn: str, *, timeout: Optional[float] = None) -> Optional[dict]:
        return await self._invoke("search_by_isbn", isbn, timeout=timeout)

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[dict]:
        return await self._invoke("search_by_text", query, limit=limit, timeout=timeout)

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[dict]:
        return await self._invoke(
            "search_by_title_author", title, author_lastname, limit=limit, timeout=timeout
        )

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
        window_size = self.bulk_batch_size if batch_size is None else batch_size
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


def _configured_sudoc_protocol() -> str:
    from src.bcd_api.core.config import settings

    return _active_sudoc_protocol or settings.sudoc_catalog_protocol


def _create_sru_sudoc_client():
    from .sudoc import AsyncSudocClient

    return AsyncSudocClient(max_attempts=1)


def _wrap_bnf_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    if source == "bnf" and _configured_bnf_protocol() in _BNF_Z3950_PROTOCOLS:
        from .bnf_z3950_errors import BNFZ3950Error, _describe_z3950_error
        from .bnf_z3950_profiles import BNF_INTERMARC_PROFILE

        return _FailoverCatalogClient(
            client,
            fallback_factory=_create_sru_bnf_client,
            retryable_error_type=BNFZ3950Error,
            error_describer=_describe_z3950_error,
            service_name="BnF Z39.50",
            minimum_primary_timeout=_BNF_Z3950_MIN_PRIMARY_TIMEOUT,
            failure_cooldown=_DEFAULT_Z3950_FAILURE_COOLDOWN,
            bulk_batch_size=BNF_INTERMARC_PROFILE.catalog.isbn_bulk_batch_size,
            max_concurrency=client.max_concurrency,
        )
    return client


def _wrap_sudoc_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    if source == "sudoc" and _configured_sudoc_protocol() == "z3950-unimarc":
        return _FailoverCatalogClient(
            client,
            fallback_factory=_create_sru_sudoc_client,
            service_name="Sudoc Z39.50",
            failure_cooldown=_DEFAULT_Z3950_FAILURE_COOLDOWN,
            max_concurrency=client.max_concurrency,
        )
    return client


def _wrap_selected_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    return _wrap_bnf_client(source, _wrap_sudoc_client(source, client))


def create_catalog_client(source: str, **client_options: Any) -> AsyncCatalogClient:
    """Create a provider-specific client, optionally with job-specific limits."""
    # Failover-bound BnF lookups try Z39.50 once before switching to SRU.
    options = dict(client_options)
    if source == "bnf":
        protocol = _configured_bnf_protocol()
        options.setdefault("max_attempts", 1)
        if protocol in _BNF_Z3950_PROTOCOLS:
            from src.bcd_api.core.config import settings

            target = Z3950TargetConfig(
                host=settings.bnf_z3950_host,
                port=settings.bnf_z3950_port,
                database=settings.bnf_z3950_database,
                authentication=(f"{settings.bnf_z3950_username}/{settings.bnf_z3950_password}"),
                rate_limit=settings.bnf_z3950_rate_limit,
            )
            options.setdefault("target", target)
            options.setdefault("record_encoding", settings.bnf_z3950_record_encoding)
            if protocol == "z3950-intermarc":
                from .bnf_z3950 import AsyncBNFIntermarcClient

                return AsyncBNFIntermarcClient(**options)
            from .bnf_z3950 import AsyncBNFUnimarcClient

            return AsyncBNFUnimarcClient(**options)
        from .bnf import AsyncBNFClient

        return AsyncBNFClient(**options)
    options.setdefault("max_attempts", 1)
    if source == "google_books":
        from .google_books import AsyncGoogleBooksClient

        return AsyncGoogleBooksClient(**options)
    if source == "sudoc":
        if _configured_sudoc_protocol() == "z3950-unimarc":
            from src.bcd_api.core.config import settings

            from .sudoc_z3950 import SUDOC_UNIMARC_PROFILE

            target = Z3950TargetConfig(
                host=settings.sudoc_z3950_host,
                port=settings.sudoc_z3950_port,
                database=settings.sudoc_z3950_database,
                authentication=None,
                timeout=settings.sudoc_z3950_timeout,
                rate_limit=settings.sudoc_rate_limit,
            )
            return AsyncZ3950CatalogClient(
                target=target,
                profile=SUDOC_UNIMARC_PROFILE,
                **options,
            )
        from .sudoc import AsyncSudocClient

        return AsyncSudocClient(**options)
    raise ValueError(f"Unknown external catalog source: {source}")


async def start_shared_clients() -> None:
    """Open reusable interactive and bulk instances per provider for app lifespan."""
    global _active_bnf_protocol, _active_sudoc_protocol
    global _shared_clients, _shared_bulk_clients, _shared_stack
    if _shared_stack is not None:
        return

    from src.bcd_api.core.config import settings

    _active_bnf_protocol = settings.bnf_catalog_protocol
    _active_sudoc_protocol = settings.sudoc_catalog_protocol
    stack = AsyncExitStack()
    clients = {}
    bulk_clients = {}
    try:
        for source in ("bnf", "google_books", "sudoc"):
            client = create_catalog_client(source)
            bulk_client = create_catalog_client(source)
            opened_client = await stack.enter_async_context(client)
            opened_bulk_client = await stack.enter_async_context(bulk_client)
            opened_client = _wrap_selected_client(source, opened_client)
            opened_bulk_client = _wrap_selected_client(source, opened_bulk_client)
            if isinstance(opened_client, _FailoverCatalogClient):
                stack.push_async_callback(opened_client.aclose)
                logger.info("%s Z39.50 will connect lazily; SRU fallback is enabled", source)
            if isinstance(opened_bulk_client, _FailoverCatalogClient):
                stack.push_async_callback(opened_bulk_client.aclose)
            clients[source] = opened_client
            bulk_clients[source] = opened_bulk_client
    except BaseException:
        await stack.aclose()
        _active_bnf_protocol = None
        _active_sudoc_protocol = None
        raise
    _shared_stack = stack
    _shared_clients = clients
    _shared_bulk_clients = bulk_clients


async def close_shared_clients() -> None:
    """Close all provider clients at application shutdown."""
    global _active_bnf_protocol, _active_sudoc_protocol
    global _shared_clients, _shared_bulk_clients, _shared_stack
    stack = _shared_stack
    _shared_stack = None
    _active_bnf_protocol = None
    _active_sudoc_protocol = None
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
        wrapped = _wrap_selected_client(source, opened)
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
        wrapped = _wrap_selected_client(source, opened)
        try:
            yield wrapped
        finally:
            if isinstance(wrapped, _FailoverCatalogClient):
                await wrapped.aclose()
