"""API boundary tests for Find a notice and source configuration."""

import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from src.bcd_api.core.deps import get_db
from src.bcd_api.main import app
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.services.admin.settings import initialize_default_settings
from src.bcd_api.services.catalog import notice_lookup as notice_lookup_service
from src.bcd_api.services.external.catalog.configuration import default_catalog_endpoints


@pytest.fixture
def catalog_client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)


def test_local_notice_search_endpoint_is_database_only(catalog_client, db_session, monkeypatch):
    record = BibliographicRecord(title="Wapiti", isbn="issn:0984-2314", medium_type="Périodique")
    db_session.add(record)
    db_session.commit()
    monkeypatch.setattr(
        notice_lookup_service,
        "use_catalog_client",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("external call")),
    )

    response = catalog_client.get("/api/v1/catalog/notices/search", params={"q": "Wapiti"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["title"] == "Wapiti"
    assert body["external_sources"] == ["bnf", "google_books", "sudoc"]


def test_lookup_endpoint_accepts_one_explicit_source(catalog_client, monkeypatch):
    monkeypatch.setattr(
        "src.bcd_api.api.v1.catalog.catalog_service.lookup_notice_source",
        AsyncMock(return_value={"status": "found", "source": "bnf", "data": {"title": "Book"}}),
    )

    response = catalog_client.post(
        "/api/v1/catalog/notices/lookup",
        json={"query": "9782123456789", "source": "bnf"},
    )

    assert response.status_code == 200
    assert response.json()["source"] == "bnf"


def test_lookup_endpoint_forwards_external_lookup_opt_in(catalog_client, monkeypatch):
    lookup = AsyncMock(return_value={"status": "found", "source": "bnf"})
    monkeypatch.setattr(
        "src.bcd_api.api.v1.catalog.catalog_service.lookup_notice_source",
        lookup,
    )

    response = catalog_client.post(
        "/api/v1/catalog/notices/lookup",
        json={
            "query": "9782123456789",
            "source": "bnf",
            "include_external_on_local_match": True,
        },
    )

    assert response.status_code == 200
    lookup.assert_awaited_once()
    assert lookup.await_args.kwargs["include_external_on_local_match"] is True


def test_lookup_endpoint_returns_text_candidates(catalog_client, monkeypatch):
    candidates = [
        {
            "title": "Le Petit Prince",
            "_source": "google_books",
            "cover_url": "https://books.example/cover.jpg",
        }
    ]
    monkeypatch.setattr(
        "src.bcd_api.api.v1.catalog.catalog_service.lookup_notice_source",
        AsyncMock(
            return_value={
                "status": "results",
                "source": "google_books",
                "items": candidates,
                "total": len(candidates),
                "input_type": "text",
                "elapsed_ms": 4,
            }
        ),
    )

    response = catalog_client.post(
        "/api/v1/catalog/notices/lookup",
        json={"query": "Le Petit Prince", "source": "google_books"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "results"
    assert response.json()["items"] == candidates
    assert response.json()["total"] == 1


def test_external_source_configuration_endpoint_returns_all_fixed_sources(
    catalog_client, db_session
):
    response = catalog_client.get("/api/v1/catalog/external-sources")

    assert response.status_code == 200
    assert [source["source"] for source in response.json()["sources"]] == [
        "bnf",
        "google_books",
        "issn_portal",
        "sudoc",
        "wikidata",
    ]
    assert response.json()["sources"][0]["timeout"] == 2
    sources = {source["source"]: source for source in response.json()["sources"]}
    assert "sparql" in sources["bnf"]["endpoint_protocols"]
    assert "sparql" not in sources["sudoc"]["endpoint_protocols"]
    assert sources["wikidata"]["endpoint_protocols"] == ["sparql"]
    assert sources["bnf"]["endpoint_defaults"]["sparql"]["url"] == ("https://data.bnf.fr/sparql")
    assert "sparql" not in sources["sudoc"]["endpoint_defaults"]
    for source in ("bnf", "sudoc"):
        defaults = sources[source]["endpoint_defaults"]
        for endpoint in default_catalog_endpoints()[source]:
            protocol = endpoint["protocol"]
            assert defaults[protocol] == {
                field: endpoint[field]
                for field in ("url", "host", "port", "database", "record_encoding")
                if field in endpoint
            }
            assert "username" not in defaults[protocol]
            assert "password" not in defaults[protocol]

    settings = initialize_default_settings(db_session)
    legacy_endpoints = {
        source: endpoints
        for source, endpoints in default_catalog_endpoints().items()
        if source != "wikidata"
    }
    settings.catalog_endpoints = json.dumps(legacy_endpoints)
    db_session.commit()

    settings_response = catalog_client.get("/api/v1/admin/settings")
    assert settings_response.status_code == 200
    wikidata_endpoints = settings_response.json()["catalog_endpoints"]["wikidata"]
    assert wikidata_endpoints[0]["protocol"] == "sparql"
    assert wikidata_endpoints[0]["url"] == "https://query.wikidata.org/sparql"
