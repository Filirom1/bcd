"""Lifecycle and selection for the three distinct external catalog clients."""

from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, AsyncIterator

from .catalog_client import AsyncCatalogClient

_shared_clients: dict[str, AsyncCatalogClient] = {}
_shared_stack: AsyncExitStack | None = None


class _InteractiveClientView:
    """Expose single-lookups while preventing bulk work on interactive clients."""

    def __init__(self, client: AsyncCatalogClient) -> None:
        self._client = client

    def __getattr__(self, name: str):
        if name in {"iter_many", "search_many"}:
            raise RuntimeError(
                "Bulk catalog work requires use_bulk_catalog_client() or a job-owned client"
            )
        return getattr(self._client, name)


def create_catalog_client(source: str, **client_options: Any) -> AsyncCatalogClient:
    """Create a provider-specific client, optionally with job-specific limits."""
    # External lookups fail fast and move on to another source; do not retry
    # transient failures against the same provider in user-facing workflows.
    options = {"max_attempts": 1}
    options.update(client_options)
    if source == "bnf":
        from .bnf import AsyncBNFClient

        return AsyncBNFClient(**options)
    if source == "google_books":
        from .google_books import AsyncGoogleBooksClient

        return AsyncGoogleBooksClient(**options)
    if source == "sudoc":
        from .sudoc import AsyncSudocClient

        return AsyncSudocClient(**options)
    raise ValueError(f"Unknown external catalog source: {source}")


async def start_shared_clients() -> None:
    """Open one reusable instance per provider for the FastAPI lifespan."""
    global _shared_clients, _shared_stack
    if _shared_stack is not None:
        return

    stack = AsyncExitStack()
    clients = {}
    try:
        for source in ("bnf", "google_books", "sudoc"):
            client = create_catalog_client(source)
            clients[source] = await stack.enter_async_context(client)
    except BaseException:
        await stack.aclose()
        raise
    _shared_stack = stack
    _shared_clients = clients


async def close_shared_clients() -> None:
    """Close all provider clients at application shutdown."""
    global _shared_clients, _shared_stack
    stack = _shared_stack
    _shared_stack = None
    _shared_clients = {}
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
        yield _InteractiveClientView(opened)


@asynccontextmanager
async def use_bulk_catalog_client(
    source: str, **client_options: Any
) -> AsyncIterator[AsyncCatalogClient]:
    """Open a job-owned client; bulk work must not queue on interactive clients."""
    client = create_catalog_client(source, **client_options)
    async with client as opened:
        yield opened
