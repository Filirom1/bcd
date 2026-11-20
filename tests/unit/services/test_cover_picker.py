"""Focused tests for asynchronous provider cover lookup and selection."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from src.bcd_api.schemas.cover_picker import CoverSelection
from src.bcd_api.schemas.notice_enrichment import NoticeEnrichmentCoverSelection
from src.bcd_api.services.catalog import cover_picker
from src.bcd_api.services.external.cover_providers import (
    AmazonCoverProvider,
    BnfCoverProvider,
    CustomURLCoverProvider,
    GeobibCoverProvider,
    GoogleBooksCoverProvider,
    OpenLibraryCoverProvider,
)

_VALID_ISBN = "9782070612758"
_PROVIDER_SETTINGS = {
    "cover_custom_url_enabled": True,
    "cover_custom_url_timeout": 2,
    "cover_image_url_pattern": "https://covers.example/{isbn}.jpg",
    "cover_amazon_enabled": True,
    "cover_amazon_timeout": 2,
    "cover_openlibrary_enabled": True,
    "cover_openlibrary_timeout": 2,
    "cover_google_books_enabled": True,
    "cover_google_books_timeout": 2,
    "cover_geobib_enabled": True,
    "cover_geobib_timeout": 2,
    "bnf_enabled": True,
    "bnf_timeout": 2,
}


@pytest.mark.parametrize(
    ("provider_type", "source", "expected"),
    [
        (CustomURLCoverProvider, "custom_url", "https://covers.example/9782070612758.jpg"),
        (
            AmazonCoverProvider,
            "amazon",
            "https://images-na.ssl-images-amazon.com/images/P/2070612759.01.LZZZZZZZ.jpg",
        ),
        (
            OpenLibraryCoverProvider,
            "openlibrary",
            "https://covers.openlibrary.org/b/isbn/9782070612758-M.jpg?default=false",
        ),
        (GeobibCoverProvider, "geobib", "https://couverture.geobib.fr/api/v1/9782070612758/medium"),
    ],
)
@pytest.mark.asyncio
async def test_direct_provider_uses_existing_cover_url_construction(
    provider_type, source, expected
):
    provider = provider_type(_PROVIDER_SETTINGS)

    urls = await provider.lookup_cover(_VALID_ISBN, timeout=1)

    assert provider.source == source
    assert urls[0] == expected


@pytest.mark.parametrize(
    ("provider_type", "source"),
    [(GoogleBooksCoverProvider, "google_books"), (BnfCoverProvider, "bnf")],
)
@pytest.mark.asyncio
async def test_catalog_cover_adapters_delegate_to_existing_notice_cover_interface(
    monkeypatch, provider_type, source
):
    expected_url = f"https://{source}.example/cover.jpg"
    seen = {}

    class FakeClient:
        async def find_covers(self, isbn, *, timeout):
            seen.update(isbn=isbn, timeout=timeout)
            return [expected_url]

    class FakeContext:
        async def __aenter__(self):
            return FakeClient()

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(
        "src.bcd_api.services.external.cover_providers.use_catalog_client",
        lambda actual_source: FakeContext() if actual_source == source else None,
    )
    provider = provider_type()

    result = await provider.lookup_cover(_VALID_ISBN, timeout=3)

    assert result == [expected_url]
    assert seen == {"isbn": _VALID_ISBN, "timeout": 3}


@pytest.mark.asyncio
async def test_lookup_runs_all_providers_concurrently_and_reports_progress(monkeypatch):
    delays = {"bnf": 0.001, "google_books": 0.01, "amazon": 0.02}
    active = 0
    peak_active = 0

    class FakeProvider:
        def __init__(self, source):
            self.source = source

        async def lookup_cover(self, isbn, *, timeout):
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            try:
                await asyncio.sleep(delays.get(self.source, 0.015))
                return [f"https://covers.example/{self.source}.jpg"] if self.source != "bnf" else []
            finally:
                active -= 1

    providers = {source: FakeProvider(source) for source in cover_picker._PROVIDER_ORDER}
    monkeypatch.setattr(cover_picker, "create_cover_providers", lambda _settings: providers)
    progress = []

    result = await cover_picker.lookup_cover_previews(
        _VALID_ISBN, _PROVIDER_SETTINGS, progress.append
    )

    assert peak_active == len(cover_picker._PROVIDER_ORDER)
    assert [provider.source for provider in result.providers] == list(cover_picker._PROVIDER_ORDER)
    assert result.providers[-1].status == "not_found"  # BnF returns no cover
    assert progress[0]["source"] == "bnf"
    assert progress[0]["status"] == "not_found"
    assert progress[0]["identifier"] == _VALID_ISBN
    assert len(progress) == len(cover_picker._PROVIDER_ORDER)


@pytest.mark.asyncio
async def test_lookup_marks_disabled_provider_without_calling_it(monkeypatch):
    class FakeProvider:
        def __init__(self, source):
            self.source = source

        async def lookup_cover(self, *_args, **_kwargs):
            if self.source == "amazon":
                pytest.fail("disabled provider must not be called")
            return []

    providers = {source: FakeProvider(source) for source in cover_picker._PROVIDER_ORDER}
    monkeypatch.setattr(cover_picker, "create_cover_providers", lambda _settings: providers)
    settings = {**_PROVIDER_SETTINGS, "cover_amazon_enabled": False}

    result = await cover_picker.lookup_cover_previews(_VALID_ISBN, settings)

    amazon = next(provider for provider in result.providers if provider.source == "amazon")
    assert amazon.status == "disabled"


@pytest.mark.asyncio
async def test_lookup_distinguishes_google_books_quota_from_no_cover(monkeypatch):
    request = httpx.Request("GET", "https://www.googleapis.com/books/v1/volumes")
    response = httpx.Response(429, request=request)
    rate_limited = httpx.HTTPStatusError(
        "Google Books quota exceeded", request=request, response=response
    )

    class FakeProvider:
        def __init__(self, source):
            self.source = source

        async def lookup_cover(self, *_args, **_kwargs):
            if self.source == "google_books":
                raise rate_limited
            return []

    providers = {source: FakeProvider(source) for source in cover_picker._PROVIDER_ORDER}
    monkeypatch.setattr(cover_picker, "create_cover_providers", lambda _settings: providers)
    progress = []

    result = await cover_picker.lookup_cover_previews(
        _VALID_ISBN, _PROVIDER_SETTINGS, progress.append
    )

    google = next(provider for provider in result.providers if provider.source == "google_books")
    amazon = next(provider for provider in result.providers if provider.source == "amazon")
    assert google.status == "rate_limited"
    assert amazon.status == "not_found"
    assert (
        next(event for event in progress if event["source"] == "google_books")["status"]
        == "rate_limited"
    )


def test_normalize_cover_isbn_rejects_issn_and_bad_values():
    assert cover_picker.normalize_cover_isbn(f"isbn:{_VALID_ISBN}") == _VALID_ISBN
    with pytest.raises(ValueError, match="requires an ISBN"):
        cover_picker.normalize_cover_isbn("issn:1163-7706")
    with pytest.raises(ValueError, match="valid ISBN"):
        cover_picker.normalize_cover_isbn("not-an-isbn")


@pytest.mark.asyncio
async def test_save_selected_cover_revalidates_identifier_and_provider_url(monkeypatch, tmp_path):
    selection = CoverSelection(
        source="geobib",
        identifier=_VALID_ISBN,
        cover_url="https://couverture.geobib.fr/api/v1/9782070612758/medium",
    )
    expected_file = tmp_path / "cover.jpg"
    fetch = AsyncMock(return_value=(b"image-bytes", "jpg"))

    def write(*_args):
        return expected_file

    monkeypatch.setattr(cover_picker, "_fetch_selected_image", fetch)
    monkeypatch.setattr(cover_picker, "_write_cover", write)

    saved = await cover_picker.save_selected_cover(42, _VALID_ISBN, selection, _PROVIDER_SETTINGS)

    assert saved == expected_file
    fetch.assert_awaited_once_with(selection.cover_url, "geobib", _VALID_ISBN, _PROVIDER_SETTINGS)


@pytest.mark.asyncio
async def test_title_author_cover_is_revalidated_before_safe_local_download(monkeypatch, tmp_path):
    cover_url = "http://books.google.com/books/content?id=volume"
    selection = NoticeEnrichmentCoverSelection(
        source="google_books",
        identifier_type="title_author",
        cover_url=cover_url,
    )
    seen = {}

    class FakeClient:
        async def search_by_title_author(self, title, author, *, timeout):
            seen.update(title=title, author=author, timeout=timeout)
            return [{"cover_url": cover_url}]

    class FakeContext:
        async def __aenter__(self):
            return FakeClient()

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(cover_picker, "use_catalog_client", lambda _source: FakeContext())
    fetch = AsyncMock(return_value=(b"image-bytes", "jpg"))
    expected_file = tmp_path / "cover.jpg"
    monkeypatch.setattr(cover_picker, "_fetch_selected_image", fetch)
    monkeypatch.setattr(cover_picker, "_write_cover", lambda *_args: expected_file)

    saved = await cover_picker.save_selected_enrichment_cover(
        42, "Barbe-Bleue", "Perrault", selection, _PROVIDER_SETTINGS
    )

    assert saved == expected_file
    assert seen == {"title": "Barbe-Bleue", "author": "Perrault", "timeout": 2}
    fetch.assert_awaited_once_with(cover_url, "google_books", "", _PROVIDER_SETTINGS)


@pytest.mark.asyncio
async def test_save_selected_cover_rejects_another_isbn_before_fetch(monkeypatch):
    selection = CoverSelection(
        source="geobib",
        identifier="9782070612758",
        cover_url="https://couverture.geobib.fr/api/v1/9782070612758/medium",
    )
    fetch = AsyncMock()
    monkeypatch.setattr(cover_picker, "_fetch_selected_image", fetch)

    with pytest.raises(ValueError, match="does not match"):
        await cover_picker.save_selected_cover(42, "9782211056465", selection, _PROVIDER_SETTINGS)

    fetch.assert_not_awaited()


def test_custom_url_provider_requires_exact_configured_url():
    provider = CustomURLCoverProvider(_PROVIDER_SETTINGS)
    allowed = provider.selection_urls(_VALID_ISBN)

    assert allowed == ["https://covers.example/9782070612758.jpg"]
    assert "https://evil.example/image.jpg" not in allowed


@pytest.mark.asyncio
async def test_selected_image_download_accepts_supported_image_content(monkeypatch):
    body = b"cover" * 40
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=body)
    )
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        cover_picker.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )

    image, extension = await cover_picker._fetch_selected_image(
        "https://couverture.geobib.fr/api/v1/9782070612758/medium",
        "geobib",
        _VALID_ISBN,
        _PROVIDER_SETTINGS,
    )

    assert image == body
    assert extension == "jpg"


@pytest.mark.asyncio
async def test_selected_image_download_blocks_redirect_to_private_host(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1/private-image"},
        )

    transport = httpx.MockTransport(respond)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        cover_picker.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )

    with pytest.raises(ValueError, match="redirected to an unsupported host"):
        await cover_picker._fetch_selected_image(
            "https://couverture.geobib.fr/api/v1/9782070612758/medium",
            "geobib",
            _VALID_ISBN,
            _PROVIDER_SETTINGS,
        )

    assert len(requests) == 1


def test_selected_cover_files_are_unique_for_the_same_record_and_image(monkeypatch, tmp_path):
    monkeypatch.setattr(cover_picker.cover_service, "_get_covers_dir", lambda: tmp_path)

    first = cover_picker._write_cover(b"same image", "jpg", 42, "bnf")
    second = cover_picker._write_cover(b"same image", "jpg", 42, "bnf")

    assert first != second
    assert first.read_bytes() == second.read_bytes() == b"same image"
