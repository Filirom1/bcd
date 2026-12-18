import pytest
from fastapi import HTTPException

from src.bcd_api.api.v1 import inventory
from src.bcd_api.core.deps import get_db as api_get_db
from src.bcd_api.main import app
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item


def _call_search_items_endpoint(**overrides):
    kwargs = {name: None for name in inventory.InventorySearchRequest.model_fields}
    kwargs["no_limit"] = False
    kwargs.update(overrides)
    return inventory.search_items_endpoint(db="db", **kwargs)


def test_search_inventory_forwards_filters(monkeypatch):
    result = {
        "items": [],
        "total_count": 0,
        "displayed_count": 0,
        "capped": False,
        "archive_cutoff_date": None,
    }
    calls = []
    predicate = object()
    monkeypatch.setattr(
        inventory.inventory_service, "search_items", lambda **kwargs: calls.append(kwargs) or result
    )
    monkeypatch.setattr(inventory, "compile_inventory_cql", lambda source, db: predicate)
    response = _call_search_items_endpoint(
        q="book",
        status="available",
        loanable=False,
        no_limit=True,
        cql='bcd.status == "available"',
    )
    assert response.total_count == 0
    assert calls[0]["q"] == "book"
    assert calls[0]["loanable"] is False
    assert calls[0]["no_limit"] is True
    assert calls[0]["cql_filter"] is predicate


def test_search_inventory_returns_unprocessable_for_invalid_cql(monkeypatch):
    def reject_invalid_cql(*_args):
        raise ValueError("bad CQL")

    monkeypatch.setattr(inventory, "compile_inventory_cql", reject_invalid_cql)

    with pytest.raises(HTTPException) as exc_info:
        _call_search_items_endpoint(cql="bcd.unknown == 1")

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "bad CQL"


def test_search_inventory_post_accepts_long_cql_body(monkeypatch):
    result = {
        "items": [],
        "total_count": 0,
        "displayed_count": 0,
        "capped": False,
        "archive_cutoff_date": None,
    }
    calls = []
    predicate = object()
    query = 'cql.serverChoice all "' + ("x" * 6000) + '"'
    monkeypatch.setattr(
        inventory.inventory_service,
        "search_items",
        lambda **kwargs: calls.append(kwargs) or result,
    )
    monkeypatch.setattr(inventory, "compile_inventory_cql", lambda source, db: predicate)

    response = inventory.search_items_post_endpoint(
        inventory.InventorySearchRequest(cql=query),
        db="db",
    )

    assert response.total_count == 0
    assert calls[0]["cql_filter"] is predicate


def test_search_inventory_post_rejects_unknown_fields(client):
    response = client.post(
        "/api/v1/inventory/items/search",
        json={"cql": 'bcd.barcode == "123"', "typo_filter": "ignored?"},
    )

    assert response.status_code == 422


def test_inventory_cql_values_forwards_item_scoped_suggestions(monkeypatch):
    calls = []
    values = [{"key": "Shelf A", "label": "Shelf A"}]
    monkeypatch.setattr(
        inventory,
        "inventory_cql_values",
        lambda db, index, search, cql: calls.append((db, index, search, cql)) or values,
    )

    response = inventory.get_inventory_cql_values(
        db="db",
        index="bcd.shelf",
        search="Shelf",
        cql='bcd.status == "available"',
    )

    assert response == {"values": values}
    assert calls == [("db", "bcd.shelf", "Shelf", 'bcd.status == "available"')]


def test_inventory_cql_values_endpoint_filters_suggestions_per_matching_item(
    client, db_session, monkeypatch
):
    record = BibliographicRecord(title="Le Petit Prince", medium_type="Livre")
    db_session.add(record)
    db_session.flush()
    db_session.add_all(
        [
            Item(
                item_id="AVAILABLE",
                bibliographic_record_id=record.id,
                status="available",
                shelf_location="Shelf A",
            ),
            Item(
                item_id="ON-LOAN",
                bibliographic_record_id=record.id,
                status="on_loan",
                shelf_location="Shelf B",
            ),
        ]
    )
    db_session.commit()

    def override_api_db():
        yield db_session

    monkeypatch.setitem(app.dependency_overrides, api_get_db, override_api_db)

    response = client.get(
        "/api/v1/inventory/cql/values",
        params={
            "index": "bcd.shelf",
            "cql": 'bcd.status == "available"',
        },
    )

    assert response.status_code == 200
    assert response.json() == {"values": [{"key": "Shelf A", "label": "Shelf A"}]}
