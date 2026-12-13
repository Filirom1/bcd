"""Unit and async-contract tests for the SUDOC provider."""

import asyncio
from urllib.parse import parse_qs

import httpx
import pytest

from src.bcd_api.services.external.catalog.client import AsyncCatalogClient
from src.bcd_api.services.external.catalog.providers.sudoc.sru import (
    ISSN_PATTERN,
    AsyncSudocClient,
    _parse_pica_record,
    _parse_year,
    _pica_title,
)
from tests.unit.services.isbn_fixtures import valid_isbn13


def _pica_xml(fields: list[tuple[str, str, str]]) -> bytes:
    parts = ['<record xmlns="info:srw/schema/5/picaXML-v1.0">']
    for tag, code, value in fields:
        parts.append(
            f'<datafield tag="{tag}"><subfield code="{code}">{value}</subfield></datafield>'
        )
    parts.append("</record>")
    return "".join(parts).encode()


def _sru_response(records_xml: list[bytes], total: int | None = None) -> bytes:
    count = len(records_xml) if total is None else total
    records = "".join(
        "<srw:record><srw:recordData>" + record.decode() + "</srw:recordData></srw:record>"
        for record in records_xml
    )
    return f"""<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">
      <srw:numberOfRecords>{count}</srw:numberOfRecords><srw:records>{records}</srw:records>
    </srw:searchRetrieveResponse>""".encode()


SAMPLE_RECORD = _pica_xml(
    [
        ("021A", "a", "L' @imagerie du corps"),
        ("028A", "8", "Beaumont, Emilie"),
        ("033A", "n", "Fleurus"),
        ("011@", "a", "2005"),
        ("010@", "a", "fre"),
        ("004A", "A", "9782070649488"),
    ]
)


def test_sudoc_parser_rejects_notice_without_title():
    assert _parse_pica_record(_pica_xml([("033A", "n", "Fleurus")])) is None


def test_sudoc_parser_normalizes_iso3_language():
    parsed = _parse_pica_record(_pica_xml([("021A", "a", "Stuart Little"), ("010@", "a", "eng")]))
    assert parsed["language"] == "en"


def test_sudoc_parser_reads_isbn_from_pica_identifier_subfield():
    parsed = _parse_pica_record(
        _pica_xml([("021A", "a", "Foufours a peur du noir"), ("004A", "0", "2-211-05315-7")])
    )
    assert parsed["isbn"] == "9782211053150"


def test_sudoc_parser_maps_issn_to_periodical_and_series():
    parsed = _parse_pica_record(
        _pica_xml(
            [
                ("021A", "a", "J'aime lire"),
                ("005A", "0", "1147-3371"),
                ("036C", "a", "@Bibliothèque verte"),
            ]
        )
    )
    assert parsed["issn"] == "1147-3371"
    assert parsed["medium_type"] == "Périodique"
    assert parsed["collection"] == "Bibliothèque verte"


def test_sudoc_parsing_helpers_and_record():
    assert _pica_title("L' @imagerie du corps") == "L'imagerie du corps"
    assert _pica_title("@Le petit prince") == "Le petit prince"
    assert _parse_year("DL 2005") == 2005
    assert _parse_year(None) is None
    assert ISSN_PATTERN.fullmatch("0000-000X")
    assert not ISSN_PATTERN.fullmatch("9782215065340")

    parsed = _parse_pica_record(SAMPLE_RECORD)
    assert parsed["title"] == "L'imagerie du corps"
    assert parsed["authors"] == ["Beaumont, Emilie"]
    assert parsed["publisher"] == "Fleurus"
    assert parsed["publication_year"] == 2005
    assert parsed["language"] == "fr"
    assert parsed["isbn"] == "9782070649488"


def _sudoc_response(request, records=None, status=200, headers=None):
    content = _sru_response(records or [])
    return httpx.Response(status, content=content, headers=headers, request=request)


def _params(request):
    if request.method == "POST":
        return {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
    return dict(request.url.params)


@pytest.mark.asyncio
async def test_async_sudoc_client_conforms_and_searches_isbn():
    observed = {}

    async def handler(request):
        observed.update(_params(request))
        observed["method"] = request.method
        return _sudoc_response(request, [SAMPLE_RECORD])

    client = AsyncSudocClient(transport=httpx.MockTransport(handler), rate_limit=0)
    assert isinstance(client, AsyncCatalogClient)
    async with client:
        result = await client.search_by_isbn("978-2-07-064948-8")

    assert result["title"] == "L'imagerie du corps"
    assert result["source_name"] == "sudoc"
    assert observed["method"] == "GET"
    assert observed["query"] == (
        '(isb = "9782070649488" or isb = "2070649482")'
    )
    assert observed["maximumRecords"] == "1"
    assert client._client is None


@pytest.mark.asyncio
async def test_sudoc_issn_is_provider_specific_and_text_query_keeps_policy():
    observed = []

    async def handler(request):
        observed.append(_params(request))
        return _sudoc_response(request, [SAMPLE_RECORD])

    async with AsyncSudocClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        assert await client.search_by_issn("bad") is None
        periodical = await client.search_by_issn("1147-3371")
        candidates = await client.search_by_text("J'aime lire n° 228", limit=5)
        scored = await client.search_by_title_author("L'imagerie du corps", "Beaumont")

    assert periodical["source_name"] == "sudoc"
    assert observed[0]["query"] == 'isn = "1147-3371"'
    assert "n° 228" not in observed[1]["query"]
    assert observed[1]["maximumRecords"] == "5"
    assert candidates[0]["source_name"] == "sudoc"
    assert scored[0]["_confidence"] == "high"


@pytest.mark.asyncio
async def test_sudoc_bulk_search_deduplicates_and_respects_concurrency():
    active = 0
    peak = 0

    async def handler(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.005)
        active -= 1
        return _sudoc_response(request, [SAMPLE_RECORD])

    async with AsyncSudocClient(
        transport=httpx.MockTransport(handler), rate_limit=0, max_concurrency=2
    ) as client:
        first_isbn = valid_isbn13(0)
        formatted_first = (
            f"{first_isbn[:3]}-{first_isbn[3:4]}-{first_isbn[4:8]}-"
            f"{first_isbn[8:12]}-{first_isbn[12:]}"
        )
        results = await client.search_many(
            [first_isbn, formatted_first, valid_isbn13(1)], batch_size=2
        )

    assert len(results) == 2
    assert peak <= 2


@pytest.mark.asyncio
async def test_sudoc_title_search_returns_empty_list_for_low_score():
    unrelated = _pica_xml(
        [
            ("021A", "a", "Stuart Little"),
            ("028A", "8", "White, E.B."),
        ]
    )

    async def handler(request):
        return _sudoc_response(request, [unrelated])

    async with AsyncSudocClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        assert await client.search_by_title_author("Les Misérables", "Hugo") == []


@pytest.mark.asyncio
async def test_sudoc_retries_transient_http_error():
    attempts = 0

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, headers={"Retry-After": "0"}, request=request)
        return _sudoc_response(request, [SAMPLE_RECORD])

    async def no_wait(_delay):
        return None

    async with AsyncSudocClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=2,
        sleep=no_wait,
    ) as client:
        result = await client.search_by_isbn("9782070649488")

    assert result is not None
    assert attempts == 2
