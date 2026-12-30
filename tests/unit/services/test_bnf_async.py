"""Tests for reusable asynchronous BnF SRU retrieval."""

import asyncio
import threading
from urllib.parse import parse_qs

import httpx
import pytest
from marc_records import isbn_search_forms

from src.bcd_api.services.external.catalog import registry as catalog_clients
from src.bcd_api.services.external.catalog.providers.bnf import sru as bnf_module
from src.bcd_api.services.external.catalog.providers.bnf.sru import (
    AsyncBNFClient,
    BNFResponseError,
    BNFTransientError,
)
from tests.unit.services.isbn_fixtures import valid_isbn13

SRW_NS = "http://www.loc.gov/zing/srw/"
MXC_NS = "info:lc/xmlns/marcxchange-v2"


def _response(records, total=None):
    record_xml = "".join(
        f"""<srw:record><srw:recordData><mxc:record>
        <mxc:datafield tag="010"><mxc:subfield code="a">{isbn}</mxc:subfield></mxc:datafield>
        <mxc:datafield tag="200"><mxc:subfield code="a">{title}</mxc:subfield></mxc:datafield>
        </mxc:record></srw:recordData></srw:record>"""
        for isbn, title in records
    )
    total = len(records) if total is None else total
    return f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}" xmlns:mxc="{MXC_NS}">
      <srw:numberOfRecords>{total}</srw:numberOfRecords>
      <srw:records>{record_xml}</srw:records>
    </srw:searchRetrieveResponse>""".encode()


def _success(request, records, total=None):
    return httpx.Response(200, content=_response(records, total), request=request)


def _params(request):
    if request.method == "POST":
        return {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
    return dict(request.url.params)


@pytest.mark.asyncio
async def test_bulk_search_batches_deduplicates_and_paginates():
    isbn_a = "9782800687346"
    isbn_b = "9782211056465"
    isbn_c = "9782070612758"
    calls = []

    async def handler(request):
        params = _params(request)
        calls.append((params["query"], int(params["startRecord"])))
        requested = set(params["query"].split('"')[1].split())
        start = int(params["startRecord"]) - 1
        size = int(params["maximumRecords"])
        matches = [
            (isbn, f"Notice {isbn}")
            for isbn in (isbn_a, isbn_b, isbn_c)
            if requested.intersection(isbn_search_forms(isbn))
        ]
        return _success(request, matches[start : start + size], total=len(matches))

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        batch_size=2,
        page_size=1,
    ) as client:
        opened_client = client._sru._client
        results = await client.search_many(["978-2-8006-8734-6", isbn_a, isbn_b, isbn_c])
        assert client._sru._client is opened_client

    assert [record["isbn"] for record in results] == [isbn_a, isbn_b, isbn_c]
    query_ab = " ".join(isbn_search_forms(isbn_a) + isbn_search_forms(isbn_b))
    query_c = " ".join(isbn_search_forms(isbn_c))
    assert set(calls) == {
        (f'bib.isbn any "{query_ab}"', 1),
        (f'bib.isbn any "{query_ab}"', 2),
        (f'bib.isbn any "{query_c}"', 1),
    }
    assert client._sru._client is None


@pytest.mark.asyncio
async def test_single_isbn_search_requests_one_sru_record(caplog):
    observed = {}
    caplog.set_level("INFO", logger="src.bcd_api.services.external.catalog.providers.bnf.sru")

    async def handler(request):
        observed.update(_params(request))
        observed["method"] = request.method
        return _success(request, [("2800687347", "First match")], total=9)

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        result = await client.search_by_isbn("isbn:978-2-8006-8734-6")

    assert result["title"] == "First match"
    assert result["catalog_protocol"] == "sru"
    assert "BnF SRU search started" in caplog.text
    assert observed["method"] == "GET"
    assert observed["query"] == 'bib.isbn any "9782800687346 2800687347"'
    assert observed["maximumRecords"] == "1"
    assert observed["startRecord"] == "1"


@pytest.mark.asyncio
async def test_sru_bnf_parser_preserves_binding_ark_and_cover_metadata():
    ark = "ark:/12148/cb44216916w"
    body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}"
        xmlns:mxc="{MXC_NS}">
      <srw:numberOfRecords>1</srw:numberOfRecords><srw:records><srw:record>
      <srw:recordData><mxc:record>
        <mxc:controlfield tag="003">{ark}</mxc:controlfield>
        <mxc:datafield tag="010"><mxc:subfield code="a">9782800687346</mxc:subfield>
          <mxc:subfield code="b">rel.</mxc:subfield></mxc:datafield>
        <mxc:datafield tag="200"><mxc:subfield code="a">Notice BnF</mxc:subfield></mxc:datafield>
        <mxc:datafield tag="856" ind1=" " ind2="2">
          <mxc:subfield code="u">67285</mxc:subfield>
          <mxc:subfield code="b">Première de couverture</mxc:subfield>
        </mxc:datafield>
      </mxc:record></srw:recordData></srw:record></srw:records>
    </srw:searchRetrieveResponse>""".encode()

    async def handler(request):
        return httpx.Response(200, content=body, request=request)

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        result = await client.search_by_isbn("9782800687346")

    assert result["binding_type"] == "hardcover"
    assert result["ark"] == ark
    assert result["cover_url"].endswith("idArk=ark%3A%2F12148%2Fcb44216916w&couverture=1")


@pytest.mark.asyncio
async def test_single_isbn_invalid_input_returns_none_without_request(caplog):
    calls = []

    async def handler(request):
        calls.append(request)
        return _success(request, [])

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        assert await client.search_by_isbn("123") is None

    assert not calls
    assert "Invalid ISBN" in caplog.text


@pytest.mark.asyncio
async def test_single_isbn_parses_sru_page_on_event_loop(monkeypatch):
    caller_thread = threading.current_thread()
    parser_threads = []
    original_parser = bnf_module._parse_bnf_unimarc_record_xml

    def tracked_parser(content, **options):
        parser_threads.append(threading.current_thread())
        return original_parser(content, **options)

    monkeypatch.setattr(bnf_module, "_parse_bnf_unimarc_record_xml", tracked_parser)

    async def handler(request):
        return _success(request, [("9782800687346", "Parsed in worker")])

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        result = await client.search_by_isbn("9782800687346")

    assert result["title"] == "Parsed in worker"
    assert parser_threads and all(thread is caller_thread for thread in parser_threads)


@pytest.mark.asyncio
async def test_single_isbn_does_not_paginate_after_an_unparseable_record():
    calls = []
    body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
      <srw:numberOfRecords>9</srw:numberOfRecords><srw:records><srw:record>
      <srw:recordData><srw:diagnostics><srw:diagnostic>
        <srw:uri>info:srw/diagnostic/1/65</srw:uri>
      </srw:diagnostic></srw:diagnostics></srw:recordData>
      </srw:record></srw:records></srw:searchRetrieveResponse>""".encode()

    async def handler(request):
        calls.append(_params(request)["startRecord"])
        return httpx.Response(200, content=body, request=request)

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        assert await client.search_by_isbn("9782800687346") is None

    assert calls == ["1"]


@pytest.mark.asyncio
async def test_title_author_search_combines_bnf_title_and_author_criteria():
    observed = {}

    async def handler(request):
        observed.update(_params(request))
        return _success(request, [("9782800687346", "Le Petit Prince")])

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        results = await client.search_by_title_author("Le Petit Prince", "Saint-Exupéry")
        assert await client.search_by_title_author("Le Petit Prince", "") == []

    assert len(results) == 1
    assert observed["query"] == (
        '(bib.title all "Le Petit Prince") and ' '(bib.author all "Saint-Exupéry")'
    )


@pytest.mark.asyncio
async def test_title_author_query_quotes_cql_literals():
    observed = {}

    async def handler(request):
        observed.update(_params(request))
        return _success(request, [])

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        await client.search_by_title_author('Book*?^ " title', r"Doe\\^?*")

    assert observed["query"] == (
        '(bib.title all "Book*?^ \\" title") and ' '(bib.author all "Doe\\\\\\\\^?*")'
    )


@pytest.mark.asyncio
async def test_text_search_continues_past_titleless_records():
    calls = []

    async def handler(request):
        start = int(_params(request)["startRecord"])
        calls.append(start)
        title = "" if start == 1 else "Usable title"
        return _success(request, [(valid_isbn13(start), title)], total=2)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler), rate_limit=0, page_size=1
    ) as client:
        results = await client.search_by_text("query", limit=1)

    assert [item["title"] for item in results] == ["Usable title"]
    assert calls == [1, 2]


@pytest.mark.asyncio
async def test_bulk_search_skips_and_counts_invalid_isbns(caplog):
    calls = []

    async def handler(request):
        calls.append(_params(request)["query"])
        requested = set(_params(request)["query"].split('"')[1].split())
        matches = [
            (isbn, "Valid")
            for isbn in ("9782800687346",)
            if requested.intersection(isbn_search_forms(isbn))
        ]
        return _success(request, matches)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler), rate_limit=0, batch_size=10
    ) as client:
        results = await client.search_many(["isbn:978-2-8006-8734-6", "123", "9782070612758x"])

    assert len(results) == 1
    assert calls == ['bib.isbn any "9782800687346 2800687347"']
    assert "Skipped 2 invalid ISBN" in caplog.text


@pytest.mark.asyncio
async def test_search_by_isbn_returns_none_when_sru_has_no_match():
    async def handler(request):
        return _success(request, [], total=0)

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        assert await client.search_by_isbn("9782800687346") is None


@pytest.mark.asyncio
async def test_retries_transient_http_error_and_honors_retry_after():
    attempts = 0
    delays = []

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                503,
                headers={"Retry-After": "0.25"},
                request=request,
            )
        return _success(request, [("9782800687346", "Test")])

    async def fake_sleep(delay):
        delays.append(delay)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=2,
        sleep=fake_sleep,
    ) as client:
        result = await client.search_by_isbn("9782800687346")

    assert result["title"] == "Test"
    assert attempts == 2
    assert delays == [0.25]


@pytest.mark.asyncio
async def test_retries_transport_error_then_returns_notice():
    attempts = 0
    delays = []

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.RemoteProtocolError("connection closed", request=request)
        return _success(request, [("9782800687346", "Recovered")])

    async def fake_sleep(delay):
        delays.append(delay)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=2,
        sleep=fake_sleep,
    ) as client:
        result = await client.search_by_isbn("9782800687346")

    assert result["title"] == "Recovered"
    assert attempts == 2
    assert len(delays) == 1
    assert delays[0] > 0


@pytest.mark.asyncio
async def test_retries_temporary_sru_diagnostic_then_returns_notice():
    attempts = 0
    delays = []

    async def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
              <srw:diagnostics><srw:diagnostic>
                <srw:uri>info:srw/diagnostic/1/2</srw:uri>
                <srw:message>Service temporarily unavailable</srw:message>
              </srw:diagnostic></srw:diagnostics>
            </srw:searchRetrieveResponse>""".encode()
            return httpx.Response(200, content=body, request=request)
        return _success(request, [("9782800687346", "Available")])

    async def fake_sleep(delay):
        delays.append(delay)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=2,
        sleep=fake_sleep,
    ) as client:
        result = await client.search_by_isbn("9782800687346")

    assert result["title"] == "Available"
    assert attempts == 2
    assert len(delays) == 1
    assert delays[0] > 0


@pytest.mark.asyncio
async def test_nontransient_sru_diagnostic_is_not_retried():
    attempts = 0

    async def handler(request):
        nonlocal attempts
        attempts += 1
        body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
          <srw:diagnostics><srw:diagnostic>
            <srw:uri>info:srw/diagnostic/1/6</srw:uri>
            <srw:message>Unsupported query</srw:message>
          </srw:diagnostic></srw:diagnostics>
        </srw:searchRetrieveResponse>""".encode()
        return httpx.Response(200, content=body, request=request)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler), rate_limit=0, max_attempts=4
    ) as client:
        with pytest.raises(BNFResponseError, match="Unsupported query"):
            await client.search_by_isbn("9782800687346")

    assert attempts == 1


@pytest.mark.asyncio
async def test_temporary_sru_diagnostic_raises_after_bounded_attempts():
    attempts = 0

    async def handler(request):
        nonlocal attempts
        attempts += 1
        body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
          <srw:diagnostics><srw:diagnostic>
            <srw:uri>info:srw/diagnostic/1/2</srw:uri>
          </srw:diagnostic></srw:diagnostics>
        </srw:searchRetrieveResponse>""".encode()
        return httpx.Response(200, content=body, request=request)

    async def no_wait(_delay):
        return None

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_attempts=3,
        sleep=no_wait,
    ) as client:
        with pytest.raises(BNFTransientError):
            await client.search_by_isbn("9782800687346")

    assert attempts == 3


@pytest.mark.asyncio
async def test_bulk_search_bounds_concurrent_requests():
    active = 0
    peak_active = 0

    async def handler(request):
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        await asyncio.sleep(0.01)
        requested = _params(request)["query"].split('"')[1]
        active -= 1
        return _success(request, [(requested, "Concurrent notice")])

    isbns = [valid_isbn13(digit) for digit in range(6)]
    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=0,
        max_concurrency=2,
        batch_size=1,
    ) as client:
        results = await client.search_many(isbns)

    assert len(results) == len(isbns)
    assert peak_active == 2


@pytest.mark.asyncio
async def test_rate_limit_spaces_requests():
    request_times = []

    async def handler(request):
        request_times.append(asyncio.get_running_loop().time())
        return _success(request, [(_params(request)["query"].split('"')[1], "Throttled")])

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler),
        rate_limit=20,
        batch_size=1,
        max_concurrency=2,
    ) as client:
        await client.search_many([valid_isbn13(digit) for digit in range(3)])

    assert len(request_times) == 3
    assert all(later - earlier >= 0.04 for earlier, later in zip(request_times, request_times[1:]))


@pytest.mark.asyncio
async def test_shared_provider_registry_reuses_interactive_and_bulk_clients(monkeypatch):
    await catalog_clients.close_shared_clients()
    from src.bcd_api.services.external.catalog.configuration import default_catalog_endpoints

    monkeypatch.setattr(
        catalog_clients, "_configured_catalog_endpoints", default_catalog_endpoints()
    )
    monkeypatch.setattr(catalog_clients, "_active_catalog_endpoints", None)
    instances = []

    class FakeClient:
        max_concurrency = 1

        def __init__(self, source):
            self.source = source
            self.closed = False
            instances.append(self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.closed = True

        async def search_by_isbn(self, isbn, *, timeout=None):
            return {"isbn": isbn, "source": self.source, "timeout": timeout}

        async def search_by_text(self, query, *, limit=10, timeout=None):
            return [{"title": query, "source": self.source}]

        async def search_many(self, isbns, *, batch_size=None, timeout=None):
            return []

        async def iter_many(self, isbns, *, batch_size=None, timeout=None):
            if False:
                yield {}

    monkeypatch.setattr(catalog_clients, "create_catalog_client", lambda source: FakeClient(source))
    await catalog_clients.start_shared_clients()
    try:
        assert catalog_clients._active_bnf_protocol == "z3950-intermarc"
        async with catalog_clients.use_catalog_client("bnf") as client:
            assert await client.search_by_isbn("9782800687346", timeout=3) == {
                "isbn": "9782800687346",
                "source": "bnf",
                "timeout": 5.0,
            }
        async with catalog_clients.use_bulk_catalog_client("bnf") as bulk_client:
            first_bulk_client = bulk_client
            assert await bulk_client.search_many(["9782800687346"]) == []
        async with catalog_clients.use_bulk_catalog_client("bnf") as bulk_client:
            assert bulk_client is first_bulk_client
        with pytest.raises(ValueError, match="do not accept per-job client options"):
            async with catalog_clients.use_bulk_catalog_client("bnf", timeout=5):
                pass
        assert len(instances) == 2 * len(catalog_clients.catalog_provider_map())
        assert instances[0] is not instances[1]
        assert all(not client.closed for client in instances)
    finally:
        await catalog_clients.close_shared_clients()

    assert all(client.closed for client in instances)


@pytest.mark.asyncio
async def test_record_level_substitute_diagnostic_is_not_a_page_error():
    body = f"""<srw:searchRetrieveResponse xmlns:srw="{SRW_NS}">
      <srw:numberOfRecords>1</srw:numberOfRecords><srw:records><srw:record>
      <srw:recordData><srw:diagnostics><srw:diagnostic>
      <srw:uri>info:srw/diagnostic/1/65</srw:uri>
      </srw:diagnostic></srw:diagnostics></srw:recordData></srw:record></srw:records>
    </srw:searchRetrieveResponse>""".encode()

    async def handler(request):
        return httpx.Response(200, content=body, request=request)

    async with AsyncBNFClient(transport=httpx.MockTransport(handler), rate_limit=0) as client:
        assert await client.search_by_isbn("9782800687346") is None


@pytest.mark.asyncio
async def test_iter_query_records_stops_at_configured_page_limit():
    async def handler(request):
        page = int(_params(request)["startRecord"])
        return _success(request, [(valid_isbn13(page), "page")], total=3)

    async with AsyncBNFClient(
        transport=httpx.MockTransport(handler), rate_limit=0, page_size=1, max_pages=2
    ) as client:
        with pytest.raises(BNFResponseError, match="safety limit of 2 pages"):
            await client._query_records("wide query")


@pytest.mark.asyncio
async def test_bulk_operations_require_a_dedicated_client(monkeypatch):
    class FakeClient:
        max_concurrency = 2
        closed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.closed = True

        async def search_by_isbn(self, isbn, *, timeout=None):
            return {"isbn": isbn}

        async def search_many(self, isbns, *, batch_size=None, timeout=None):
            return list(isbns)

        def iter_many(self, isbns, *, batch_size=None, timeout=None):
            async def iterate():
                for isbn in isbns:
                    yield {"isbn": isbn}

            return iterate()

    shared = FakeClient()
    dedicated = FakeClient()
    monkeypatch.setitem(catalog_clients._shared_clients, "bnf", shared)
    monkeypatch.setattr(
        catalog_clients, "create_catalog_client", lambda _source, **_options: dedicated
    )

    async with catalog_clients.use_catalog_client("bnf") as client:
        assert await client.search_by_isbn("9782800687346") == {"isbn": "9782800687346"}
        with pytest.raises(RuntimeError, match="Bulk catalog work requires"):
            client.search_many(["9782800687346"])

    async with catalog_clients.use_bulk_catalog_client("bnf", batch_size=100) as client:
        assert isinstance(client, catalog_clients._FailoverCatalogClient)
        assert client._primary is dedicated
        assert await client.search_many(["9782800687346"], batch_size=100) == ["9782800687346"]

    assert not shared.closed
    assert dedicated.closed


@pytest.mark.asyncio
async def test_use_catalog_client_creates_temporary_client_outside_lifespan(monkeypatch):
    await catalog_clients.close_shared_clients()
    instances = []

    class TemporaryClient:
        max_concurrency = 2

        async def __aenter__(self):
            instances.append(self)
            return self

        async def __aexit__(self, *_args):
            self.closed = True

        async def search_by_isbn(self, _isbn, *, timeout=None):
            return {"title": "Temporary"}

    monkeypatch.setattr(catalog_clients, "create_catalog_client", lambda _source: TemporaryClient())
    async with catalog_clients.use_catalog_client("bnf") as client:
        assert await client.search_by_isbn("9782800687346") == {"title": "Temporary"}
        assert not getattr(client, "closed", False)

    assert client.closed


@pytest.mark.asyncio
async def test_client_requires_explicit_context_lifecycle():
    client = AsyncBNFClient(rate_limit=0)
    with pytest.raises(RuntimeError, match="async with"):
        await client.search_by_isbn("9782800687346")
