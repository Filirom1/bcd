"""API boundary tests for Find a notice and source configuration."""

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from src.bcd_api.core.deps import get_db
from src.bcd_api.main import app
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.services.catalog import notice_lookup as notice_lookup_service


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


def test_external_source_configuration_endpoint_returns_all_fixed_sources(catalog_client):
    response = catalog_client.get("/api/v1/catalog/external-sources")

    assert response.status_code == 200
    assert [source["source"] for source in response.json()["sources"]] == [
        "bnf",
        "google_books",
        "sudoc",
    ]
    assert response.json()["sources"][0]["timeout"] == 2
