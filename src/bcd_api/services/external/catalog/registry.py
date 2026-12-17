"""Lifecycle and selection for registered external catalog clients."""

import asyncio
import logging
import time
from collections.abc import Callable, Iterable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any, AsyncIterator, Optional

from async_z3950 import (
    Z3950Error,
    Z3950TargetConfig,
    describe_z3950_error,
)
from marc_records import normalize_isbns

from .client import AsyncCatalogClient
from .models import CatalogRecord
from .provider_registry import catalog_provider_map

_shared_clients: dict[str, AsyncCatalogClient] = {}
_shared_bulk_clients: dict[str, AsyncCatalogClient] = {}
_shared_stack: AsyncExitStack | None = None
_active_bnf_protocol: str | None = None
_active_sudoc_protocol: str | None = None
_configured_catalog_endpoints: dict[str, list[dict[str, Any]]] | None = None
_active_catalog_endpoints: dict[str, list[dict[str, Any]]] | None = None
_configured_catalog_language: str | None = None
logger = logging.getLogger(__name__)

_BNF_Z3950_PROTOCOLS = frozenset({"z3950-intermarc", "z3950-unimarc"})
_BNF_Z3950_MIN_PRIMARY_TIMEOUT = 5.0
_DEFAULT_Z3950_FAILURE_COOLDOWN = 30.0


def configure_catalog_endpoints(endpoints: dict[str, list[dict[str, Any]]] | None) -> None:
    """Set endpoint configuration before the shared clients are opened."""
    global _configured_catalog_endpoints
    _configured_catalog_endpoints = endpoints


def configure_catalog_language(language: str | None) -> None:
    """Set the language used by catalog query profiles and localized mappings."""
    global _configured_catalog_language
    language_value = getattr(language, "value", language)
    _configured_catalog_language = (
        str(language_value).strip() if language_value is not None else None
    )
    for client in (*_shared_clients.values(), *_shared_bulk_clients.values()):
        _set_client_catalog_language(client, _configured_catalog_language)


def _set_client_catalog_language(client: Any, language: str | None) -> None:
    """Update clients with language-sensitive searches through wrappers."""
    visited: set[int] = set()
    pending = [client]
    while pending:
        current = pending.pop()
        if current is None or id(current) in visited:
            continue
        visited.add(id(current))
        set_language = getattr(current, "set_language", None)
        if callable(set_language):
            set_language(language)
            continue
        for name in ("_client", "_primary", "_fallback_client"):
            nested = getattr(current, name, None)
            if nested is not None:
                pending.append(nested)


def _configured_endpoints(source: str) -> list[dict[str, Any]] | None:
    config = _active_catalog_endpoints or _configured_catalog_endpoints
    provider = catalog_provider_map().get(source)
    if config is None or provider is None or not provider.endpoint_protocols:
        return None
    endpoints = config.get(source, [])
    return [
        endpoint
        for endpoint in endpoints
        if endpoint.get("enabled", True)
        and endpoint.get("protocol") in provider.endpoint_protocols
    ]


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
        fallback_factory: Callable[[], AsyncCatalogClient] | None,
        service_name: str = "catalog",
        minimum_primary_timeout: float = 0.0,
        endpoint_timeout: float | None = None,
        failure_cooldown: float = 30.0,
        bulk_batch_size: int = 100,
        max_concurrency: int = 2,
    ) -> None:
        self._primary = primary
        self._fallback_factory = fallback_factory
        self._service_name = service_name
        self._minimum_primary_timeout = minimum_primary_timeout
        self._endpoint_timeout = endpoint_timeout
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
                if self._fallback_factory is None:
                    raise RuntimeError("No fallback endpoint is configured")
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
        loop = asyncio.get_running_loop()
        primary_kwargs = dict(kwargs)
        requested_timeout = (
            self._endpoint_timeout
            if self._endpoint_timeout is not None
            else primary_kwargs.get("timeout")
        )
        if requested_timeout is None:
            requested_timeout = getattr(self._primary, "timeout", None)
        if requested_timeout is not None:
            primary_kwargs["timeout"] = (
                float(requested_timeout)
                if self._endpoint_timeout is not None
                else max(float(requested_timeout), self._minimum_primary_timeout)
            )
        elif self._minimum_primary_timeout > 0:
            primary_kwargs["timeout"] = self._minimum_primary_timeout

        async with self._primary_lock:
            bypass_primary = loop.time() < self._primary_unavailable_until
            failure: Optional[Exception] = self._primary_failure if bypass_primary else None

        if bypass_primary:
            logger.info(
                "%s primary temporarily bypassed after %s; using fallback for %s",
                self._service_name,
                (
                    describe_z3950_error(failure)
                    if failure is not None
                    else "a previous retryable failure"
                ),
                method_name,
            )
        else:
            try:
                result = await getattr(self._primary, method_name)(*args, **primary_kwargs)
            except Exception as exc:
                if not _is_retryable_endpoint_error(exc):
                    raise
                failure = exc
                async with self._primary_lock:
                    self._primary_failure = exc
                    self._primary_unavailable_until = loop.time() + self._failure_cooldown
                logger.warning(
                    "%s primary failed for %s (%s); switching to fallback for %ss",
                    self._service_name,
                    method_name,
                    describe_z3950_error(exc),
                    int(self._failure_cooldown),
                )
            else:
                async with self._primary_lock:
                    self._primary_failure = None
                    self._primary_unavailable_until = 0.0
                return result

        if self._fallback_factory is None:
            if failure is not None:
                raise failure
            raise RuntimeError("No fallback endpoint is configured")
        fallback = await self._get_fallback()
        fallback_method = getattr(fallback, method_name, None)
        if not callable(fallback_method):
            if failure is not None:
                raise failure
            raise RuntimeError(f"Fallback does not support {method_name}")
        return await fallback_method(*args, **kwargs)

    async def search_by_isbn(
        self, isbn: str, *, timeout: Optional[float] = None
    ) -> Optional[CatalogRecord]:
        return await self._invoke("search_by_isbn", isbn, timeout=timeout)

    async def search_by_text(
        self, query: str, *, limit: int = 10, timeout: Optional[float] = None
    ) -> list[CatalogRecord]:
        return await self._invoke("search_by_text", query, limit=limit, timeout=timeout)

    async def search_by_title_author(
        self,
        title: str,
        author_lastname: str,
        *,
        limit: int = 10,
        timeout: Optional[float] = None,
    ) -> list[CatalogRecord]:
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
    ) -> list[CatalogRecord]:
        values = tuple(isbns)
        return await self._invoke("search_many", values, batch_size=batch_size, timeout=timeout)

    async def iter_many(
        self,
        isbns: Iterable[str],
        *,
        batch_size: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AsyncIterator[CatalogRecord]:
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
    from src.bcd_api.core.config import settings

    from .providers.bnf.sru import AsyncBNFClient

    return AsyncBNFClient(
        url=settings.bnf_api_url,
        rate_limit=settings.bnf_rate_limit,
        max_attempts=1,
    )


def _create_bnf_endpoint_client(endpoint: dict[str, Any], **client_options: Any):
    """Build a client using the registered BnF MARC profiles."""
    from src.bcd_api.core.config import settings

    protocol = endpoint["protocol"]
    options = dict(client_options)
    options.setdefault(
        "max_attempts",
        2 if protocol.startswith("z3950-") or protocol == "sparql" else 1,
    )
    if protocol == "sparql":
        return _create_sparql_endpoint_client("bnf", endpoint, **options)
    if protocol == "sru":
        from .providers.bnf.sru import AsyncBNFClient

        return AsyncBNFClient(url=endpoint["url"], rate_limit=settings.bnf_rate_limit, **options)
    username = str(endpoint.get("username") or "").strip()
    password = str(endpoint.get("password") or "").strip()
    authentication = f"{username}/{password}" if username or password else None
    target = Z3950TargetConfig(
        host=endpoint["host"],
        port=int(endpoint["port"]),
        database=endpoint["database"],
        authentication=authentication,
        rate_limit=settings.bnf_z3950_rate_limit,
    )
    options.setdefault("target", target)
    options.setdefault("record_encoding", endpoint.get("record_encoding", "utf-8"))
    if protocol == "z3950-intermarc":
        from .providers.bnf.z3950 import AsyncBNFIntermarcClient

        return AsyncBNFIntermarcClient(**options)
    from .providers.bnf.z3950 import AsyncBNFUnimarcClient

    return AsyncBNFUnimarcClient(**options)


def _create_sudoc_endpoint_client(endpoint: dict[str, Any], **client_options: Any):
    """Build a client using the registered Sudoc PICA+/UNIMARC profiles."""
    from src.bcd_api.core.config import settings

    options = dict(client_options)
    options.setdefault(
        "max_attempts",
        2 if endpoint["protocol"].startswith("z3950-") else 1,
    )
    if endpoint["protocol"] == "sru":
        from .providers.sudoc.sru import AsyncSudocClient

        return AsyncSudocClient(
            url=endpoint["url"], rate_limit=settings.sudoc_rate_limit, **options
        )
    if endpoint["protocol"] != "z3950-unimarc":
        raise ValueError(f"Unsupported SUDOC endpoint protocol: {endpoint['protocol']}")
    from .providers.sudoc.z3950 import SUDOC_UNIMARC_PROFILE

    username = str(endpoint.get("username") or "").strip()
    password = str(endpoint.get("password") or "").strip()
    target = Z3950TargetConfig(
        host=endpoint["host"],
        port=int(endpoint["port"]),
        database=endpoint["database"],
        authentication=f"{username}/{password}" if username or password else None,
        timeout=settings.sudoc_z3950_timeout,
        rate_limit=settings.sudoc_rate_limit,
    )
    from .adapters import BCDSudocZ3950CatalogClient

    return BCDSudocZ3950CatalogClient(target=target, profile=SUDOC_UNIMARC_PROFILE, **options)


def _create_sparql_endpoint_client(source: str, endpoint: dict[str, Any], **options: Any):
    """Create a generic SPARQL catalog adapter with the source's query profile."""
    from async_sparql import SPARQL_PROVIDER_PROFILES

    from .providers.sparql import AsyncSparqlCatalogClient

    try:
        profile, defaults = SPARQL_PROVIDER_PROFILES[source]
    except KeyError as exc:
        raise ValueError(f"No SPARQL profile is registered for {source}") from exc
    provider = catalog_provider_map().get(source)
    username = str(endpoint.get("username") or "")
    password = str(endpoint.get("password") or "")
    if bool(username) != bool(password):
        raise ValueError("SPARQL username and password must be provided together")
    target = replace(
        defaults,
        endpoint=endpoint["url"],
        timeout=float(endpoint.get("timeout") or defaults.timeout),
        auth=(username, password) if username and password else defaults.auth,
    )
    return AsyncSparqlCatalogClient(
        source=source,
        target=target,
        profile=profile,
        language=_configured_catalog_language,
        control_identifier_field=provider.control_identifier_field if provider else None,
        control_identifier_pattern=provider.control_identifier_pattern if provider else None,
        identifier_medium_types=(provider.identifier_medium_types if provider else None),
        **options,
    )


@dataclass(frozen=True)
class _EndpointProviderAdapter:
    """Registered protocol factories and failover policy for one record profile."""

    create_client: Callable[..., AsyncCatalogClient]
    minimum_timeout: Callable[[dict[str, Any]], float] = lambda _endpoint: 0.0


_ENDPOINT_PROVIDER_ADAPTERS = {
    "bnf": _EndpointProviderAdapter(
        create_client=_create_bnf_endpoint_client,
        minimum_timeout=lambda endpoint: (
            _BNF_Z3950_MIN_PRIMARY_TIMEOUT if endpoint["protocol"].startswith("z3950-") else 0.0
        ),
    ),
    "sudoc": _EndpointProviderAdapter(create_client=_create_sudoc_endpoint_client),
    "wikidata": _EndpointProviderAdapter(
        create_client=lambda endpoint, **options: _create_sparql_endpoint_client(
            "wikidata", endpoint, **options
        )
    ),
}


def _create_endpoint_client(source: str, endpoint: dict[str, Any], **client_options: Any):
    """Create an endpoint client through the registered MARC-profile adapter."""
    provider = catalog_provider_map().get(source)
    adapter = _ENDPOINT_PROVIDER_ADAPTERS.get(provider.profile_id) if provider else None
    if adapter is None:
        raise ValueError(f"No endpoint adapter is registered for {source}")
    return adapter.create_client(endpoint, **client_options)


def _is_retryable_endpoint_error(error: Exception) -> bool:
    if isinstance(error, Z3950Error):
        return bool(error.retryable)
    import httpx
    from async_sparql.errors import SparqlResponseError, SparqlTransportError
    from async_sru.errors import SRUResponseError, SRUTransientError

    from .providers.bnf.sru import BNFResponseError, BNFTransientError

    if isinstance(error, (SRUTransientError, BNFTransientError)):
        return True
    if isinstance(error, SparqlTransportError):
        return True
    if isinstance(error, SparqlResponseError):
        return error.status_code in {408, 429} or bool(
            error.status_code and 500 <= error.status_code <= 599
        )
    if not isinstance(error, (SRUResponseError, BNFResponseError)):
        return False
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, httpx.TransportError):
            return True
        if isinstance(current, httpx.HTTPStatusError):
            return current.response.status_code in {408, 425, 429, 500, 502, 503, 504}
        current = current.__cause__
    return False


def _configured_bnf_protocol() -> str:
    endpoints = _configured_endpoints("bnf")
    if endpoints:
        return endpoints[0]["protocol"]
    from src.bcd_api.core.config import settings

    return _active_bnf_protocol or settings.bnf_catalog_protocol


def _configured_sudoc_protocol() -> str:
    endpoints = _configured_endpoints("sudoc")
    if endpoints:
        return endpoints[0]["protocol"]
    from src.bcd_api.core.config import settings

    return _active_sudoc_protocol or settings.sudoc_catalog_protocol


def _create_sru_sudoc_client():
    from src.bcd_api.core.config import settings

    from .providers.sudoc.sru import AsyncSudocClient

    return AsyncSudocClient(
        url=settings.sudoc_api_url,
        rate_limit=settings.sudoc_rate_limit,
        max_attempts=1,
    )


def _wrap_bnf_profile(client: AsyncCatalogClient) -> AsyncCatalogClient:
    if _configured_bnf_protocol() in _BNF_Z3950_PROTOCOLS:
        from .providers.bnf.z3950_profiles import BNF_INTERMARC_PROFILE

        return _FailoverCatalogClient(
            client,
            fallback_factory=_create_sru_bnf_client,
            service_name="BnF Z39.50",
            minimum_primary_timeout=_BNF_Z3950_MIN_PRIMARY_TIMEOUT,
            failure_cooldown=_DEFAULT_Z3950_FAILURE_COOLDOWN,
            bulk_batch_size=BNF_INTERMARC_PROFILE.catalog.isbn_bulk_batch_size,
            max_concurrency=client.max_concurrency,
        )
    return client


def _wrap_sudoc_profile(client: AsyncCatalogClient) -> AsyncCatalogClient:
    if _configured_sudoc_protocol() == "z3950-unimarc":
        return _FailoverCatalogClient(
            client,
            fallback_factory=_create_sru_sudoc_client,
            service_name="Sudoc Z39.50",
            failure_cooldown=_DEFAULT_Z3950_FAILURE_COOLDOWN,
            max_concurrency=client.max_concurrency,
        )
    return client


def _identity_client(client: AsyncCatalogClient) -> AsyncCatalogClient:
    return client


_LEGACY_BNF_WRAPPERS = {"bnf": _wrap_bnf_profile}
_LEGACY_SUDOC_WRAPPERS = {"sudoc": _wrap_sudoc_profile}
_LEGACY_CLIENT_WRAPPERS: dict[str, tuple[Callable, ...]] = {
    "bnf": (_wrap_bnf_profile,),
    "sudoc": (_wrap_sudoc_profile,),
}


def _wrap_bnf_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    """Compatibility shim around the registered legacy profile wrapper."""
    provider = catalog_provider_map().get(source)
    return _LEGACY_BNF_WRAPPERS.get(provider.profile_id if provider else "", _identity_client)(
        client
    )


def _wrap_sudoc_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    """Compatibility shim around the registered legacy profile wrapper."""
    provider = catalog_provider_map().get(source)
    return _LEGACY_SUDOC_WRAPPERS.get(provider.profile_id if provider else "", _identity_client)(
        client
    )


def _create_legacy_bnf_client(**client_options: Any) -> AsyncCatalogClient:
    """Retain the environment-only BnF setup for direct library callers."""
    from src.bcd_api.core.config import settings

    protocol = _configured_bnf_protocol()
    options = dict(client_options)
    options.setdefault("max_attempts", 2 if protocol in _BNF_Z3950_PROTOCOLS else 1)
    if protocol in _BNF_Z3950_PROTOCOLS:
        target = Z3950TargetConfig(
            host=settings.bnf_z3950_host,
            port=settings.bnf_z3950_port,
            database=settings.bnf_z3950_database,
            authentication=f"{settings.bnf_z3950_username}/{settings.bnf_z3950_password}",
            rate_limit=settings.bnf_z3950_rate_limit,
        )
        options.setdefault("target", target)
        options.setdefault("record_encoding", settings.bnf_z3950_record_encoding)
        if protocol == "z3950-intermarc":
            from .providers.bnf.z3950 import AsyncBNFIntermarcClient

            return AsyncBNFIntermarcClient(**options)
        from .providers.bnf.z3950 import AsyncBNFUnimarcClient

        return AsyncBNFUnimarcClient(**options)
    from .providers.bnf.sru import AsyncBNFClient

    options.setdefault("url", settings.bnf_api_url)
    options.setdefault("rate_limit", settings.bnf_rate_limit)
    return AsyncBNFClient(**options)


def _create_legacy_sudoc_client(**client_options: Any) -> AsyncCatalogClient:
    """Retain the environment-only Sudoc setup for direct library callers."""
    from src.bcd_api.core.config import settings

    protocol = _configured_sudoc_protocol()
    options = dict(client_options)
    options.setdefault("max_attempts", 2 if protocol == "z3950-unimarc" else 1)
    if protocol == "z3950-unimarc":
        from .adapters import BCDSudocZ3950CatalogClient
        from .providers.sudoc.z3950 import SUDOC_UNIMARC_PROFILE

        target = Z3950TargetConfig(
            host=settings.sudoc_z3950_host,
            port=settings.sudoc_z3950_port,
            database=settings.sudoc_z3950_database,
            authentication=None,
            timeout=settings.sudoc_z3950_timeout,
            rate_limit=settings.sudoc_rate_limit,
        )
        return BCDSudocZ3950CatalogClient(target=target, profile=SUDOC_UNIMARC_PROFILE, **options)
    from .providers.sudoc.sru import AsyncSudocClient

    options.setdefault("url", settings.sudoc_api_url)
    options.setdefault("rate_limit", settings.sudoc_rate_limit)
    return AsyncSudocClient(**options)


def _create_google_books_client(**client_options: Any) -> AsyncCatalogClient:
    from .providers.google_books import AsyncGoogleBooksClient

    options = dict(client_options)
    options.setdefault("max_attempts", 1)
    options.setdefault("language", _configured_catalog_language)
    return AsyncGoogleBooksClient(**options)


def _create_issn_portal_client(**client_options: Any) -> AsyncCatalogClient:
    from .providers.issn_portal import AsyncISSNPortalClient

    options = dict(client_options)
    options.setdefault("max_attempts", 2)
    return AsyncISSNPortalClient(**options)


def _create_legacy_wikidata_client(**client_options: Any) -> AsyncCatalogClient:
    from async_sparql import SPARQL_PROVIDER_PROFILES

    from .providers.sparql import AsyncSparqlCatalogClient

    profile, target = SPARQL_PROVIDER_PROFILES["wikidata"]
    provider = catalog_provider_map().get("wikidata")
    return AsyncSparqlCatalogClient(
        source="wikidata",
        target=target,
        profile=profile,
        language=_configured_catalog_language,
        control_identifier_field=provider.control_identifier_field if provider else None,
        control_identifier_pattern=provider.control_identifier_pattern if provider else None,
        identifier_medium_types=(provider.identifier_medium_types if provider else None),
        **client_options,
    )


_LEGACY_CLIENT_FACTORIES: dict[str, Callable[..., AsyncCatalogClient]] = {
    "bnf": _create_legacy_bnf_client,
    "google_books": _create_google_books_client,
    "issn_portal": _create_issn_portal_client,
    "sudoc": _create_legacy_sudoc_client,
    "wikidata": _create_legacy_wikidata_client,
}


def _wrap_selected_client(source: str, client: AsyncCatalogClient) -> AsyncCatalogClient:
    endpoints = _configured_endpoints(source)
    if endpoints is not None:
        provider = catalog_provider_map().get(source)
        adapter = _ENDPOINT_PROVIDER_ADAPTERS.get(provider.profile_id) if provider else None
        if adapter is None:
            raise ValueError(f"No endpoint adapter is registered for {source}")
        if not endpoints:
            raise ValueError(f"No enabled endpoints are configured for {source}")

        def wrap_endpoint(index: int, endpoint_client: AsyncCatalogClient):
            endpoint = endpoints[index]
            has_fallback = index + 1 < len(endpoints)
            minimum_timeout = adapter.minimum_timeout(endpoint)
            endpoint_timeout = endpoint.get("timeout")
            if not (has_fallback or minimum_timeout > 0 or endpoint_timeout is not None):
                return endpoint_client
            fallback_factory = (
                (lambda: build_fallback(index + 1)) if has_fallback else None
            )
            return _FailoverCatalogClient(
                endpoint_client,
                fallback_factory=fallback_factory,
                service_name=f"{source} {endpoint['protocol']}",
                minimum_primary_timeout=minimum_timeout,
                endpoint_timeout=endpoint_timeout,
                failure_cooldown=_DEFAULT_Z3950_FAILURE_COOLDOWN,
                max_concurrency=endpoint_client.max_concurrency,
            )

        def build_fallback(index: int) -> AsyncCatalogClient:
            fallback = _create_endpoint_client(source, endpoints[index])
            return wrap_endpoint(index, fallback)

        return wrap_endpoint(0, client)
    provider = catalog_provider_map().get(source)
    for wrapper in _LEGACY_CLIENT_WRAPPERS.get(provider.profile_id if provider else "", ()):
        client = wrapper(client)
    return client


def create_catalog_client(source: str, **client_options: Any) -> AsyncCatalogClient:
    """Create a provider-specific client, optionally with job-specific limits."""
    endpoints = _configured_endpoints(source)
    if endpoints is not None:
        if not endpoints:
            raise ValueError(f"No enabled endpoints are configured for {source}")
        return _create_endpoint_client(source, endpoints[0], **client_options)
    # Each supported provider registers a client factory. Adding a provider
    # does not add another source-specific branch to this lifecycle code.
    provider = catalog_provider_map().get(source)
    factory = _LEGACY_CLIENT_FACTORIES.get(provider.profile_id) if provider else None
    if factory is None:
        raise ValueError(f"Unknown external catalog source: {source}")
    return factory(**client_options)


async def test_catalog_endpoint(
    source: str,
    endpoint: dict[str, Any],
    *,
    timeout: float = 5,
) -> dict[str, Any]:
    """Test one configured endpoint directly without changing active clients."""
    source = source.strip().lower()
    provider = catalog_provider_map().get(source)
    started = time.perf_counter()
    try:
        if provider is None:
            raise ValueError(f"Unknown external catalog source: {source}")
        if endpoint.get("protocol") not in provider.endpoint_protocols:
            raise ValueError(f"Unsupported endpoint protocol for {source}")
        adapter = _ENDPOINT_PROVIDER_ADAPTERS.get(provider.profile_id)
        if adapter is None:
            raise ValueError(f"No endpoint adapter is registered for {source}")
        endpoint_timeout = endpoint.get("timeout")
        request_timeout = (
            float(endpoint_timeout)
            if endpoint_timeout is not None
            else max(float(timeout), adapter.minimum_timeout(endpoint))
        )

        from src.bcd_api.utils.catalog_input import classify_catalog_input

        test_query = provider.protocol_test_queries.get(
            endpoint["protocol"], provider.test_query
        )
        classified = classify_catalog_input(test_query)
        identifier_type = classified.identifier_type
        text_query = endpoint["protocol"] == "sparql" and identifier_type is None
        if not text_query and identifier_type not in provider.identifier_types:
            raise ValueError(f"Invalid test query for external catalog source: {source}")
        client = _create_endpoint_client(source, endpoint)
        async with asyncio.timeout(request_timeout):
            async with client as opened:
                method = (
                    getattr(opened, "search_by_text", None)
                    if text_query
                    else getattr(opened, f"search_by_{identifier_type}", None)
                )
                if not callable(method):
                    search_type = "text" if text_query else identifier_type.upper()
                    raise ValueError(f"{source} does not implement {search_type} search")
                search_value = test_query if text_query else classified.identifier_value
                result = await method(search_value, timeout=request_timeout)
        return {
            "source": source,
            "status": "reachable" if result else "not_found",
            "ok": True,
            "found": bool(result),
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
        }
    except Exception as exc:
        return {
            "source": source,
            "status": "error",
            "ok": False,
            "error": str(exc) or type(exc).__name__,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
        }


async def start_shared_clients() -> None:
    """Open reusable interactive and bulk instances per provider for app lifespan."""
    global _active_bnf_protocol, _active_sudoc_protocol
    global _active_catalog_endpoints
    global _shared_clients, _shared_bulk_clients, _shared_stack
    if _shared_stack is not None:
        return

    from .provider_registry import catalog_provider_ids, catalog_provider_map

    _active_catalog_endpoints = _configured_catalog_endpoints
    _active_bnf_protocol = _configured_bnf_protocol()
    _active_sudoc_protocol = _configured_sudoc_protocol()
    provider_definitions = catalog_provider_map()
    stack = AsyncExitStack()
    clients = {}
    bulk_clients = {}
    try:
        for source in catalog_provider_ids():
            definition = provider_definitions[source]
            if definition.endpoint_protocols and not _configured_endpoints(source):
                logger.warning("Skipping %s because it has no enabled catalog endpoints", source)
                continue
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
        _active_catalog_endpoints = None
        raise
    _shared_stack = stack
    _shared_clients = clients
    _shared_bulk_clients = bulk_clients


async def close_shared_clients() -> None:
    """Close all provider clients at application shutdown."""
    global _active_bnf_protocol, _active_sudoc_protocol
    global _active_catalog_endpoints
    global _shared_clients, _shared_bulk_clients, _shared_stack
    stack = _shared_stack
    _shared_stack = None
    _active_bnf_protocol = None
    _active_sudoc_protocol = None
    _active_catalog_endpoints = None
    _shared_clients = {}
    _shared_bulk_clients = {}
    if stack is not None:
        await stack.aclose()


async def reconfigure_shared_clients(
    endpoints: dict[str, list[dict[str, Any]]] | None,
    *,
    language: str | None = None,
) -> None:
    """Replace app-scoped clients after an administrator changes endpoints."""
    was_running = _shared_stack is not None
    configure_catalog_endpoints(endpoints)
    if language is not None:
        configure_catalog_language(language)
    if was_running:
        await close_shared_clients()
        await start_shared_clients()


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
