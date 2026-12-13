"""Progressive async cover lookup and explicit selected-cover persistence."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import os
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import httpx
from marc_records import normalize_isbns

from src.bcd_api.schemas.cover_picker import (
    CoverPickerPreviewResponse,
    CoverProviderPreview,
    CoverSelection,
)
from src.bcd_api.schemas.notice_enrichment import NoticeEnrichmentCoverSelection
from src.bcd_api.services.external.catalog.registry import use_catalog_client
from src.bcd_api.services.external.covers import service as cover_service
from src.bcd_api.services.external.covers.registry import (
    catalog_provider_accepts_url,
    create_cover_providers,
    direct_provider_accepts_url,
)

logger = logging.getLogger(__name__)

_PROVIDER_ORDER = (
    "custom_url",
    "amazon",
    "openlibrary",
    "google_books",
    "geobib",
    "bnf",
)
_PROVIDER_SETTINGS = {
    "custom_url": ("cover_custom_url_enabled", "cover_custom_url_timeout"),
    "amazon": ("cover_amazon_enabled", "cover_amazon_timeout"),
    "openlibrary": ("cover_openlibrary_enabled", "cover_openlibrary_timeout"),
    "google_books": ("cover_google_books_enabled", "cover_google_books_timeout"),
    "geobib": ("cover_geobib_enabled", "cover_geobib_timeout"),
    "bnf": ("catalog_provider_bnf_enabled", "catalog_provider_bnf_timeout"),
}
_PROVIDER_HOSTS = {
    "amazon": {"images-na.ssl-images-amazon.com", "m.media-amazon.com"},
    "openlibrary": {"covers.openlibrary.org", "archive.org", "ia800000.us.archive.org"},
    "google_books": {"books.google.com", "books.googleusercontent.com"},
    "geobib": {"couverture.geobib.fr"},
    "bnf": {"openapi.bnf.fr"},
}
_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_MIN_IMAGE_BYTES = 128
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_IMAGE_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}


def snapshot_picker_settings(system_settings: Any | None) -> dict[str, Any]:
    """Copy per-school cover settings before provider I/O starts."""
    provider_settings = cover_service.snapshot_cover_source_settings(system_settings)
    from ..external.catalog.configuration import effective_provider_settings

    bnf_settings = effective_provider_settings(system_settings).get("bnf", {})
    provider_settings["catalog_provider_bnf_enabled"] = bnf_settings.get("enabled", True)
    provider_settings["catalog_provider_bnf_timeout"] = bnf_settings.get("timeout", 2)
    return provider_settings


def normalize_cover_isbn(identifier: str) -> str:
    value = (identifier or "").strip()
    if value.lower().startswith("issn:"):
        raise ValueError("Cover lookup requires an ISBN")
    if value.lower().startswith("isbn:"):
        value = value[5:]
    normalized = normalize_isbns([value])
    if not normalized:
        raise ValueError("A valid ISBN is required for cover lookup")
    return normalized[0]


def _provider_timeout(source: str, provider_settings: Mapping[str, Any]) -> float:
    return max(1, int(provider_settings.get(_PROVIDER_SETTINGS[source][1], 2)))


async def lookup_cover_previews(
    identifier: str,
    provider_settings: Mapping[str, Any],
    progress_callback: Callable[[dict], None] | None = None,
) -> CoverPickerPreviewResponse:
    """Query all enabled providers concurrently and report each as it completes."""
    isbn = normalize_cover_isbn(identifier)
    providers = create_cover_providers(provider_settings)

    async def lookup_one(source: str) -> CoverProviderPreview:
        enabled_key, _ = _PROVIDER_SETTINGS[source]
        if not provider_settings.get(enabled_key, True):
            return CoverProviderPreview(source=source, status="disabled")
        try:
            urls = await asyncio.wait_for(
                providers[source].lookup_cover(
                    isbn, timeout=_provider_timeout(source, provider_settings)
                ),
                timeout=_provider_timeout(source, provider_settings),
            )
        except asyncio.CancelledError:
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                logger.info("Cover provider %s lookup was rate limited", source)
                return CoverProviderPreview(source=source, status="rate_limited")
            logger.info("Cover provider %s lookup failed: %s", source, exc)
            return CoverProviderPreview(source=source, status="error")
        except Exception as exc:
            logger.info("Cover provider %s lookup failed: %s", source, exc)
            return CoverProviderPreview(source=source, status="error")
        if not urls:
            return CoverProviderPreview(source=source, status="not_found")
        return CoverProviderPreview(
            source=source,
            status="candidate",
            cover_url=urls[0],
            fallback_urls=urls[1:],
        )

    tasks = [asyncio.create_task(lookup_one(source)) for source in _PROVIDER_ORDER]
    completed: list[CoverProviderPreview] = []
    try:
        for task in asyncio.as_completed(tasks):
            result = await task
            completed.append(result)
            if progress_callback:
                event = result.model_dump(mode="json")
                event["identifier"] = isbn
                progress_callback(event)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    by_source = {result.source: result for result in completed}
    return CoverPickerPreviewResponse(
        identifier=isbn,
        providers=[by_source[source] for source in _PROVIDER_ORDER],
    )


def _allowed_hosts(source: str, isbn: str, provider_settings: Mapping[str, Any]) -> set[str]:
    if source == "custom_url":
        return {
            (urlsplit(url).hostname or "").lower()
            for url in cover_service.cover_url_candidates(source, isbn, provider_settings)
        }
    return _PROVIDER_HOSTS.get(source, set())


def _validate_fetch_url(url: str, source: str, allowed_hosts: set[str]) -> bool:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(
        (".localhost", ".local", ".internal", ".test", ".invalid")
    ):
        return False
    host_allowed = hostname in allowed_hosts or (
        source == "openlibrary" and hostname.endswith((".archive.org", ".us.archive.org"))
    )
    if not host_allowed:
        return False
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return True
    return address.is_global


async def _fetch_selected_image(
    url: str,
    source: str,
    isbn: str,
    provider_settings: Mapping[str, Any],
) -> tuple[bytes, str]:
    allowed_hosts = _allowed_hosts(source, isbn, provider_settings)
    if not _validate_fetch_url(url, source, allowed_hosts):
        raise ValueError("Selected cover URL is not valid for this provider")

    current_url = url
    timeout = _provider_timeout(source, provider_settings)
    headers = {"User-Agent": "BCD/1.0 (school library catalog; contact: bcd@ecole.fr)"}
    async with httpx.AsyncClient(
        timeout=timeout, headers=headers, follow_redirects=False
    ) as client:
        for _ in range(4):
            if not _validate_fetch_url(current_url, source, allowed_hosts):
                raise ValueError("Cover provider redirected to an unsupported host")
            try:
                async with client.stream("GET", current_url) as response:
                    if response.status_code in _REDIRECT_STATUSES:
                        location = response.headers.get("location")
                        if not location:
                            raise ValueError("Cover provider returned an invalid redirect")
                        current_url = urljoin(current_url, location)
                        continue
                    if response.status_code != 200:
                        raise ValueError("Selected cover is no longer available")
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                    extension = _IMAGE_EXTENSIONS.get(content_type)
                    if extension is None:
                        raise ValueError("Cover provider did not return a supported image")
                    chunks = []
                    byte_count = 0
                    async for chunk in response.aiter_bytes():
                        byte_count += len(chunk)
                        if byte_count > _MAX_IMAGE_BYTES:
                            raise ValueError("Cover image exceeds the maximum size")
                        chunks.append(chunk)
                    image = b"".join(chunks)
                    if len(image) < _MIN_IMAGE_BYTES:
                        raise ValueError("Cover image is empty or too small")
                    return image, extension
            except httpx.HTTPError as exc:
                raise ValueError("Could not download the selected cover") from exc
    raise ValueError("Cover provider redirected too many times")


def _write_cover(image: bytes, extension: str, record_id: int, source: str) -> Path:
    covers_dir = cover_service._get_covers_dir()
    covers_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(image).hexdigest()[:12]
    filename = f"{record_id}-{source}-{digest}-{uuid4().hex[:8]}.{extension}"
    destination = covers_dir / filename
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=covers_dir, prefix=".cover-", delete=False
        ) as temp_file:
            temporary = Path(temp_file.name)
            temp_file.write(image)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temporary, destination)
        return destination
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


async def save_selected_cover(
    record_id: int,
    record_isbn: str,
    selection: CoverSelection,
    provider_settings: Mapping[str, Any],
) -> Path:
    """Revalidate, fetch and store one explicitly selected provider image."""
    isbn = normalize_cover_isbn(record_isbn)
    selected_isbn = normalize_cover_isbn(selection.identifier)
    if isbn != selected_isbn:
        raise ValueError("The selected cover does not match the notice ISBN")

    source = selection.source.value
    enabled_key, _ = _PROVIDER_SETTINGS[source]
    if not provider_settings.get(enabled_key, True):
        raise ValueError("Selected cover provider is disabled")
    timeout = _provider_timeout(source, provider_settings)
    if source in {"custom_url", "amazon", "openlibrary", "geobib"}:
        valid = direct_provider_accepts_url(source, isbn, selection.cover_url, provider_settings)
    else:
        valid = await catalog_provider_accepts_url(
            source, isbn, selection.cover_url, timeout=timeout
        )
    if not valid:
        raise ValueError("Selected cover is no longer offered by its provider")

    image, extension = await _fetch_selected_image(
        selection.cover_url, source, isbn, provider_settings
    )
    return await asyncio.to_thread(_write_cover, image, extension, record_id, source)


async def save_selected_enrichment_cover(
    record_id: int,
    title: str,
    author_last_name: str,
    selection: NoticeEnrichmentCoverSelection,
    provider_settings: Mapping[str, Any],
) -> Path:
    """Revalidate and store a selected title/author cover with no ISBN identifier."""
    source = selection.source
    enabled_key, timeout_key = _PROVIDER_SETTINGS[source]
    if not provider_settings.get(enabled_key, True):
        raise ValueError("Selected cover provider is disabled")
    timeout = _provider_timeout(source, provider_settings)
    async with use_catalog_client(source) as client:
        candidates = await client.search_by_title_author(title, author_last_name, timeout=timeout)
    if not any(
        str(candidate.get("cover_url") or "") == selection.cover_url for candidate in candidates
    ):
        raise ValueError("Selected cover is no longer offered for this title and author")

    image, extension = await _fetch_selected_image(
        selection.cover_url, source, "", provider_settings
    )
    return await asyncio.to_thread(_write_cover, image, extension, record_id, source)
