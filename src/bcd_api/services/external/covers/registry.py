"""Async provider adapters used by the librarian's explicit cover picker.

Direct-URL providers reuse the URL construction already used by the legacy
cover downloader. Google Books and BnF adapters delegate to their existing
catalog clients, which expose both notice and cover lookup interfaces.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from ..catalog.registry import use_catalog_client
from . import service as cover_service


class AsyncCoverProvider(Protocol):
    """One asynchronous contract for all cover sources."""

    source: str

    async def lookup_cover(self, isbn: str, *, timeout: float) -> list[str]: ...


class _DirectURLCoverProvider:
    source: str

    def __init__(self, settings: Mapping[str, bool | int | str | None]):
        self.settings = settings

    def selection_urls(self, isbn: str) -> list[str]:
        """Return only URLs this provider is permitted to fetch for this ISBN."""
        return cover_service.cover_url_candidates(self.source, isbn, self.settings)

    async def lookup_cover(self, isbn: str, *, timeout: float) -> list[str]:
        # The browser loads returned images concurrently and reports which
        # previews actually exist. URL-only providers need no blocking probe.
        del timeout
        return self.selection_urls(isbn)


class CustomURLCoverProvider(_DirectURLCoverProvider):
    source = "custom_url"


class AmazonCoverProvider(_DirectURLCoverProvider):
    source = "amazon"


class OpenLibraryCoverProvider(_DirectURLCoverProvider):
    source = "openlibrary"


class GeobibCoverProvider(_DirectURLCoverProvider):
    source = "geobib"


class GoogleBooksCoverProvider:
    """Cover adapter backed by the shared Google Books notice client."""

    source = "google_books"

    async def lookup_cover(self, isbn: str, *, timeout: float) -> list[str]:
        async with use_catalog_client(self.source) as client:
            return await client.find_covers(isbn, timeout=timeout)


class BnfCoverProvider:
    """Cover adapter backed by the shared BnF notice client and UNIMARC parser."""

    source = "bnf"

    async def lookup_cover(self, isbn: str, *, timeout: float) -> list[str]:
        async with use_catalog_client(self.source) as client:
            return await client.find_covers(isbn, timeout=timeout)


_DIRECT_PROVIDER_TYPES = {
    "custom_url": CustomURLCoverProvider,
    "amazon": AmazonCoverProvider,
    "openlibrary": OpenLibraryCoverProvider,
    "geobib": GeobibCoverProvider,
}


def create_cover_providers(
    settings: Mapping[str, bool | int | str | None],
) -> dict[str, AsyncCoverProvider]:
    """Create the single provider set used for preview and selection checks."""
    providers: dict[str, AsyncCoverProvider] = {
        source: provider_type(settings) for source, provider_type in _DIRECT_PROVIDER_TYPES.items()
    }
    providers["google_books"] = GoogleBooksCoverProvider()
    providers["bnf"] = BnfCoverProvider()
    return providers


def direct_provider_accepts_url(
    source: str,
    isbn: str,
    cover_url: str,
    settings: Mapping[str, bool | int | str | None],
) -> bool:
    """Ensure a submitted direct-provider URL is one generated for this ISBN."""
    provider_type = _DIRECT_PROVIDER_TYPES.get(source)
    if provider_type is None:
        return False
    return cover_url in provider_type(settings).selection_urls(isbn)


async def catalog_provider_accepts_url(
    source: str, isbn: str, cover_url: str, *, timeout: float
) -> bool:
    """Revalidate Google/BnF choices through the existing notice lookup code."""
    if source not in {"google_books", "bnf"}:
        return False
    async with use_catalog_client(source) as client:
        urls = await client.find_covers(isbn, timeout=timeout)
    return cover_url in urls
