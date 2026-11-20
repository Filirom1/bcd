from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.bcd_api.api.v1 import inventory
from src.bcd_api.schemas.inventory import (
    BulkDeleteRequest,
    BulkInventoryRequest,
    BulkUpdateRequest,
    InventorySelectionRequest,
    ItemUpdates,
    RecordUpdates,
)
from src.bcd_api.schemas.notice_enrichment import (
    NoticeEnrichmentApplyRequest,
    NoticeEnrichmentApplyResponse,
    NoticeEnrichmentPreviewRequest,
)


def test_inventory_selection_request_requires_exactly_one_scope():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        InventorySelectionRequest()
    with pytest.raises(ValidationError):
        InventorySelectionRequest(record_ids=[42], item_ids=["I-101"])


def test_resolve_inventory_selection_endpoint_delegates_to_service(monkeypatch):
    resolved = {
        "items": [
            {
                "item_id": "I-101",
                "bibliographic_record_id": 42,
                "status": "available",
                "condition": "good",
                "loanable": True,
                "title": "Le Petit Prince",
                "medium_type": "Livre",
            }
        ],
        "total_count": 1,
    }
    called = {}

    def resolve(db, record_ids=None, item_ids=None):
        called.update(db=db, record_ids=record_ids, item_ids=item_ids)
        return resolved

    monkeypatch.setattr(inventory.inventory_service, "resolve_inventory_selection", resolve)
    request = InventorySelectionRequest(record_ids=[42])

    response = inventory.resolve_inventory_selection_endpoint(request, db="session")

    assert called == {"db": "session", "record_ids": [42], "item_ids": []}
    assert response.total_count == 1
    assert response.items[0].item_id == "I-101"


def test_mark_item_inventoried_endpoint(monkeypatch):
    """Test mark_item_inventoried_endpoint delegates to inventory_service."""
    mock_item = SimpleNamespace(
        item_id="0001",
        bibliographic_record_id=42,
        status="available",
        condition="good",
        loanable=True,
        shelf_location="Shelf A",
        call_number="C-EXU",
        last_inventoried_at=datetime(2025, 1, 1),
        bibliographic_record=SimpleNamespace(
            title="Le Petit Prince",
            level="easy",
            target_audience="child",
            language="fr",
            medium_type="Livre",
        ),
    )

    monkeypatch.setattr(
        inventory.inventory_service, "mark_item_inventoried", lambda db, item_id: mock_item
    )

    result = inventory.mark_item_inventoried_endpoint("0001", db=object())
    assert result.item_id == "0001"
    assert result.title == "Le Petit Prince"
    assert result.condition == "good"


def test_bulk_mark_inventoried_endpoint(monkeypatch):
    """Test bulk_mark_inventoried_endpoint delegates to inventory_service."""
    called_ids = []

    def mock_bulk(db, item_ids):
        called_ids.extend(item_ids)
        return {
            "items_updated": len(item_ids),
            "items_not_found": [],
            "timestamp": datetime(2025, 1, 1),
        }

    monkeypatch.setattr(inventory.inventory_service, "bulk_mark_inventoried", mock_bulk)

    req = BulkInventoryRequest(item_ids=["0001", "0002"])
    result = inventory.bulk_mark_inventoried_endpoint(req, db=object())

    assert called_ids == ["0001", "0002"]
    assert result.items_updated == 2


@pytest.mark.asyncio
async def test_notice_enrichment_preview_endpoint_delegates_to_service(monkeypatch):
    expected = object()
    preview = AsyncMock(return_value=expected)
    monkeypatch.setattr(inventory.inventory_service, "preview_notice_enrichment", preview)

    request = NoticeEnrichmentPreviewRequest(record_ids=[7], fields=["publisher"])
    result = await inventory.preview_notice_enrichment_endpoint(request, db="session")

    assert result is expected
    preview.assert_awaited_once_with("session", [7], ["publisher"])


@pytest.mark.asyncio
async def test_notice_enrichment_apply_endpoint_delegates_to_service(monkeypatch):
    expected = NoticeEnrichmentApplyResponse(
        records_updated=1, fields_updated=1, records_skipped_changed=0
    )
    apply = AsyncMock(return_value=expected)
    monkeypatch.setattr(inventory.inventory_service, "apply_notice_enrichment", apply)
    request = NoticeEnrichmentApplyRequest(
        fields=["publisher"],
        records=[
            {
                "record_id": 7,
                "candidate_id": "bnf:isbn:test",
                "values": {
                    "publisher": {
                        "value": "External",
                        "source": "bnf",
                        "identifier_type": "isbn",
                        "match_score": 1,
                        "apply_mode": "fill_missing",
                    }
                },
            }
        ],
    )

    result = await inventory.apply_notice_enrichment_endpoint(request, db="session")

    assert result is expected
    apply.assert_awaited_once_with("session", request)


def test_bulk_update_items_endpoint(monkeypatch):
    """Test bulk_update_items_endpoint delegates to inventory_service."""
    called = []

    def mock_update(db, item_ids, item_updates, record_updates):
        called.append((item_ids, item_updates, record_updates))
        return {
            "items_updated": len(item_ids),
            "items_skipped_on_loan": 0,
            "records_updated": 1,
            "other_copies_affected": 0,
        }

    monkeypatch.setattr(inventory.inventory_service, "bulk_update_items", mock_update)

    req = BulkUpdateRequest(
        item_ids=["0001"],
        item_updates=ItemUpdates(status="in_repair", condition="damaged"),
        record_updates=RecordUpdates(level="easy"),
    )

    result = inventory.bulk_update_items_endpoint(req, db=object())

    assert len(called) == 1
    assert called[0][0] == ["0001"]
    assert called[0][1]["status"] == "in_repair"
    assert called[0][2]["level"] == "easy"
    assert result.items_updated == 1


def test_bulk_update_preserves_explicit_null_call_number(monkeypatch):
    """An explicit null reaches the service so a caller can clear a call number."""
    called = {}

    def mock_update(db, item_ids, item_updates, record_updates):
        called["item_updates"] = item_updates
        return {
            "items_updated": 1,
            "items_not_found": [],
            "items_skipped_on_loan": 0,
            "records_updated": 0,
            "other_copies_affected": 0,
        }

    monkeypatch.setattr(inventory.inventory_service, "bulk_update_items", mock_update)

    req = BulkUpdateRequest(item_ids=["0001"], item_updates=ItemUpdates(call_number=None))
    inventory.bulk_update_items_endpoint(req, db=object())

    assert called["item_updates"] == {"call_number": None}


def test_delete_items_bulk_endpoint(monkeypatch):
    """Test delete_items_bulk_endpoint delegates to inventory_service."""
    called_ids = []

    def mock_delete(db, item_ids):
        called_ids.extend(item_ids)
        return {
            "items_deleted": len(item_ids),
            "items_skipped_on_loan": 0,
            "holds_cancelled": 0,
            "orphan_records_created": 0,
        }

    monkeypatch.setattr(inventory.inventory_service, "delete_items_bulk", mock_delete)

    req = BulkDeleteRequest(item_ids=["0001", "0002"])
    result = inventory.delete_items_bulk_endpoint(req, db=object())

    assert called_ids == ["0001", "0002"]
    assert result.items_deleted == 2
