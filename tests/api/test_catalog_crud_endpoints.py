import json
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import unquote

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from src.bcd_api.api.v1 import catalog
from src.bcd_api.schemas.bibliographic_record import (
    BibliographicRecordBatchRequest,
    BibliographicRecordCreate,
    BibliographicRecordUpdate,
)
from src.bcd_api.schemas.catalog import CatalogCqlSearchRequest
from src.bcd_api.schemas.export import CatalogExportFormat
from src.bcd_api.schemas.item import ItemCreate


def test_get_shelf_locations_endpoint():
    """Test get_shelf_locations endpoint queries DB and returns unique sorted locations."""
    # Setup mock DB query
    mock_db = MagicMock()
    mock_query = mock_db.query.return_value
    mock_filter = mock_query.filter.return_value
    mock_distinct = mock_filter.distinct.return_value
    mock_order = mock_distinct.order_by.return_value
    mock_order.all.return_value = [("Shelf A",), ("Shelf B",)]

    result = catalog.get_shelf_locations(db=mock_db)

    # Verify query structure
    mock_db.query.assert_called_once()
    assert result == {"locations": ["Shelf A", "Shelf B"]}


def test_batch_bibliographic_hydration_delegates_requested_order(monkeypatch):
    records = [SimpleNamespace(id=10), SimpleNamespace(id=12)]
    load = MagicMock(return_value=records)
    monkeypatch.setattr(catalog.catalog_service, "get_bibliographic_records_with_counts", load)
    request = BibliographicRecordBatchRequest(record_ids=[10, 11, 12])

    result = catalog.get_bibliographic_records_batch(request, db="session")

    assert result == records
    load.assert_called_once_with("session", [10, 11, 12])


def test_batch_bibliographic_hydration_rejects_duplicate_ids():
    with pytest.raises(ValidationError):
        BibliographicRecordBatchRequest(record_ids=[10, 10])


@pytest.mark.asyncio
async def test_create_bibliographic_record_endpoint_persists_supplied_data(monkeypatch):
    """Creation persists data without performing provider lookup."""
    called_args = {}

    def mock_create(db, record_data):
        called_args.update({"db": db, "record_data": record_data})
        return SimpleNamespace(
            id=42,
            isbn=record_data.isbn,
            title=record_data.title,
            authors=record_data.authors,
            medium_type=record_data.medium_type,
            total_items=0,
        )

    monkeypatch.setattr(catalog.catalog_service, "create_bibliographic_record", mock_create)

    req = BibliographicRecordCreate(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors=["Antoine de Saint-Exupéry"],
        medium_type="Livre",
    )

    result = await catalog.create_bibliographic_record(req, db="db")
    assert called_args["db"] == "db"
    assert called_args["record_data"].title == "Le Petit Prince"
    assert result.id == 42
    assert result.title == "Le Petit Prince"


def test_create_item_endpoint(monkeypatch):
    """Test create_item endpoint delegates to catalog_service."""
    called_args = {}

    def mock_create_item(db, item):
        called_args.update({"item": item})
        return SimpleNamespace(
            id=101,
            item_id=item.item_id,
            bibliographic_record_id=item.bibliographic_record_id,
            status="available",
            condition="good",
        )

    monkeypatch.setattr(catalog.catalog_service, "create_item", mock_create_item)

    req = ItemCreate(
        item_id="0001", bibliographic_record_id=42, status="available", condition="good"
    )

    result = catalog.create_item(req, db=object())

    assert called_args["item"].item_id == "0001"
    assert called_args["item"].bibliographic_record_id == 42
    assert result.id == 101
    assert result.item_id == "0001"


def test_get_item_endpoint(monkeypatch):
    """Test get_item endpoint delegates to catalog_service."""
    monkeypatch.setattr(
        catalog.catalog_service,
        "get_item",
        lambda db, item_id: SimpleNamespace(id=101, item_id=item_id, status="available"),
    )

    result = catalog.get_item("0001", db=object())
    assert result.item_id == "0001"
    assert result.status == "available"


def test_catalog_cql_search_endpoint(monkeypatch):
    """Test the CQL catalog search response."""
    # Mock records returned by service
    mock_record = SimpleNamespace(
        id=42,
        isbn="978-2070408504",
        isbn_value="2070408504",
        identifier_type="ISBN",
        title="Le Petit Prince",
        subtitle=None,
        authors='["Antoine de Saint-Exupéry"]',
        publisher="Gallimard",
        publication_year=1943,
        collection=None,
        series_number=None,
        medium_type="Livre",
        target_audience="child",
        level="easy",
        language="fr",
        binding_type="paperback",
        page_count=96,
        has_illustrations=True,
        cover_image=None,
    )

    search = MagicMock(return_value=([mock_record], 1))
    monkeypatch.setattr(catalog.catalog_service, "search_catalog_cql", search)

    # Mock DB query
    mock_db = MagicMock()

    # Mock database results for counts, holds, and items
    mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
        [SimpleNamespace(bibliographic_record_id=42, total=1, available=1)],  # counts_rows
        [SimpleNamespace(bibliographic_record_id=42, holds=0)],  # holds_rows
    ]
    # For all_items query, return list of items
    mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [
        SimpleNamespace(
            bibliographic_record_id=42,
            item_id="0001",
            status="available",
            shelf_location="Shelf A",
            call_number="C-EXU",
        )
    ]

    request = CatalogCqlSearchRequest(cql='dc.title = "Petit"', limit=50)
    result = catalog.search_catalog_cql_endpoint(request=request, db=mock_db)

    search.assert_called_once_with(db=mock_db, cql='dc.title = "Petit"', limit=50, offset=0)
    assert result.total == 1
    assert result.limit == 50
    assert len(result.items) == 1
    assert result.items[0]["title"] == "Le Petit Prince"
    assert result.items[0]["first_item_id"] == "0001"


def test_catalog_cql_search_with_include_items_endpoint(monkeypatch):
    """Test CQL search with physical-copy details included."""
    # Mock records returned by service
    mock_record = SimpleNamespace(
        id=42,
        isbn="978-2070408504",
        isbn_value="2070408504",
        identifier_type="ISBN",
        title="Le Petit Prince",
        subtitle=None,
        authors='["Antoine de Saint-Exupéry"]',
        publisher="Gallimard",
        publication_year=1943,
        collection=None,
        series_number=None,
        medium_type="Livre",
        target_audience="child",
        level="easy",
        language="fr",
        binding_type="paperback",
        page_count=96,
        has_illustrations=True,
        cover_image=None,
    )

    search = MagicMock(return_value=([mock_record], 1))
    monkeypatch.setattr(catalog.catalog_service, "search_catalog_cql", search)

    # Mock DB query
    mock_db = MagicMock()

    # Mock database results for counts, holds, and items
    mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
        [SimpleNamespace(bibliographic_record_id=42, total=1, available=1)],  # counts_rows
        [SimpleNamespace(bibliographic_record_id=42, holds=0)],  # holds_rows
    ]
    # For all_items query, return list of items with the required fields
    mock_item = SimpleNamespace(
        id=101,
        bibliographic_record_id=42,
        item_id="0001",
        status="available",
        shelf_location="Shelf A",
        call_number="C-EXU",
        condition="good",
        loanable=True,
        acquisition_date=None,
        funding_source="own",
    )
    mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [
        mock_item
    ]

    request = CatalogCqlSearchRequest(cql='dc.title = "Petit"', limit=50, include_items=True)
    result = catalog.search_catalog_cql_endpoint(request=request, db=mock_db)

    search.assert_called_once_with(db=mock_db, cql='dc.title = "Petit"', limit=50, offset=0)
    assert result.total == 1
    assert len(result.items) == 1
    assert result.items[0]["title"] == "Le Petit Prince"
    assert "physical_items" in result.items[0]
    assert len(result.items[0]["physical_items"]) == 1
    assert result.items[0]["physical_items"][0]["item_id"] == "0001"
    assert result.items[0]["physical_items"][0]["status"] == "available"


def test_get_bibliographic_record_endpoint(monkeypatch):
    """Test get_bibliographic_record endpoint."""
    monkeypatch.setattr(
        catalog.catalog_service,
        "get_bibliographic_record_with_counts",
        lambda db, rid: SimpleNamespace(
            id=rid, title="Test", authors='["A"]', medium_type="Livre", total_items=3
        ),
    )

    mock_db = MagicMock()

    result = catalog.get_bibliographic_record(42, db=mock_db)
    assert result.id == 42
    assert result.total_items == 3


def test_export_catalog_endpoint(monkeypatch):
    """Test export_catalog endpoint."""
    # Mock ExportService
    mock_export_service = MagicMock()
    mock_export_service.export_catalog_to_csv.return_value = (
        "title,barcode\nLe Petit Prince,0001\n",
        1,
        1,
    )

    monkeypatch.setattr(catalog, "ExportService", lambda db: mock_export_service)

    result = catalog.export_catalog(db=object())
    assert result.status_code == 200
    assert result.headers["X-Record-Count"] == "1"
    assert result.headers["X-Item-Count"] == "1"
    assert b"Le Petit Prince" in result.body


def test_export_selected_catalog_endpoint(monkeypatch):
    mock_export_service = MagicMock()
    mock_export_service.export_catalog_to_csv.return_value = ("dc.title\nSelected\n", 1, 1)
    monkeypatch.setattr(catalog, "ExportService", lambda db: mock_export_service)

    result = catalog.export_selected_catalog(SimpleNamespace(record_ids=[42, 43]), db=object())

    mock_export_service.export_catalog_to_csv.assert_called_once_with([42, 43])
    assert result.status_code == 200
    assert "_selection_" in result.headers["Content-Disposition"]
    assert b"Selected" in result.body


def test_export_catalog_marc21_returns_iso2709_download(monkeypatch):
    mock_export_service = MagicMock()
    mock_export_service.export_catalog_to_marc.return_value = (b"MARC", 1, 0, [])
    monkeypatch.setattr(catalog, "ExportService", lambda db: mock_export_service)

    result = catalog.export_catalog(db=object(), format=CatalogExportFormat.MARC21)

    mock_export_service.export_catalog_to_marc.assert_called_once_with(None, "marc21")
    assert result.status_code == 200
    assert result.headers["content-type"] == "application/marc"
    assert "catalog_export_marc21_" in result.headers["Content-Disposition"]
    assert result.body == b"MARC"


def test_export_selected_catalog_unimarc_passes_selection_and_format(monkeypatch):
    mock_export_service = MagicMock()
    mock_export_service.export_catalog_to_marc.return_value = (b"MARC", 1, 1, [])
    monkeypatch.setattr(catalog, "ExportService", lambda db: mock_export_service)

    result = catalog.export_selected_catalog(
        SimpleNamespace(record_ids=[42]),
        db=object(),
        format=CatalogExportFormat.UNIMARC,
    )

    mock_export_service.export_catalog_to_marc.assert_called_once_with([42], "unimarc")
    assert result.headers["content-type"] == "application/marc"
    assert "catalog_export_selection_unimarc_" in result.headers["Content-Disposition"]


def test_marc_export_reports_skipped_records_in_download_headers(monkeypatch):
    mock_export_service = MagicMock()
    mock_export_service.export_catalog_to_marc.return_value = (
        b"MARC",
        1,
        0,
        [SimpleNamespace(record_id=42, title="Bad record", reason="invalid year")],
    )
    monkeypatch.setattr(catalog, "ExportService", lambda db: mock_export_service)

    result = catalog.export_catalog(db=object(), format=CatalogExportFormat.MARC21)

    assert result.status_code == 200
    assert result.headers["X-BCD-Skipped-Count"] == "1"
    assert json.loads(unquote(result.headers["X-BCD-Skipped-Samples"])) == [
        {"record_id": 42, "title": "Bad record"}
    ]


def test_marc_export_rejects_an_export_with_no_valid_records(monkeypatch):
    mock_export_service = MagicMock()
    mock_export_service.export_catalog_to_marc.return_value = (
        b"",
        0,
        0,
        [SimpleNamespace(record_id=42, title="Bad record", reason="invalid year")],
    )
    monkeypatch.setattr(catalog, "ExportService", lambda db: mock_export_service)

    with pytest.raises(HTTPException) as exc_info:
        catalog.export_catalog(db=object(), format=CatalogExportFormat.MARC21)

    assert exc_info.value.status_code == 422
    assert "42: Bad record" in exc_info.value.detail


@pytest.mark.asyncio
async def test_update_record_endpoint(monkeypatch):
    """Test update_record_endpoint."""
    called = []
    monkeypatch.setattr(
        catalog.catalog_service,
        "update_record",
        lambda db, record_id, update_data: called.append((record_id, update_data))
        or SimpleNamespace(id=record_id, **update_data),
    )

    result = await catalog.update_record_endpoint(
        42, BibliographicRecordUpdate(title="New Title"), db=object()
    )
    assert called == [(42, {"title": "New Title"})]
    assert result.title == "New Title"


def test_update_item_endpoint(monkeypatch):
    """Test update_item_endpoint."""
    called = []
    monkeypatch.setattr(
        catalog.catalog_service,
        "update_item",
        lambda db, item_id, update_data: called.append((item_id, update_data))
        or SimpleNamespace(item_id=item_id, **update_data),
    )

    result = catalog.update_item_endpoint("0001", {"condition": "damaged"}, db=object())
    assert called == [("0001", {"condition": "damaged"})]
    assert result.condition == "damaged"


def test_delete_item_endpoint(monkeypatch):
    """Test delete_item_endpoint."""
    called = []
    monkeypatch.setattr(
        catalog.catalog_service, "delete_item", lambda db, item_id: called.append(item_id)
    )

    result = catalog.delete_item_endpoint("0001", db=object())
    assert result.status_code == 204
    assert called == ["0001"]


def test_delete_bibliographic_record_endpoint(monkeypatch):
    """Test delete_bibliographic_record endpoint."""
    called = []
    monkeypatch.setattr(
        catalog.catalog_service, "bulk_delete_records", lambda db, ids: called.extend(ids)
    )

    result = catalog.delete_bibliographic_record(42, db=object())
    assert result is None
    assert called == [42]


@pytest.mark.asyncio
async def test_update_record_endpoint_error_handling(monkeypatch):
    """Test update_record_endpoint converts service exceptions to HTTPException."""
    from fastapi import HTTPException

    def mock_update_fail(*args, **kwargs):
        raise ValueError("Database record lock failed")

    monkeypatch.setattr(catalog.catalog_service, "update_record", mock_update_fail)

    with pytest.raises(HTTPException) as exc_info:
        await catalog.update_record_endpoint(
            42, BibliographicRecordUpdate(title="New Title"), db=object()
        )

    assert exc_info.value.status_code == 500
    assert "Update record failed" in exc_info.value.detail


def test_update_item_endpoint_error_handling(monkeypatch):
    """Test update_item_endpoint converts service exceptions to HTTPException."""
    from fastapi import HTTPException

    def mock_update_fail(*args, **kwargs):
        raise ValueError("Barcode conflict detected")

    monkeypatch.setattr(catalog.catalog_service, "update_item", mock_update_fail)

    with pytest.raises(HTTPException) as exc_info:
        catalog.update_item_endpoint("0001", {"condition": "damaged"}, db=object())

    assert exc_info.value.status_code == 500
    assert "Update item failed" in exc_info.value.detail
