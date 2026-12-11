import asyncio

import pytest

from src.bcd_api.core.config import settings
from src.bcd_api.services.external import catalog_clients
from src.bcd_api.services.external.bnf_z3950 import (
    AsyncBNFIntermarcClient,
    BNFZ3950Error,
)
from src.bcd_api.services.external.catalog_clients import create_catalog_client


def test_bnf_catalog_defaults_to_z3950_intermarc():
    assert settings.bnf_catalog_protocol == "z3950-intermarc"
    assert isinstance(create_catalog_client("bnf"), AsyncBNFIntermarcClient)


@pytest.mark.parametrize("source", ["bnf", "google_books", "sudoc"])
def test_catalog_clients_use_single_primary_attempt(source):
    client = create_catalog_client(source)

    assert client.max_attempts == 1


@pytest.mark.asyncio
async def test_shared_clients_connect_lazily_and_fall_back_after_retryable_failure(monkeypatch):
    await catalog_clients.close_shared_clients()
    monkeypatch.setattr(settings, "bnf_catalog_protocol", "z3950-intermarc")
    clients = []

    class FakeClient:
        def __init__(self, source, protocol):
            self.source = source
            self.protocol = protocol
            self.closed = False
            self.search_calls = 0
            clients.append(self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.closed = True

        async def search_by_text(self, *_args, **_kwargs):
            self.search_calls += 1
            if self.source == "bnf" and self.protocol == "z3950-intermarc":
                raise BNFZ3950Error("connection unavailable", retryable=True)
            return [{"title": "SRU result"}]

    def create_client(source):
        protocol = catalog_clients._active_bnf_protocol or settings.bnf_catalog_protocol
        return FakeClient(source, protocol)

    monkeypatch.setattr(catalog_clients, "create_catalog_client", create_client)
    monkeypatch.setattr(
        catalog_clients,
        "_create_sru_bnf_client",
        lambda: FakeClient("bnf", "sru"),
    )
    await catalog_clients.start_shared_clients()
    try:
        primary_clients = [
            client
            for client in clients
            if client.source == "bnf" and client.protocol == "z3950-intermarc"
        ]
        assert len(primary_clients) == 2
        assert all(client.search_calls == 0 for client in primary_clients)
        assert catalog_clients._active_bnf_protocol == "z3950-intermarc"

        async with catalog_clients.use_catalog_client("bnf") as client:
            assert await client.search_by_text("query") == [{"title": "SRU result"}]

        fallback_clients = [
            client for client in clients if client.source == "bnf" and client.protocol == "sru"
        ]
        assert len(fallback_clients) == 1
        assert fallback_clients[0].search_calls == 1
    finally:
        await catalog_clients.close_shared_clients()

    assert all(client.closed for client in clients)
    assert catalog_clients._active_bnf_protocol is None


@pytest.mark.asyncio
async def test_failover_does_not_use_sru_for_empty_or_nonretryable_results(monkeypatch):
    class FakePrimary:
        async def search_by_text(self, query, *, limit=10, timeout=None):
            if query == "empty":
                return []
            raise BNFZ3950Error("invalid Z39.50 query", retryable=False)

    def unexpected_fallback():
        raise AssertionError("SRU fallback should not be opened")

    monkeypatch.setattr(catalog_clients, "_create_sru_bnf_client", unexpected_fallback)
    client = catalog_clients._FailoverCatalogClient(FakePrimary())

    assert await client.search_by_text("empty") == []
    with pytest.raises(BNFZ3950Error, match="invalid Z39.50 query"):
        await client.search_by_text("invalid")


@pytest.mark.asyncio
async def test_bulk_failover_opens_and_reuses_sru_client_lazily(monkeypatch):
    class FakePrimary:
        max_concurrency = 2
        batch_size = 25

        async def search_many(self, isbns, *, batch_size=None, timeout=None):
            raise BNFZ3950Error("connection lost", retryable=True)

    class FakeFallback:
        def __init__(self):
            self.opened = False
            self.closed = False

        async def __aenter__(self):
            self.opened = True
            return self

        async def __aexit__(self, *_args):
            self.closed = True

        async def search_many(self, isbns, *, batch_size=None, timeout=None):
            return [{"isbn": isbn} for isbn in isbns]

    fallback = FakeFallback()
    monkeypatch.setattr(catalog_clients, "_create_sru_bnf_client", lambda: fallback)
    client = catalog_clients._FailoverCatalogClient(FakePrimary())
    assert not fallback.opened

    first = await client.search_many(["9782800687346"])
    second = await client.search_many(["9782800687347"])

    assert first == [{"isbn": "9782800687346"}]
    assert second == [{"isbn": "9782800687347"}]
    assert fallback.opened
    await client.aclose()
    assert fallback.closed


@pytest.mark.asyncio
async def test_retryable_failure_bypasses_z3950_during_cooldown_and_logs_timeout(
    monkeypatch, caplog
):
    class FakePrimary:
        timeout = 20

        def __init__(self):
            self.timeouts = []

        async def search_by_text(self, query, *, limit=10, timeout=None):
            self.timeouts.append(timeout)
            raise BNFZ3950Error("Z39.50 transport failed: ", retryable=True) from TimeoutError()

        async def search_by_issn(self, issn, *, timeout=None):
            self.timeouts.append(timeout)
            raise BNFZ3950Error("Z39.50 transport failed: ", retryable=True) from TimeoutError()

    class FakeFallback:
        def __init__(self):
            self.timeouts = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def search_by_text(self, query, *, limit=10, timeout=None):
            self.timeouts.append(timeout)
            return [{"title": query}]

        async def search_by_issn(self, issn, *, timeout=None):
            self.timeouts.append(timeout)
            return [{"title": issn}]

    primary = FakePrimary()
    fallback = FakeFallback()
    monkeypatch.setattr(catalog_clients, "_create_sru_bnf_client", lambda: fallback)
    client = catalog_clients._FailoverCatalogClient(primary)
    caplog.set_level("INFO", logger="src.bcd_api.services.external.catalog_clients")

    issn_result, text_result = await asyncio.gather(
        client.search_by_issn("2042-1234", timeout=2),
        client.search_by_text("second", timeout=2),
    )

    assert issn_result == [{"title": "2042-1234"}]
    assert text_result == [{"title": "second"}]
    assert primary.timeouts == [catalog_clients._BNF_Z3950_MIN_PRIMARY_TIMEOUT]
    assert fallback.timeouts == [2, 2]
    assert "TimeoutError: TimeoutError()" in caplog.text
    assert "CancelledError" not in caplog.text
    assert "temporarily bypassed after TimeoutError" in caplog.text
    await client.aclose()
