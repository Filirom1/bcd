import asyncio
from types import SimpleNamespace

import pytest
from async_z3950 import Z3950Error

from src.bcd_api.core.config import settings
from src.bcd_api.services.external.catalog import registry as catalog_clients
from src.bcd_api.services.external.catalog.providers.bnf.z3950 import (
    AsyncBNFIntermarcClient,
    AsyncBNFUnimarcClient,
)
from src.bcd_api.services.external.catalog.providers.bnf.z3950_errors import BNFZ3950Error
from src.bcd_api.services.external.catalog.registry import create_catalog_client
from src.shared.constants import Language


@pytest.fixture(autouse=True)
def clear_endpoint_configuration(monkeypatch):
    monkeypatch.setattr(catalog_clients, "_configured_catalog_endpoints", None)
    monkeypatch.setattr(catalog_clients, "_active_catalog_endpoints", None)


def test_bnf_catalog_defaults_to_z3950_intermarc():
    assert settings.bnf_catalog_protocol == "z3950-intermarc"
    assert isinstance(create_catalog_client("bnf"), AsyncBNFIntermarcClient)


def test_catalog_language_configuration_preserves_the_settings_value(monkeypatch):
    monkeypatch.setattr(catalog_clients, "_shared_clients", {})
    monkeypatch.setattr(catalog_clients, "_shared_bulk_clients", {})
    previous_language = catalog_clients._configured_catalog_language
    monkeypatch.setattr(catalog_clients, "_configured_catalog_language", previous_language)

    catalog_clients.configure_catalog_language(Language.ENGLISH)

    assert catalog_clients._configured_catalog_language == Language.ENGLISH.value


def test_catalog_factory_selects_bnf_unimarc_profile(monkeypatch):
    monkeypatch.setattr(settings, "bnf_catalog_protocol", "z3950-unimarc")

    client = create_catalog_client("bnf")

    assert isinstance(client, AsyncBNFUnimarcClient)
    assert client.profile.name == "bnf-unimarc"
    assert client.profile.record.syntax_oid == "1.2.840.10003.5.1"
    assert client.target.host == settings.bnf_z3950_host
    assert client.target.port == settings.bnf_z3950_port
    assert client.target.database == settings.bnf_z3950_database
    assert client.target.authentication == (
        f"{settings.bnf_z3950_username}/{settings.bnf_z3950_password}"
    )
    assert client.target.rate_limit == settings.bnf_z3950_rate_limit
    assert client.profile.record.encoding == settings.bnf_z3950_record_encoding


def test_sudoc_catalog_defaults_to_sru():
    from src.bcd_api.services.external.catalog.providers.sudoc.sru import AsyncSudocClient

    assert settings.sudoc_catalog_protocol == "sru"
    assert isinstance(create_catalog_client("sudoc"), AsyncSudocClient)


def test_wikidata_is_registered_as_a_sparql_catalog_source():
    from async_sparql import WIKIDATA_PROFILE, WIKIDATA_TARGET

    from src.bcd_api.services.external.catalog.provider_registry import catalog_provider_map
    from src.bcd_api.services.external.catalog.providers.sparql import AsyncSparqlCatalogClient

    provider = catalog_provider_map()["wikidata"]
    client = create_catalog_client("wikidata")

    assert provider.endpoint_protocols == frozenset({"sparql"})
    assert isinstance(client, AsyncSparqlCatalogClient)
    assert client.profile.name == WIKIDATA_PROFILE.name
    assert client._sparql.target == WIKIDATA_TARGET


def test_bnf_sparql_endpoint_factory_uses_bnf_profile():
    from async_sparql import BNF_PROFILE

    from src.bcd_api.services.external.catalog.providers.sparql import AsyncSparqlCatalogClient

    client = catalog_clients._create_endpoint_client(
        "bnf",
        {"id": "bnf-sparql", "protocol": "sparql", "url": "https://example.org/sparql"},
    )

    assert isinstance(client, AsyncSparqlCatalogClient)
    assert client.profile is BNF_PROFILE
    assert client._sparql.target.endpoint == "https://example.org/sparql"


def test_catalog_factory_selects_sudoc_unimarc_profile(monkeypatch):
    from src.bcd_api.services.external.catalog.adapters import BCDSudocZ3950CatalogClient

    monkeypatch.setattr(settings, "sudoc_catalog_protocol", "z3950-unimarc")

    client = create_catalog_client("sudoc")

    assert isinstance(client, BCDSudocZ3950CatalogClient)
    assert client.profile.name == "sudoc-unimarc"
    assert client.target.host == "carmin.sudoc.abes.fr"
    assert client.target.port == 10646
    assert client.target.database == "abes-z39-public"
    assert client.target.authentication is None


@pytest.mark.parametrize("source", ["bnf", "google_books", "sudoc"])
def test_catalog_clients_use_single_primary_attempt(source):
    client = create_catalog_client(source)

    assert client.max_attempts == (2 if source == "bnf" else 1)


@pytest.mark.parametrize("protocol", ["z3950-intermarc", "z3950-unimarc"])
def test_bnf_z3950_profiles_keep_sru_failover_wrapper(monkeypatch, protocol):
    monkeypatch.setattr(settings, "bnf_catalog_protocol", protocol)
    monkeypatch.setattr(catalog_clients, "_active_bnf_protocol", None)
    primary = SimpleNamespace(max_concurrency=2)

    wrapped = catalog_clients._wrap_bnf_client("bnf", primary)

    assert isinstance(wrapped, catalog_clients._FailoverCatalogClient)
    assert catalog_clients._wrap_bnf_client("sudoc", primary) is primary


@pytest.mark.asyncio
async def test_sudoc_z3950_uses_the_shared_fallback_wrapper(monkeypatch):
    monkeypatch.setattr(settings, "sudoc_catalog_protocol", "z3950-unimarc")
    monkeypatch.setattr(catalog_clients, "_active_sudoc_protocol", None)

    class FakePrimary:
        max_concurrency = 2

        async def search_by_text(self, query, *, limit=10, timeout=None):
            raise Z3950Error("Sudoc connection failed", retryable=True)

    class FakeFallback:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def search_by_text(self, query, *, limit=10, timeout=None):
            return [{"title": "SRU " + query}]

    fallback_client = FakeFallback()
    monkeypatch.setattr(catalog_clients, "_create_sru_sudoc_client", lambda: fallback_client)
    wrapped = catalog_clients._wrap_sudoc_client("sudoc", FakePrimary())

    assert isinstance(wrapped, catalog_clients._FailoverCatalogClient)
    assert await wrapped.search_by_text("title") == [{"title": "SRU title"}]
    await wrapped.aclose()


@pytest.mark.asyncio
async def test_shared_clients_connect_lazily_and_fall_back_after_retryable_failure(monkeypatch):
    await catalog_clients.close_shared_clients()
    from src.bcd_api.services.external.catalog.configuration import default_catalog_endpoints

    monkeypatch.setattr(settings, "bnf_catalog_protocol", "z3950-intermarc")
    monkeypatch.setattr(
        catalog_clients, "_configured_catalog_endpoints", default_catalog_endpoints()
    )
    clients = []

    class FakeClient:
        max_concurrency = 2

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
        "_create_endpoint_client",
        lambda source, endpoint: FakeClient(source, endpoint["protocol"]),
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
async def test_shared_sudoc_clients_fall_back_for_interactive_and_bulk_search(monkeypatch):
    await catalog_clients.close_shared_clients()
    monkeypatch.setattr(settings, "sudoc_catalog_protocol", "z3950-unimarc")
    clients = []
    fallbacks = []

    class FakeClient:
        max_concurrency = 2

        def __init__(self, source, protocol):
            self.source = source
            self.protocol = protocol
            self.closed = False
            clients.append(self)
            if protocol == "sru":
                fallbacks.append(self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.closed = True

        async def search_by_text(self, query, *, limit=10, timeout=None):
            if self.source == "sudoc" and self.protocol == "z3950-unimarc":
                raise Z3950Error("Sudoc unavailable", retryable=True)
            return [{"title": "SRU " + query}]

        async def search_many(self, isbns, *, batch_size=None, timeout=None):
            if self.source == "sudoc" and self.protocol == "z3950-unimarc":
                raise Z3950Error("Sudoc unavailable", retryable=True)
            return [{"isbn": isbn} for isbn in isbns]

    def create_client(source):
        protocol = (
            (catalog_clients._active_sudoc_protocol or settings.sudoc_catalog_protocol)
            if source == "sudoc"
            else "sru"
        )
        return FakeClient(source, protocol)

    monkeypatch.setattr(catalog_clients, "create_catalog_client", create_client)
    monkeypatch.setattr(
        catalog_clients,
        "_create_sru_sudoc_client",
        lambda: FakeClient("sudoc", "sru"),
    )
    await catalog_clients.start_shared_clients()
    try:
        async with catalog_clients.use_catalog_client("sudoc") as client:
            assert await client.search_by_text("title") == [{"title": "SRU title"}]
        async with catalog_clients.use_bulk_catalog_client("sudoc") as client:
            assert await client.search_many(["9782070612758"]) == [{"isbn": "9782070612758"}]
        assert len([client for client in fallbacks if client.source == "sudoc"]) == 2
    finally:
        await catalog_clients.close_shared_clients()

    assert all(client.closed for client in clients)
    assert catalog_clients._active_sudoc_protocol is None


@pytest.mark.asyncio
async def test_failover_forwards_title_author_limit():
    observed = {}

    class FakePrimary:
        max_concurrency = 2

        async def search_by_title_author(self, title, author_lastname, *, limit=10, timeout=None):
            observed["limit"] = limit
            return [{"title": title, "author": author_lastname}]

    wrapped = catalog_clients._FailoverCatalogClient(
        FakePrimary(), fallback_factory=lambda: pytest.fail("unexpected fallback")
    )

    results = await wrapped.search_by_title_author("Title", "Author", limit=3)

    assert observed["limit"] == 3
    assert results == [{"title": "Title", "author": "Author"}]


@pytest.mark.asyncio
async def test_failover_does_not_serialize_concurrent_primary_requests():
    active = 0
    max_active = 0

    class FakePrimary:
        max_concurrency = 2

        async def search_by_text(self, query, *, limit=10, timeout=None):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0)
            active -= 1
            return [{"title": query}]

    wrapped = catalog_clients._FailoverCatalogClient(
        FakePrimary(), fallback_factory=lambda: pytest.fail("unexpected fallback")
    )

    results = await asyncio.gather(
        wrapped.search_by_text("one"),
        wrapped.search_by_text("two"),
    )

    assert [result[0]["title"] for result in results] == ["one", "two"]
    assert max_active == 2


@pytest.mark.asyncio
async def test_failover_does_not_use_sru_for_empty_or_nonretryable_results(monkeypatch):
    class FakePrimary:
        max_concurrency = 2

        async def search_by_text(self, query, *, limit=10, timeout=None):
            if query == "empty":
                return []
            raise BNFZ3950Error("invalid Z39.50 query", retryable=False)

    def unexpected_fallback():
        raise AssertionError("SRU fallback should not be opened")

    monkeypatch.setattr(catalog_clients, "_create_sru_bnf_client", unexpected_fallback)
    client = catalog_clients._FailoverCatalogClient(
        FakePrimary(), fallback_factory=catalog_clients._create_sru_bnf_client
    )

    assert await client.search_by_text("empty") == []
    with pytest.raises(BNFZ3950Error, match="invalid Z39.50 query"):
        await client.search_by_text("invalid")


@pytest.mark.asyncio
async def test_bulk_failover_opens_and_reuses_sru_client_lazily(monkeypatch):
    class FakePrimary:
        max_concurrency = 2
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
    client = catalog_clients._FailoverCatalogClient(
        FakePrimary(), fallback_factory=catalog_clients._create_sru_bnf_client
    )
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
        max_concurrency = 2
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
    monkeypatch.setattr(settings, "bnf_catalog_protocol", "z3950-intermarc")
    monkeypatch.setattr(catalog_clients, "_active_bnf_protocol", None)
    monkeypatch.setattr(catalog_clients, "_create_sru_bnf_client", lambda: fallback)
    client = catalog_clients._wrap_bnf_client("bnf", primary)
    caplog.set_level("INFO", logger="src.bcd_api.services.external.catalog.registry")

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
