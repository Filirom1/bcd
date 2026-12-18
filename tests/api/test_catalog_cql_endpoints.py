import json

from src.bcd_api.core.deps import get_db as api_get_db
from src.bcd_api.main import app
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item


def test_catalog_cql_schema_exposes_advanced_filters_without_statistics(client):
    response = client.get("/api/v1/catalog/cql/schema")

    assert response.status_code == 200
    indexes = {field["index"] for field in response.json()["indexes"]}
    assert "dc.title" in indexes
    assert "bcd.barcode" in indexes
    assert "bcd.status" in indexes
    assert "bcd.shelf" in indexes
    assert "bcd.availability" in indexes
    availability = next(
        field for field in response.json()["indexes"] if field["index"] == "bcd.availability"
    )
    assert availability["optionField"] == "bcd.availability"
    assert "dc.subjects" not in response.json()["aliases"]
    assert "bcd.acquired" in indexes
    assert not any(index.startswith("stats.") for index in indexes)


def test_catalog_cql_values_suggest_availability_options(client):
    response = client.get("/api/v1/catalog/cql/values?index=bcd.availability&search=res")

    assert response.status_code == 200
    assert response.json()["values"] == [{"key": "reserved", "label": "reserved"}]


def test_catalog_cql_translate_preserves_hybrid_search_semantics(client):
    isbn = client.post(
        "/api/v1/catalog/cql/translate",
        json={"query": "978-2-07-061275-8"},
    )
    phrase = client.post(
        "/api/v1/catalog/cql/translate",
        json={"query": '"Harry Potter"'},
    )
    barcodes = client.post(
        "/api/v1/catalog/cql/translate",
        json={"query": ".1234 .5678"},
    )
    explicit = 'dc.creator = "Ponti" AND (dc.type = "BD" OR dc.type = "Roman")'
    cql = client.post("/api/v1/catalog/cql/translate", json={"query": explicit})
    mixed = client.post(
        "/api/v1/catalog/cql/translate",
        json={"query": 'Petit Prince AND auteur = "Ponti"'},
    )

    assert (
        isbn.status_code
        == phrase.status_code
        == barcodes.status_code
        == cql.status_code
        == mixed.status_code
        == 200
    )
    assert isbn.json()["cql"] == 'dc.identifier exact "isbn:9782070612758"'
    assert phrase.json()["cql"] == 'cql.serverChoice all "Harry Potter"'
    assert barcodes.json()["cql"] == 'bcd.barcode any ".1234 .5678"'
    assert cql.json()["cql"] == explicit
    assert mixed.json()["cql"] == 'auteur = "Ponti" AND cql.serverChoice all "Petit Prince"'


def test_catalog_search_accepts_only_post_cql_and_returns_notice_matches(client, db_session):
    record = BibliographicRecord(
        title="Le Petit Prince",
        authors=json.dumps(["Antoine de Saint-Exupéry"]),
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()
    db_session.add(Item(item_id="785", bibliographic_record_id=record.id))
    db_session.commit()

    def override_api_db():
        yield db_session

    app.dependency_overrides[api_get_db] = override_api_db

    response = client.post(
        "/api/v1/catalog/bibliographic/search",
        json={"cql": 'dc.creator = "Saint-Exupéry"', "limit": 10},
    )

    assert response.status_code == 200
    assert db_session.query(BibliographicRecord).one().title == "Le Petit Prince"
    assert [item["title"] for item in response.json()["items"]] == ["Le Petit Prince"]

    item_filter = client.post(
        "/api/v1/catalog/bibliographic/search",
        json={"cql": 'bcd.status == "available"', "limit": 10},
    )
    assert item_filter.status_code == 200
    assert [item["title"] for item in item_filter.json()["items"]] == ["Le Petit Prince"]

    old_contract = client.post(
        "/api/v1/catalog/bibliographic/search",
        json={"q": "Petit Prince"},
    )
    assert old_contract.status_code == 422
    assert client.get("/api/v1/catalog/bibliographic/search").status_code == 422


def test_catalog_search_rejects_unsupported_item_filters(client):
    response = client.post(
        "/api/v1/catalog/bibliographic/search",
        json={"cql": 'bcd.callNumber = "BD"'},
    )

    assert response.status_code == 422
