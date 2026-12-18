"""Integration tests for Inventory Service.

Tests for collection inventory operations (récolement/weeding).
All tests use AAA pattern: Arrange-Act-Assert.
"""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.bcd_api.core.exceptions import ItemNotFoundException
from src.bcd_api.core.exceptions import ValidationError as BCDValidationError
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.borrower import Borrower
from src.bcd_api.models.circulation import CirculationTransaction
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.bcd_api.services import inventory_service
from src.bcd_api.services.inventory.cql import (
    compile_inventory_cql,
    inventory_cql_schema,
    inventory_cql_values,
)

# ==================== User Story 1: Barcode Scanning Tests ====================


def test_mark_item_inventoried_success(db_session: Session):
    """Test marking single item as inventoried sets last_inventoried_at."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    item = Item(
        item_id="0785",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=None,
    )
    db_session.add(item)
    db_session.commit()

    assert item.last_inventoried_at is None

    # ACT
    result = inventory_service.mark_item_inventoried(db_session, "0785")

    # ASSERT
    assert result.item_id == "0785"
    assert result.last_inventoried_at is not None
    # Verify timestamp is recent (within 5 seconds)
    # Note: SQLite returns timezone-naive datetimes, so we need to make them comparable
    now = datetime.now(timezone.utc)
    if result.last_inventoried_at.tzinfo is None:
        # Convert naive datetime to UTC-aware for comparison
        result_time = result.last_inventoried_at.replace(tzinfo=timezone.utc)
    else:
        result_time = result.last_inventoried_at
    time_diff = (now - result_time).total_seconds()
    assert time_diff < 5
    # Verify database was updated
    db_session.refresh(item)
    assert item.last_inventoried_at is not None


def test_mark_item_inventoried_not_found(db_session: Session):
    """Test marking non-existent item raises ItemNotFoundException."""
    # ARRANGE
    # No item with ID "9999" exists

    # ACT & ASSERT
    with pytest.raises(ItemNotFoundException) as exc_info:
        inventory_service.mark_item_inventoried(db_session, "9999")

    assert "9999" in str(exc_info.value)


# Placeholder for E2E test (runs in Playwright, not pytest)
# def test_scan_barcode_adds_to_table(page):
#     """
#     E2E test: Scan barcode, verify row appears in working table.
#     This test belongs in tests/e2e/test_inventory_page.py
#     """
#     pass


# ==================== Explicit selection transfer tests ====================


def test_resolve_inventory_selection_expands_notices_and_is_read_only(db_session: Session):
    record = BibliographicRecord(
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    other_record = BibliographicRecord(title="L'Enfant et la rivière", medium_type="Livre")
    db_session.add_all([record, other_record])
    db_session.flush()
    first = Item(item_id="TR-001", bibliographic_record_id=record.id)
    second = Item(item_id="TR-002", bibliographic_record_id=record.id)
    unrelated = Item(item_id="TR-003", bibliographic_record_id=other_record.id)
    db_session.add_all([first, second, unrelated])
    db_session.commit()

    resolved_notices = inventory_service.resolve_inventory_selection(
        db_session, record_ids=[record.id]
    )
    resolved_item = inventory_service.resolve_inventory_selection(db_session, item_ids=["TR-003"])

    assert resolved_notices["total_count"] == 2
    assert {item["item_id"] for item in resolved_notices["items"]} == {"TR-001", "TR-002"}
    assert all(item["title"] == "Le Petit Prince" for item in resolved_notices["items"])
    assert {item["medium_type"] for item in resolved_notices["items"]} == {"Livre"}
    assert all(item["circulation_count"] == 0 for item in resolved_notices["items"])
    assert resolved_item["total_count"] == 1
    assert resolved_item["items"][0]["bibliographic_record_id"] == other_record.id
    db_session.refresh(first)
    assert first.last_inventoried_at is None


# ==================== User Story 2: Search-Based Item Discovery Tests ====================


def test_search_with_never_inventoried_filter(db_session: Session):
    """Test search with never_inventoried=True returns only items with NULL last_inventoried_at."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    # Create 3 items: 2 never inventoried, 1 inventoried
    item1 = Item(
        item_id="0001",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=None,
    )
    item2 = Item(
        item_id="0002",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=None,
    )
    item3 = Item(
        item_id="0003",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=datetime.now(timezone.utc),
    )
    db_session.add_all([item1, item2, item3])
    db_session.commit()

    # ACT
    result = inventory_service.search_items(db_session, never_inventoried=True)

    # ASSERT
    assert result["total_count"] == 2
    assert result["displayed_count"] == 2
    assert result["capped"] is False
    assert len(result["items"]) == 2
    item_ids = {item["item_id"] for item in result["items"]}
    assert item_ids == {"0001", "0002"}


def test_search_cql_filters_one_copy_and_combines_with_existing_filters(db_session: Session):
    record = BibliographicRecord(title="Le Petit Prince", medium_type="Livre")
    db_session.add(record)
    db_session.flush()
    db_session.add_all(
        [
            Item(item_id="0785", bibliographic_record_id=record.id, status="available"),
            Item(item_id="0786", bibliographic_record_id=record.id, status="available"),
        ]
    )
    settings = db_session.query(SystemSettings).first()
    if settings is None:
        db_session.add(SystemSettings(item_barcode_prefix="."))
    else:
        settings.item_barcode_prefix = "."
    db_session.commit()

    predicate = compile_inventory_cql(
        'bcd.barcode == ".0785" AND bcd.status == "available"',
        db_session,
    )
    result = inventory_service.search_items(
        db_session,
        status="available",
        cql_filter=predicate,
        no_limit=True,
    )

    assert [item["item_id"] for item in result["items"]] == ["0785"]


def test_inventory_cql_exposes_and_filters_copy_metadata(db_session: Session):
    record = BibliographicRecord(title="Le Petit Prince", medium_type="Livre")
    db_session.add(record)
    db_session.flush()
    db_session.add_all(
        [
            Item(
                item_id="COPY-1",
                bibliographic_record_id=record.id,
                call_number="800 DUP",
                funding_source="Aide communale",
                last_inventoried_at=datetime(2024, 5, 20, 15, 30),
            ),
            Item(
                item_id="COPY-2",
                bibliographic_record_id=record.id,
                call_number="800 AUT",
                funding_source="Don",
                last_inventoried_at=datetime(2024, 5, 21, 9, 0),
            ),
        ]
    )
    db_session.commit()

    schema = inventory_cql_schema(db_session)
    indexes = {field["index"]: field for field in schema["indexes"]}
    assert {"bcd.barcode", "bcd.callNumber", "bcd.fundingSource", "bcd.lastInventoried"} <= set(
        indexes
    )
    assert indexes["bcd.callNumber"]["optionField"] == "bcd.callNumber"
    assert indexes["bcd.fundingSource"]["optionField"] == "bcd.fundingSource"
    assert schema["aliases"]["cote"] == "bcd.callNumber"

    predicate = compile_inventory_cql(
        'bcd.callNumber == "800 DUP" AND bcd.fundingSource == "Aide communale" '
        'AND bcd.lastInventoried == "2024-05-20"',
        db_session,
    )
    results = inventory_service.search_items(db_session, cql_filter=predicate, no_limit=True)

    assert [item["item_id"] for item in results["items"]] == ["COPY-1"]


def test_inventory_cql_value_suggestions_keep_context_on_the_same_item(db_session: Session):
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

    values = inventory_cql_values(
        db_session,
        "bcd.shelf",
        cql='bcd.status == "available"',
    )

    assert values == [{"key": "Shelf A", "label": "Shelf A"}]


def test_search_with_loanable_filter(db_session: Session):
    """Test search with loanable=False returns only non-loanable items."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    loanable_item = Item(
        item_id="LOANABLE",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
    )
    reference_item = Item(
        item_id="REFERENCE",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=False,
    )
    db_session.add_all([loanable_item, reference_item])
    db_session.commit()

    # ACT
    result = inventory_service.search_items(db_session, loanable=False)

    # ASSERT
    assert result["total_count"] == 1
    assert [item["item_id"] for item in result["items"]] == ["REFERENCE"]
    assert result["items"][0]["loanable"] is False

    loanable_result = inventory_service.search_items(db_session, loanable=True)
    assert loanable_result["total_count"] == 1
    assert [item["item_id"] for item in loanable_result["items"]] == ["LOANABLE"]


def test_search_with_rotation_filter(db_session: Session):
    """Test search with rotation filter (max_borrows + since_date) returns items with low circulation."""
    # ARRANGE
    from src.bcd_api.models.borrower import Borrower
    from src.bcd_api.models.circulation import CirculationTransaction

    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        subtitle="Aventure",
        collection="Bibliothèque verte",
        series_number="7",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    # Create 3 items
    item1 = Item(
        item_id="0001",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
    )
    item2 = Item(
        item_id="0002",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
    )
    item3 = Item(
        item_id="0003",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
    )
    db_session.add_all([item1, item2, item3])
    db_session.flush()

    # Create borrower
    borrower = Borrower(
        borrower_id="B001",
        first_name="Test",
        last_name="Student",
        full_name="Test Student",
        role="student",
        active=True,
    )
    db_session.add(borrower)
    db_session.flush()

    # Create circulation transactions in the last 6 months
    since_date = datetime.now(timezone.utc) - timedelta(days=180)

    # Item 1: 0 borrows (never borrowed)
    # Item 2: 1 borrow (low circulation)
    tx1 = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item2.id,
        bibliographic_record_id=record.id,
        checkout_date=since_date + timedelta(days=30),
        due_date=since_date + timedelta(days=44),
    )
    # Item 3: 3 borrows (high circulation)
    tx2 = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item3.id,
        bibliographic_record_id=record.id,
        checkout_date=since_date + timedelta(days=10),
        due_date=since_date + timedelta(days=24),
    )
    tx3 = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item3.id,
        bibliographic_record_id=record.id,
        checkout_date=since_date + timedelta(days=60),
        due_date=since_date + timedelta(days=74),
    )
    tx4 = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item3.id,
        bibliographic_record_id=record.id,
        checkout_date=since_date + timedelta(days=90),
        due_date=since_date + timedelta(days=104),
    )
    db_session.add_all([tx1, tx2, tx3, tx4])
    db_session.commit()

    # ACT - search for items with max_borrows <= 1 in the period
    result = inventory_service.search_items(db_session, max_borrows=1, since_date=since_date.date())

    # ASSERT
    assert result["total_count"] == 2
    assert len(result["items"]) == 2
    item_ids = {item["item_id"] for item in result["items"]}
    assert item_ids == {"0001", "0002"}  # Items with 0 and 1 borrows

    # Verify period_loan_count is included
    for item in result["items"]:
        assert item["subtitle"] == "Aventure"
        assert item["collection"] == "Bibliothèque verte"
        assert item["series_number"] == "7"
        assert "period_loan_count" in item
        if item["item_id"] == "0001":
            assert item["period_loan_count"] == 0
        elif item["item_id"] == "0002":
            assert item["period_loan_count"] == 1


def test_search_uses_current_and_archived_loans_instead_of_cached_timestamp(db_session: Session):
    record = BibliographicRecord(
        title="History source",
        authors="[]",
        medium_type="Livre",
        target_audience="child",
    )
    borrower = Borrower(
        borrower_id="history-search",
        first_name="Test",
        last_name="Reader",
        full_name="Test Reader",
        role="student",
        active=True,
    )
    db_session.add_all([record, borrower])
    db_session.flush()
    current_copy = Item(
        item_id="CURRENT-LOAN",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_borrowed_at=None,
    )
    archived_copy = Item(
        item_id="ARCHIVED-LOAN",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_borrowed_at=None,
    )
    never_copy = Item(
        item_id="NEVER-LOAN",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_borrowed_at=None,
    )
    db_session.add_all([current_copy, archived_copy, never_copy])
    db_session.flush()

    start = date.today() - timedelta(days=20)
    checkout = datetime.combine(start + timedelta(days=2), datetime.min.time())
    archived_checkout = checkout + timedelta(days=10)
    db_session.add(
        CirculationTransaction(
            borrower_id=borrower.id,
            item_id=current_copy.id,
            bibliographic_record_id=record.id,
            checkout_date=checkout,
            due_date=checkout + timedelta(days=14),
        )
    )
    db_session.execute(
        text(
            "CREATE TABLE circulation_transaction_archive "
            "(id INTEGER, item_id INTEGER, checkout_date DATETIME, return_date DATETIME)"
        )
    )
    db_session.execute(
        text(
            "INSERT INTO circulation_transaction_archive "
            "(id, item_id, checkout_date, return_date) "
            "VALUES (9001, :item_id, :checkout_date, :return_date)"
        ),
        {
            "item_id": archived_copy.id,
            "checkout_date": archived_checkout,
            "return_date": archived_checkout + timedelta(days=7),
        },
    )
    db_session.execute(
        text(
            "INSERT INTO circulation_transaction_archive "
            "(id, item_id, checkout_date, return_date) "
            "VALUES (9002, NULL, :checkout_date, :return_date)"
        ),
        {
            "checkout_date": archived_checkout + timedelta(days=1),
            "return_date": archived_checkout + timedelta(days=8),
        },
    )
    db_session.commit()

    never_borrowed = inventory_service.search_items(db_session, never_borrowed=True)
    zero_in_period = inventory_service.search_items(db_session, max_borrows=0, since_date=start)
    all_items = inventory_service.search_items(db_session)
    assert [item["item_id"] for item in never_borrowed["items"]] == ["NEVER-LOAN"]
    assert [item["item_id"] for item in zero_in_period["items"]] == ["NEVER-LOAN"]
    items_by_id = {item["item_id"]: item for item in all_items["items"]}
    assert items_by_id["CURRENT-LOAN"]["circulation_count"] == 1
    assert items_by_id["CURRENT-LOAN"]["last_borrowed_at"] == checkout
    assert items_by_id["ARCHIVED-LOAN"]["circulation_count"] == 1
    assert items_by_id["ARCHIVED-LOAN"]["last_borrowed_at"] == archived_checkout
    assert all_items["archive_cutoff_date"] == archived_checkout


def test_search_results_capped_at_200(db_session: Session):
    """Test search returns max 200 items when more exist, with capped=True."""
    # ARRANGE
    from src.bcd_api.models.system_settings import SystemSettings

    # Ensure inventory_search_result_limit is set to 200
    settings = db_session.query(SystemSettings).first()
    if not settings:
        settings = SystemSettings()
        db_session.add(settings)
    settings.inventory_search_result_limit = 200
    db_session.commit()

    # Create 1 record
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    # Create 250 items
    items = [
        Item(
            item_id=f"{i:04d}",
            bibliographic_record_id=record.id,
            status="available",
            condition="good",
            loanable=True,
        )
        for i in range(1, 251)
    ]
    db_session.add_all(items)
    db_session.commit()

    # ACT
    result = inventory_service.search_items(db_session)

    # ASSERT
    assert result["total_count"] == 250
    assert result["displayed_count"] == 200
    assert result["capped"] is True
    assert len(result["items"]) == 200


def test_search_with_no_limit_bypasses_cap(db_session: Session):
    """Test search with no_limit=True returns all items without capping."""
    # ARRANGE
    from src.bcd_api.models.system_settings import SystemSettings

    # Ensure inventory_search_result_limit is set to 200
    settings = db_session.query(SystemSettings).first()
    if not settings:
        settings = SystemSettings()
        db_session.add(settings)
    settings.inventory_search_result_limit = 200
    db_session.commit()

    # Create 1 record
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    # Create 250 items (more than the 200 cap)
    items = [
        Item(
            item_id=f"{i:04d}",
            bibliographic_record_id=record.id,
            status="available",
            condition="good",
            loanable=True,
        )
        for i in range(1, 251)
    ]
    db_session.add_all(items)
    db_session.commit()

    # ACT - search with no_limit=True
    result = inventory_service.search_items(db_session, no_limit=True)

    # ASSERT
    assert result["total_count"] == 250
    assert result["displayed_count"] == 250  # All items returned
    assert result["capped"] is False  # No capping applied
    assert len(result["items"]) == 250  # All items in result


def test_bulk_auto_generates_call_numbers_per_selected_copy(db_session: Session):
    """Auto generation uses each copy's notice and the configured rule order."""
    # ARRANGE
    settings = db_session.query(SystemSettings).first()
    if settings is None:
        settings = SystemSettings(id=1)
        db_session.add(settings)
    settings.catalog_call_number_rules = json.dumps(
        [
            {"shelf_location": "Romans", "pattern": "R {AUT3}"},
            {"pattern": "{AUT3}"},
        ]
    )
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Éric Dupont"]',
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()
    item = Item(
        item_id="0090",
        bibliographic_record_id=record.id,
        shelf_location="Romans",
        call_number="OLD",
        status="available",
        condition="good",
        loanable=True,
    )
    db_session.add(item)
    db_session.commit()

    # ACT
    result = inventory_service.bulk_update_items(
        db_session,
        item_ids=["0090"],
        auto_call_number=True,
    )

    # ASSERT
    db_session.refresh(item)
    assert result["call_numbers_updated"] == 1
    assert result["call_numbers"] == {"0090": "R DUP"}
    assert item.call_number == "R DUP"


def test_bulk_auto_generation_rejects_overlong_call_numbers_without_truncating(db_session: Session):
    settings = db_session.query(SystemSettings).first()
    if settings is None:
        settings = SystemSettings(id=1)
        db_session.add(settings)
    settings.catalog_call_number_rules = json.dumps([{"pattern": "{TIT}"}])
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="T" * 51,
        authors="[]",
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()
    item = Item(
        item_id="0091",
        bibliographic_record_id=record.id,
        shelf_location="Romans",
        call_number="OLD",
        status="available",
        condition="good",
        loanable=True,
    )
    db_session.add(item)
    db_session.commit()

    with pytest.raises(BCDValidationError, match="exceeds the maximum length"):
        inventory_service.bulk_update_items(db_session, item_ids=["0091"], auto_call_number=True)

    db_session.refresh(item)
    assert item.call_number == "OLD"


def test_bulk_mark_inventoried(db_session: Session):
    """Test bulk_mark_inventoried updates all valid items and reports not found."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    # Create 3 items
    item1 = Item(
        item_id="0001",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=None,
    )
    item2 = Item(
        item_id="0002",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=None,
    )
    item3 = Item(
        item_id="0003",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
        last_inventoried_at=None,
    )
    db_session.add_all([item1, item2, item3])
    db_session.commit()

    # ACT - bulk mark with 3 valid + 2 invalid item IDs
    item_ids = ["0001", "0002", "0003", "9998", "9999"]
    result = inventory_service.bulk_mark_inventoried(db_session, item_ids)

    # ASSERT
    assert result["items_updated"] == 3
    assert set(result["items_not_found"]) == {"9998", "9999"}
    assert result["timestamp"] is not None

    # Verify database was updated
    db_session.refresh(item1)
    db_session.refresh(item2)
    db_session.refresh(item3)
    assert item1.last_inventoried_at is not None
    assert item2.last_inventoried_at is not None
    assert item3.last_inventoried_at is not None

    # Verify all items have same timestamp
    assert item1.last_inventoried_at == item2.last_inventoried_at == item3.last_inventoried_at


def test_bulk_update_items(db_session: Session):
    """Test bulk update of items and their records."""
    from src.bcd_api.models.borrower import Borrower
    from src.bcd_api.models.circulation import CirculationTransaction

    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        target_audience="child",
    )
    db_session.add(record)
    db_session.flush()

    item1 = Item(
        item_id="0001",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        loanable=True,
    )
    item2 = Item(
        item_id="0002",
        bibliographic_record_id=record.id,
        status="on_loan",  # status="on_loan" should skip status update
        condition="good",
        loanable=True,
    )
    db_session.add_all([item1, item2])
    db_session.flush()

    borrower = Borrower(
        borrower_id="B002",
        first_name="Bob",
        last_name="Martin",
        full_name="Bob Martin",
        role="student",
        active=True,
    )
    db_session.add(borrower)
    db_session.flush()

    loan = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item2.id,
        bibliographic_record_id=record.id,
        checkout_date=datetime.now(timezone.utc),
        due_date=datetime.now(timezone.utc) + timedelta(days=14),
        return_date=None,
    )
    db_session.add(loan)
    db_session.commit()

    # ACT
    result = inventory_service.bulk_update_items(
        db_session,
        item_ids=["0001", "0002"],
        item_updates={"status": "in_repair", "condition": "damaged"},
        record_updates={"target_audience": "youth", "medium_type": "Livre"},
    )

    # ASSERT
    assert result["items_updated"] == 2
    assert result["items_skipped_on_loan"] == 1
    assert result["records_updated"] == 1

    db_session.refresh(item1)
    db_session.refresh(item2)
    db_session.refresh(record)

    # item1 status and condition should be updated
    assert item1.status == "in_repair"
    assert item1.condition == "damaged"

    # item2 is on_loan so its status update should be skipped, but condition should still be updated
    assert item2.status == "on_loan"
    assert item2.condition == "damaged"

    # Record fields should be updated
    assert record.target_audience == "youth"
    assert record.medium_type == "Livre"


def test_delete_items_bulk_and_orphans(db_session: Session):
    """Test bulk deletion of items, skipping on_loan, cancelling holds, and orphan cleanup."""
    from src.bcd_api.models.borrower import Borrower
    from src.bcd_api.models.circulation import CirculationTransaction
    from src.bcd_api.models.hold import Hold

    # ARRANGE
    record1 = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
        total_items=2,
    )
    record2 = BibliographicRecord(
        isbn="978-2203301160",
        title="Tintin au Tibet",
        authors='["Hergé"]',
        publication_year=1960,
        medium_type="Livre",
        total_items=1,
    )
    db_session.add_all([record1, record2])
    db_session.flush()

    item1 = Item(
        item_id="0001",
        bibliographic_record_id=record1.id,
        status="available",
    )
    item2 = Item(
        item_id="0002",
        bibliographic_record_id=record1.id,
        status="on_loan",  # skipped from deletion
    )
    item3 = Item(
        item_id="0003",
        bibliographic_record_id=record2.id,
        status="available",  # will become orphan
    )
    db_session.add_all([item1, item2, item3])
    db_session.flush()

    borrower = Borrower(
        borrower_id="B001",
        first_name="Alice",
        last_name="Dupont",
        full_name="Alice Dupont",
        role="student",
        active=True,
    )
    db_session.add(borrower)
    db_session.flush()

    loan = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item2.id,
        bibliographic_record_id=record1.id,
        checkout_date=datetime.now(timezone.utc),
        due_date=datetime.now(timezone.utc) + timedelta(days=14),
        return_date=None,
    )
    db_session.add(loan)
    db_session.flush()

    # Place a hold on record2 (which will be deleted)
    hold = Hold(
        borrower_id=borrower.id,
        bibliographic_record_id=record2.id,
        hold_date=datetime.now(timezone.utc),
        queue_position=1,
    )
    db_session.add(hold)
    db_session.commit()

    # ACT 1 - Delete items in bulk
    delete_result = inventory_service.delete_items_bulk(db_session, ["0001", "0002", "0003"])

    # ASSERT 1
    assert delete_result["items_deleted"] == 2  # 0001 and 0003
    assert delete_result["items_skipped_on_loan"] == 1  # 0002
    assert delete_result["holds_cancelled"] == 1  # Hold on record2 cancelled
    assert delete_result["orphan_records_created"] == 1  # record2 total_items became 0

    # Record 1 still has item2, so it's not orphan. Record 2 has 0 items, so it's orphan.
    db_session.refresh(record1)
    db_session.refresh(record2)
    assert record1.total_items == 1
    assert record2.total_items == 0

    # ACT 2 - Get Orphans
    orphans_result = inventory_service.get_orphan_records(db_session)
    assert orphans_result["count"] == 1
    assert orphans_result["records"][0]["id"] == record2.id

    # ACT 3 - Delete Orphans
    cleanup_result = inventory_service.delete_orphan_records(db_session)
    assert cleanup_result["records_deleted"] == 1

    # Record 2 should be gone
    deleted_rec = (
        db_session.query(BibliographicRecord).filter(BibliographicRecord.id == record2.id).first()
    )
    assert deleted_rec is None


def test_get_items_csv(db_session: Session):
    """Test generating CSV for a list of items."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()

    item = Item(
        item_id="0001",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
        call_number="C-EXU",
        shelf_location="Shelf A",
    )
    db_session.add(item)
    db_session.commit()

    # ACT
    csv_str = inventory_service.get_items_csv(db_session, ["0001"])

    # ASSERT
    assert "0001" in csv_str
    assert "Le Petit Prince" in csv_str
    assert "Antoine de Saint-Exupéry" in csv_str
    assert "C-EXU" in csv_str
    assert "Shelf A" in csv_str


# ==================== User Story B.6: New Policy-driven Integration Tests ====================


def test_on_loan_status_without_active_transaction_is_accepted(db_session: Session):
    """Un item avec status=on_loan mais sans transaction active suit la décision item_update_decision."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()

    item = Item(
        item_id="0099",
        bibliographic_record_id=record.id,
        status="on_loan",  # status is "on_loan" but there is NO transaction in DB
        condition="good",
    )
    db_session.add(item)
    db_session.commit()

    # ACT
    result = inventory_service.bulk_update_items(
        db_session,
        item_ids=["0099"],
        item_updates={"status": "available", "condition": "damaged"},
    )

    # ASSERT
    assert result["items_updated"] == 1
    assert result["items_skipped_on_loan"] == 0  # because no active transaction
    db_session.refresh(item)
    assert item.status == "available"
    assert item.condition == "damaged"


def test_item_with_active_transaction_ignored_in_deletion(db_session: Session):
    """Un item avec transaction active (return_date IS NULL) est ignoré en suppression."""
    from src.bcd_api.models.borrower import Borrower
    from src.bcd_api.models.circulation import CirculationTransaction

    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()

    item = Item(
        item_id="0098",
        bibliographic_record_id=record.id,
        status="available",  # status says available but we have an active transaction
    )
    db_session.add(item)
    db_session.flush()

    borrower = Borrower(
        borrower_id="B098",
        first_name="Alice",
        last_name="Dupont",
        full_name="Alice Dupont",
        role="student",
        active=True,
    )
    db_session.add(borrower)
    db_session.flush()

    loan = CirculationTransaction(
        borrower_id=borrower.id,
        item_id=item.id,
        bibliographic_record_id=record.id,
        checkout_date=datetime.now(timezone.utc),
        due_date=datetime.now(timezone.utc) + timedelta(days=14),
        return_date=None,
    )
    db_session.add(loan)
    db_session.commit()

    # ACT
    delete_result = inventory_service.delete_items_bulk(db_session, ["0098"])

    # ASSERT
    assert delete_result["items_deleted"] == 0
    assert delete_result["items_skipped_on_loan"] == 1


def test_technical_rollback_reverts_batch_mutations(db_session: Session):
    """Rollback technique annule toutes les mutations du batch."""
    # ARRANGE
    record = BibliographicRecord(
        isbn="978-2070408504",
        title="Le Petit Prince",
        authors='["Antoine de Saint-Exupéry"]',
        publication_year=1943,
        medium_type="Livre",
    )
    db_session.add(record)
    db_session.flush()

    item = Item(
        item_id="0097",
        bibliographic_record_id=record.id,
        status="available",
        condition="good",
    )
    db_session.add(item)
    db_session.commit()

    # Let's mock or cause an exception during bulk_update_items to trigger traceback and rollback
    import unittest.mock as mock

    with mock.patch(
        "src.bcd_api.services.inventory.commands.normalize_field_value",
        side_effect=ValueError("Simulated Error"),
    ):
        with pytest.raises(ValueError):
            inventory_service.bulk_update_items(
                db_session, item_ids=["0097"], item_updates={"condition": "damaged"}
            )

    # ASSERT - should be rolled back to good
    db_session.rollback()  # make sure session is clean
    db_session.refresh(item)
    assert item.condition == "good"
