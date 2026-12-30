"""Opt-in live smoke tests for real provider searches and cover-image URLs.

Run explicitly with:
    pytest -o addopts='' -m 'external and asyncio' tests/integration/test_cover_providers_external.py

These tests intentionally stay out of the default deterministic suite. Google
Books may skip when its shared public quota returns HTTP 429; custom URLs need a
real fixture configured through BCD_TEST_CUSTOM_COVER_URL_PATTERN or the app
setting COVER_IMAGE_URL_PATTERN.
"""

import os
from urllib.parse import urlsplit

import httpx
import pytest

from src.bcd_api.core.config import settings
from src.bcd_api.services.external.catalog.providers.bnf.sru import BNFResponseError
from src.bcd_api.services.external.catalog.providers.google_books import (
    configure as configure_google_books,
)
from src.bcd_api.services.external.covers.registry import create_cover_providers

_IMAGE_TIMEOUT = 20
_PROVIDER_TIMEOUT = 20
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MIN_IMAGE_BYTES = 128
_LIVE_PROVIDER_CASES = [
    pytest.param("amazon", "9782070612758", id="amazon"),
    pytest.param("openlibrary", "9782070612758", id="open-library"),
    pytest.param("google_books", "9782070612758", id="google-books"),
    pytest.param("geobib", "9782070612758", id="geobib"),
    # This ISBN has a known first-cover reference in the BnF SRU record.
    pytest.param("bnf", "9782010023828", id="bnf"),
]
# The BnF has a notice for this ISBN-10 but no usable cover reference. GeoBib
# resolves it to the same BnF ARK, whose cover endpoint currently returns HTML
# HTTP 500 rather than an image. Keep both no-cover outcomes explicit.
_LIVE_NO_COVER_ISBN = "0747581088"


def _provider_settings(custom_pattern: str = "") -> dict[str, object]:
    return {
        "cover_custom_url_enabled": True,
        "cover_custom_url_timeout": _PROVIDER_TIMEOUT,
        "cover_image_url_pattern": custom_pattern,
        "cover_amazon_enabled": True,
        "cover_amazon_timeout": _PROVIDER_TIMEOUT,
        "cover_openlibrary_enabled": True,
        "cover_openlibrary_timeout": _PROVIDER_TIMEOUT,
        "cover_google_books_enabled": True,
        "cover_google_books_timeout": _PROVIDER_TIMEOUT,
        "cover_geobib_enabled": True,
        "cover_geobib_timeout": _PROVIDER_TIMEOUT,
        "bnf_enabled": True,
        "bnf_timeout": _PROVIDER_TIMEOUT,
    }


async def _assert_remote_image(urls: list[str], *, source: str | None = None) -> None:
    assert urls, "Provider returned no cover URLs for the external-test ISBN"
    last_failure = "Provider returned no URLs"
    transport_errors = []
    non_transport_failure = False
    async with httpx.AsyncClient(
        timeout=_IMAGE_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": "BCD optional external cover smoke test"},
    ) as client:
        for url in urls:
            host = urlsplit(url).hostname or "unknown host"
            try:
                response = await client.get(url)
            except httpx.HTTPError as exc:
                last_failure = f"{host} request failed: {type(exc).__name__}"
                if isinstance(exc, httpx.TransportError):
                    transport_errors.append(last_failure)
                else:
                    non_transport_failure = True
                continue

            content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
            if response.status_code != 200:
                if source == "bnf" and response.status_code >= 500:
                    pytest.skip(
                        f"BnF cover image endpoint is unavailable (HTTP {response.status_code})"
                    )
                last_failure = f"{host} returned HTTP {response.status_code}"
                non_transport_failure = True
                continue
            if not content_type.startswith("image/"):
                last_failure = f"{host} returned non-image content type {content_type!r}"
                non_transport_failure = True
                continue
            if not _MIN_IMAGE_BYTES <= len(response.content) <= _MAX_IMAGE_BYTES:
                last_failure = (
                    f"{host} returned an image with invalid size ({len(response.content)} bytes)"
                )
                non_transport_failure = True
                continue
            return

    if source and transport_errors and not non_transport_failure:
        pytest.skip(f"{source} cover image endpoint is unreachable: {transport_errors[-1]}")
    pytest.fail(last_failure)


@pytest.fixture(autouse=True)
def configure_live_catalog_clients():
    """Use the same endpoint, pacing, and optional API key as the running app."""
    configure_google_books(
        api_key=settings.google_books_api_key or None,
        rate_limit=settings.google_books_rate_limit,
    )


@pytest.mark.external
@pytest.mark.asyncio
@pytest.mark.parametrize(("source", "isbn"), _LIVE_PROVIDER_CASES)
async def test_live_provider_returns_a_reachable_cover_image(source: str, isbn: str) -> None:
    """Exercise each remote lookup and then fetch an actual image candidate."""
    provider = create_cover_providers(_provider_settings())[source]
    try:
        urls = await provider.lookup_cover(isbn, timeout=_PROVIDER_TIMEOUT)
    except httpx.HTTPStatusError as exc:
        if source == "google_books" and exc.response.status_code == 429:
            pytest.skip("Google Books public API quota is rate-limited (HTTP 429)")
        raise
    except httpx.TransportError as exc:
        pytest.skip(f"{source} catalog endpoint is unreachable: {type(exc).__name__}")
    except BNFResponseError as exc:
        if source == "bnf" and any(
            reason in str(exc).lower() for reason in ("transport failed", "http 429")
        ):
            pytest.skip("BnF catalog endpoint is unavailable or rate-limited")
        raise

    if source == "bnf" and not urls:
        pytest.skip("BnF cover image endpoint did not return an image for this fixture")
    await _assert_remote_image(urls, source=source)


@pytest.mark.external
@pytest.mark.asyncio
async def test_live_bnf_notice_without_cover_returns_no_candidates() -> None:
    """A found BnF notice without a cover is not an image-provider error."""
    provider = create_cover_providers(_provider_settings())["bnf"]
    try:
        urls = await provider.lookup_cover(_LIVE_NO_COVER_ISBN, timeout=_PROVIDER_TIMEOUT)
    except BNFResponseError as exc:
        if any(reason in str(exc).lower() for reason in ("transport failed", "http 429")):
            pytest.skip("BnF catalog endpoint is unavailable or rate-limited")
        raise
    assert urls == []


@pytest.mark.external
@pytest.mark.asyncio
async def test_live_geobib_missing_cover_is_not_an_image() -> None:
    """Exercise the real missing-cover response, not only successful thumbnails."""
    provider = create_cover_providers(_provider_settings())["geobib"]
    urls = await provider.lookup_cover(_LIVE_NO_COVER_ISBN, timeout=_PROVIDER_TIMEOUT)
    assert urls, "Geobib's direct URL adapter should expose its candidate URL"

    async with httpx.AsyncClient(
        timeout=_IMAGE_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": "BCD optional external cover smoke test"},
    ) as client:
        response = await client.get(urls[0])

    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
    assert response.status_code != 200 or not content_type.startswith("image/"), (
        "The known no-cover ISBN unexpectedly became a reachable Geobib image; "
        "update this fixture and its expected behavior."
    )


@pytest.mark.external
@pytest.mark.asyncio
async def test_live_custom_url_pattern_returns_a_reachable_cover_image() -> None:
    """Test the configurable URL source only when a public fixture is supplied."""
    pattern = os.getenv("BCD_TEST_CUSTOM_COVER_URL_PATTERN") or settings.cover_image_url_pattern
    if not pattern:
        pytest.skip("Set BCD_TEST_CUSTOM_COVER_URL_PATTERN to a public image URL template")

    provider = create_cover_providers(_provider_settings(pattern))["custom_url"]
    urls = await provider.lookup_cover("9782070612758", timeout=_PROVIDER_TIMEOUT)
    await _assert_remote_image(urls)
