"""Unit and async-contract tests for the Google Books provider."""

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from src.bcd_api.services._catalog_utils import normalize as _normalize
from src.bcd_api.services._catalog_utils import token_overlap as _token_overlap
from src.bcd_api.services.external.catalog.client import AsyncCatalogClient
from src.bcd_api.services.external.catalog.providers.google_books import (
    AsyncGoogleBooksClient,
    _extract_isbn,
    _parse_volume,
    _parse_year,
)
from tests.unit.services.isbn_fixtures import valid_isbn13


@pytest.fixture
def sample_volume():
    return {
        "volumeInfo": {
            "title": "Stuart Little",
            "subtitle": "Une souris dans la ville",
            "authors": ["E.B. White"],
            "publisher": "Ecole des loisirs",
            "publishedDate": "2000",
            "description": "<b>M. et Mme Little</b> attendaient un enfant.",
            "industryIdentifiers": [
                {"type": "ISBN_10", "identifier": "2211056466"},
                {"type": "ISBN_13", "identifier": "9782211056465"},
            ],
            "pageCount": 173,
            "categories": ["Juvenile Fiction"],
            "language": "fr",
            "imageLinks": {"thumbnail": "https://books.google.com/cover"},
        }
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Élémentaire", "elementaire"), ("L'Île mystérieuse !", "l ile mysterieuse")],
)
def test_shared_text_normalization(value, expected):
    assert _normalize(value) == expected


def test_token_overlap_and_parse_helpers():
    assert _token_overlap("Stuart Little", "Stuart Little") == 1.0
    assert _token_overlap("Harry Potter", "Stuart Little") == 0.0
    assert _parse_year("2003-05-12") == 2003
    assert _parse_year("unknown") is None
    assert (
        _extract_isbn(
            [
                {"type": "ISBN_10", "identifier": "2211056466"},
                {"type": "ISBN_13", "identifier": "9782211056465"},
            ]
        )
        == "9782211056465"
    )


def test_parse_volume_handles_missing_optional_fields():
    result = _parse_volume({"volumeInfo": {"title": "Minimal"}})

    assert result["title"] == "Minimal"
    assert "subtitle" not in result
    assert "authors" not in result
    assert "isbn" not in result
    assert "description" not in result


def test_parse_volume_normalizes_bibliographic_fields(sample_volume):
    result = _parse_volume(sample_volume)
    assert result["title"] == "Stuart Little"
    assert result["authors"] == ["White, E.B."]
    assert result["description"] == "M. et Mme Little attendaient un enfant."
    assert result["publication_year"] == 2000
    assert result["isbn"] == "9782211056465"
    assert result["cover_url"] == "https://books.google.com/cover"


def _google_response(request, data, status=200, headers=None):
    return httpx.Response(status, json=data, headers=headers, request=request)


@pytest.mark.asyncio
async def test_async_google_client_conforms_to_common_contract_and_searches_isbn(sample_volume):
    observed = {}

    async def handler(request):
        observed.update(request.url.params)
        return _google_response(request, {"totalItems": 1, "items": [sample_volume]})

    client = AsyncGoogleBooksClient(
        api_key="test-key", transport=httpx.MockTransport(handler), rate_limit=0
    )
    assert isinstance(client, AsyncCatalogClient)
    async with client:
        result = await client.search_by_isbn("978-2-211-05646-5")

    assert result["title"] == "Stuart Little"
    assert observed["q"] == "isbn:9782211056465"
    assert observed["maxResults"] == "1"
    assert observed["key"] == "test-key"
    assert client._client is None


@pytest.mark.asyncio
async def test_google_text_and_title_author_search_preserve_provider_behavior(sample_volume):
    observed = []

    async def handler(request):
        observed.append(dict(request.url.params))
        return _google_response(request, {"totalItems": 1, "items": [sample_volume]})

    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler), rate_limit=0, language="en"
    ) as client:
        text_results = await client.search_by_text("Le Petit Prince", limit=30, timeout=4)
        ranked = await client.search_by_title_author("Stuart Little", "White")

    assert len(text_results) == 1
    assert observed[0]["maxResults"] == "10"
    assert observed[0]["langRestrict"] == "en"
    assert ranked[0]["_confidence"] == "high"
    assert "intitle:Stuart Little" in observed[1]["q"]
    assert "inauthor:White" in observed[1]["q"]


@pytest.mark.asyncio
async def test_google_bulk_search_deduplicates_bounds_and_preserves_input_order(sample_volume):
    active = 0
    peak = 0

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.005)
        isbn = request.url.params["q"].removeprefix("isbn:")
        active -= 1
        volume = {
            "volumeInfo": {
                "title": isbn,
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": isbn}],
            }
        }
        return _google_response(request, {"totalItems": 1, "items": [volume]})

    first, second, third = (valid_isbn13(index) for index in range(3))
    formatted_second = f"{second[:3]}-{second[3:4]}-{second[4:8]}-{second[8:12]}-{second[12:]}"
    isbns = [first, formatted_second, first, third]
    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler), rate_limit=0, max_concurrency=2
    ) as client:
        results = await client.search_many(isbns, batch_size=3)

    assert [record["isbn"] for record in results] == [
        first,
        second,
        third,
    ]
    assert peak <= 2


@pytest.mark.asyncio
async def test_google_search_title_author_returns_empty_list_for_low_score():
    async def handler(request):
        return _google_response(
            request,
            {
                "totalItems": 1,
                "items": [
                    {
                        "volumeInfo": {
                            "title": "Stuart Little",
                            "authors": ["E.B. White"],
                            "industryIdentifiers": [
                                {"type": "ISBN_13", "identifier": "9782211056465"}
                            ],
                        }
                    }
                ],
            },
        )

    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler), rate_limit=0
    ) as client:
        assert await client.search_by_title_author("Les Misérables", "Hugo") == []


@pytest.mark.asyncio
async def test_google_search_title_author_empty_title_makes_no_request():
    calls = []

    async def handler(request):
        calls.append(request)
        return _google_response(request, {"totalItems": 0})

    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler), rate_limit=0
    ) as client:
        assert await client.search_by_title_author("", "White") == []
    assert calls == []


@pytest.mark.asyncio
async def test_google_search_works_without_api_key():
    observed = {}

    async def handler(request):
        observed.update(request.url.params)
        return _google_response(request, {"totalItems": 0})

    async with AsyncGoogleBooksClient(
        api_key=None, transport=httpx.MockTransport(handler), rate_limit=0
    ) as client:
        assert await client.search_by_isbn("9782211056465") is None
    assert "key" not in observed


@pytest.mark.asyncio
async def test_google_bulk_skips_invalid_values_and_accepts_prefixed_isbn(caplog):
    queries = []

    async def handler(request):
        query = request.url.params["q"]
        queries.append(query)
        isbn = query.removeprefix("isbn:")
        volume = {
            "volumeInfo": {
                "title": "Book",
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": isbn}],
            }
        }
        return _google_response(request, {"totalItems": 1, "items": [volume]})

    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler), rate_limit=0
    ) as client:
        results = await client.search_many(["isbn:978-2-211-05646-5", "123", "978bad"])

    assert len(results) == 1
    assert queries == ["isbn:9782211056465"]
    assert "Skipped 2 invalid ISBN" in caplog.text


@pytest.mark.asyncio
async def test_google_client_honors_http_date_retry_after():
    attempts = 0
    delays = []
    retry_at = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=2), usegmt=True)

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return _google_response(request, {}, status=503, headers={"Retry-After": retry_at})
        return _google_response(request, {"totalItems": 0})

    async def capture_sleep(delay):
        delays.append(delay)

    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=2,
        retry_max_delay=5,
        sleep=capture_sleep,
    ) as client:
        assert await client.search_by_isbn("9782211056465") is None

    assert attempts == 2
    assert len(delays) == 1
    assert 1.0 <= delays[0] <= 2.0


@pytest.mark.asyncio
async def test_search_many_cancellation_cancels_in_flight_requests():
    cancelled = asyncio.Event()
    started_count = 0
    both_started = asyncio.Event()

    async def handler(request):
        nonlocal started_count
        started_count += 1
        if started_count == 2:
            both_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    client = AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler), rate_limit=0, max_concurrency=2
    )
    async with client:
        operation = asyncio.create_task(
            client.search_many([valid_isbn13(0), valid_isbn13(1)], batch_size=2)
        )
        await asyncio.wait_for(both_started.wait(), timeout=1)
        operation.cancel()
        with pytest.raises(asyncio.CancelledError):
            await operation

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_google_client_retries_transient_status():
    attempts = 0

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return _google_response(request, {}, status=503, headers={"Retry-After": "0"})
        return _google_response(request, {"totalItems": 0})

    async with AsyncGoogleBooksClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=2,
        sleep=lambda _: _no_wait(),
    ) as client:
        assert await client.search_by_isbn("9782211056465") is None
    assert attempts == 2


async def _no_wait():
    return None
