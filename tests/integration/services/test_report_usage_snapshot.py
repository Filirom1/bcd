"""File-backed tests for the durable usage read model and explicit refresh."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from src.bcd_api.api.v1.reports import router
from src.bcd_api.core.config import settings
from src.bcd_api.core.database import Base
from src.bcd_api.core.deps import get_db
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.borrower import Borrower
from src.bcd_api.models.circulation import CirculationTransaction
from src.bcd_api.models.item import Item
from src.bcd_api.services.report import (
    get_usage_comparison,
    get_usage_facet_options,
    get_usage_report,
)
from src.bcd_api.services.report.periods import previous_year_window, resolve_report_period
from src.bcd_api.services.report.usage_snapshot import (
    get_usage_snapshot_status,
    refresh_usage_snapshot,
    usage_analytics_connection,
)


@pytest.fixture
def file_sessions(tmp_path, monkeypatch):
    database_path = tmp_path / "usage-snapshot.sqlite"
    analytics_path = tmp_path / "usage-analytics.sqlite"
    monkeypatch.setattr(settings, "analytics_database_url", f"sqlite:///{analytics_path}")
    engine = create_engine(
        f"sqlite:///{database_path}",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield engine, factory, database_path
    finally:
        engine.dispose()
        from src.bcd_api.services.report.usage_snapshot import close_usage_analytics_engines

        close_usage_analytics_engines()


def _populate(db: Session, *, shelf: str = "Shelf A") -> tuple[int, int]:
    borrower = Borrower(
        borrower_id="snapshot-reader",
        first_name="Test",
        last_name="Reader",
        full_name="Test Reader",
        role="student",
        active=True,
    )
    record = BibliographicRecord(
        title="Snapshot title",
        authors=json.dumps(["A. Author", "B, Writer"]),
        collection="Series",
        medium_type="Bande dessinée",
        level="CP",
        target_audience="child",
        publication_year=2020,
        language="fr",
    )
    db.add_all([borrower, record])
    db.flush()
    item = Item(
        item_id="SNAPSHOT-1",
        bibliographic_record_id=record.id,
        shelf_location=shelf,
        status="available",
        loanable=True,
        condition="good",
        acquisition_date=date(2020, 1, 1),
    )
    db.add(item)
    db.flush()
    db.add(
        CirculationTransaction(
            borrower_id=borrower.id,
            item_id=item.id,
            bibliographic_record_id=record.id,
            checkout_date=datetime.now() - timedelta(days=5),
            due_date=date.today() + timedelta(days=9),
            return_date=datetime.now() - timedelta(days=1),
            status="returned",
            renewal_count=3,
        )
    )
    db.commit()
    return record.id, item.id


def _build_comparison_dataset(db: Session) -> None:
    borrower = Borrower(
        borrower_id="comparison-reader",
        first_name="Compare",
        last_name="Reader",
        full_name="Compare Reader",
        role="student",
        active=True,
    )
    records = [
        BibliographicRecord(
            title="A title",
            authors=json.dumps(["A. Author", "B, Writer", "A. Author"]),
            collection="Saga",
            description="Courage et aventures.",
            medium_type="Bande dessinée",
            level="CP",
            target_audience="child",
            publication_year=2021,
            language="fr",
        ),
        BibliographicRecord(
            title="Legacy author",
            authors="Legacy Name",
            collection=None,
            medium_type="Livre",
            target_audience=None,
            publication_year=None,
            language="en",
        ),
    ]
    db.add_all([borrower, *records])
    db.flush()
    items = [
        Item(
            item_id="COMPARE-1",
            bibliographic_record_id=records[0].id,
            shelf_location="BD-A",
            status="available",
            loanable=True,
            condition="good",
            acquisition_date=date(2022, 1, 1),
        ),
        Item(
            item_id="COMPARE-2",
            bibliographic_record_id=records[0].id,
            shelf_location="BD-B",
            status="on_hold",
            loanable=True,
            condition="damaged",
            acquisition_date=None,
        ),
        Item(
            item_id="COMPARE-3",
            bibliographic_record_id=records[1].id,
            shelf_location=None,
            status="on_loan",
            loanable=True,
            condition="good",
            acquisition_date=date(2010, 1, 1),
        ),
        Item(
            item_id="COMPARE-4",
            bibliographic_record_id=records[1].id,
            shelf_location="Withdrawn",
            status="withdrawn",
            loanable=True,
            condition="good",
            acquisition_date=date(2010, 1, 1),
        ),
    ]
    db.add_all(items)
    db.flush()
    now = datetime.now()
    transactions = []
    for item, days_ago, count in [
        (items[0], 5, 3),
        (items[0], 400, 1),
        (items[1], 40, 2),
        (items[2], 800, 4),
        (items[3], 2, 1),
    ]:
        for index in range(count):
            checkout = now - timedelta(days=days_ago + index)
            transactions.append(
                CirculationTransaction(
                    borrower_id=borrower.id,
                    item_id=item.id,
                    bibliographic_record_id=item.bibliographic_record_id,
                    checkout_date=checkout,
                    due_date=checkout.date() + timedelta(days=14),
                    return_date=checkout + timedelta(days=7),
                    status="returned",
                )
            )
    db.add_all(transactions)
    db.commit()


def _export_level_rows(factory):
    app = FastAPI()
    app.include_router(router)

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            response = client.post(
                "/reports/usage/export",
                json={
                    "group_by": "level",
                    "report_period": "all",
                    "level": ["cp"],
                    "sort_by": "label",
                    "direction": "asc",
                    "headers": [f"Column {index}" for index in range(9)],
                },
            )
        assert response.status_code == 200, response.text
        return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    finally:
        app.dependency_overrides.clear()


def test_snapshot_is_explicit_durable_and_reuses_common_period_facts(file_sessions):
    engine, factory, database_path = file_sessions
    analytics_path = Path(make_url(settings.analytics_database_url).database)
    analytics_inspection_engine = create_engine(settings.analytics_database_url)
    with factory() as db:
        _populate(db)
        before_size = database_path.stat().st_size

        with pytest.raises(RuntimeError, match="analytics database is unavailable"):
            get_usage_report(db, group_by="shelf", report_period="all")
        assert not db.execute(
            text("SELECT 1 FROM main.sqlite_master WHERE name='bcd_usage_facts'")
        ).first()

        assert refresh_usage_snapshot(db)["available"] is True
        result = get_usage_report(db, group_by="shelf", report_period="all")
        copy_groups = get_usage_report(db, group_by="item", report_period="all")
        borrowed_groups = get_usage_report(
            db, group_by="item", report_period="all", loan_count_all_min=1
        )
        scarce_groups = get_usage_report(
            db,
            group_by="title",
            report_period="all",
            copy_count_max=2,
            loan_count_min=1,
        )
        all_history = get_usage_report(db, group_by="shelf", report_period="last_365_days")

        assert result["snapshot"]["available"] is True
        assert result["groups"][0]["loan_count"] == 1
        assert len(copy_groups["groups"]) == 1
        assert copy_groups["groups"][0]["label"] == "SNAPSHOT-1"
        assert copy_groups["groups"][0]["copy_count"] == 1
        assert [group["label"] for group in borrowed_groups["groups"]] == ["SNAPSHOT-1"]
        assert [group["label"] for group in scarce_groups["groups"]] == ["Snapshot title"]
        assert all_history["groups"][0]["loan_count"] == 1
        assert result["summary"]["filtered_copy_count"] == 1
        with analytics_inspection_engine.connect() as analytics_db:
            assert (
                analytics_db.execute(
                    text("SELECT COUNT(*) FROM main.sqlite_master WHERE name='bcd_usage_facts'")
                ).scalar_one()
                == 1
            )
            assert (
                analytics_db.execute(
                    text("SELECT copy_count FROM bcd_usage_title_counts ORDER BY title_id LIMIT 1")
                ).scalar_one()
                == 1
            )
        db.commit()
        assert database_path.stat().st_size == before_size

    # A new physical connection reuses the fully persisted read model.
    engine.dispose()
    analytics_inspection_engine.dispose()
    assert analytics_path.stat().st_size > 0
    restarted_engine = create_engine(
        f"sqlite:///{database_path}",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        connect_args={"check_same_thread": False},
    )
    restarted_factory = sessionmaker(bind=restarted_engine, expire_on_commit=False)
    try:
        with restarted_factory() as db:
            assert get_usage_snapshot_status(db)["available"] is True
            rebuilt = get_usage_report(db, group_by="shelf", report_period="all")
            assert rebuilt["snapshot"]["available"] is True
            assert rebuilt["source"] == "snapshot"
            assert rebuilt["groups"][0]["loan_count"] == 1
    finally:
        restarted_engine.dispose()


def test_snapshot_uses_shared_eligible_statuses_and_indexes_only_published_tables(
    file_sessions, monkeypatch
):
    _engine, factory, _database_path = file_sessions
    from src.bcd_api.services.report import usage_snapshot

    monkeypatch.setattr(usage_snapshot, "ELIGIBLE_STATUSES", ("available", "withdrawn"))
    analytics_engine = usage_snapshot._analytics_engine(settings.analytics_database_url)
    index_statements = []

    def capture_indexes(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("CREATE INDEX"):
            index_statements.append(statement)

    event.listen(analytics_engine, "before_cursor_execute", capture_indexes)
    try:
        with factory() as db:
            record_id, _item_id = _populate(db)
            db.add(
                Item(
                    item_id="SNAPSHOT-WITHDRAWN",
                    bibliographic_record_id=record_id,
                    status="withdrawn",
                    loanable=True,
                    condition="good",
                )
            )
            db.commit()

            snapshot = refresh_usage_snapshot(db)

            assert snapshot["row_count"] == 2
            with usage_analytics_connection(db) as connection:
                assert (
                    connection.exec_driver_sql(
                        "SELECT COUNT(*) FROM bcd_usage_facts WHERE status='withdrawn'"
                    ).scalar_one()
                    == 1
                )
    finally:
        event.remove(analytics_engine, "before_cursor_execute", capture_indexes)

    assert not any("_building" in statement for statement in index_statements)
    fact_indexes = [
        statement for statement in index_statements if "ON bcd_usage_facts " in statement
    ]
    assert len(fact_indexes) == len(usage_snapshot.INDEXED_FACT_COLUMNS)
    assert all(
        statement.startswith("CREATE INDEX ix_bcd_usage_facts_") for statement in fact_indexes
    )
    assert len(index_statements) == len(usage_snapshot.INDEXED_FACT_COLUMNS) + 4


def test_damaged_old_report_and_facets_use_snapshot_without_relational_scan(
    file_sessions, monkeypatch
):

    _engine, factory, _database_path = file_sessions
    with factory() as db:
        _record_id, item_id = _populate(db)
        old_damaged = db.get(Item, item_id)
        old_damaged.condition = "damaged"
        old_damaged.acquisition_date = date.today() - timedelta(days=4 * 365)
        db.add_all(
            [
                Item(
                    item_id="SNAPSHOT-GOOD-OLD",
                    bibliographic_record_id=old_damaged.bibliographic_record_id,
                    shelf_location="Shelf B",
                    status="available",
                    loanable=True,
                    condition="good",
                    acquisition_date=date.today() - timedelta(days=4 * 365),
                ),
                Item(
                    item_id="SNAPSHOT-DAMAGED-RECENT",
                    bibliographic_record_id=old_damaged.bibliographic_record_id,
                    shelf_location="Shelf C",
                    status="available",
                    loanable=True,
                    condition="damaged",
                    acquisition_date=date.today() - timedelta(days=2 * 365),
                ),
            ]
        )
        db.commit()
        assert refresh_usage_snapshot(db)["available"] is True

        acquired_to = date.today() - timedelta(days=3 * 365)
        report = get_usage_report(
            db,
            group_by="item",
            report_period="all",
            condition="damaged",
            acquired_to=acquired_to,
        )
        condition_facet = get_usage_facet_options(
            db,
            "condition",
            report_period="all",
            group_by="item",
            condition="damaged",
            acquired_to=acquired_to,
        )

    assert [row["label"] for row in report["groups"]] == ["SNAPSHOT-1"]
    assert report["summary"]["filtered_copy_count"] == 1
    assert [(option["label"], option["copy_count"]) for option in condition_facet["options"]] == [
        ("damaged", 1),
        ("good", 1),
    ]


def test_snapshot_item_group_includes_title_and_barcode_details(file_sessions):
    _engine, factory, _database_path = file_sessions
    with factory() as db:
        _record_id, item_id = _populate(db)
        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True

        report = get_usage_report(db, group_by="item", report_period="all")

    row = next(group for group in report["groups"] if group["item_id"] == "SNAPSHOT-1")
    assert row["key"] == str(item_id)
    assert row["label"] == "SNAPSHOT-1"
    assert row["title"] == "Snapshot title"
    assert row["title_id"] == _record_id
    assert row["authors"] == ["A. Author", "B, Writer"]
    assert row["medium_type"] == "Bande dessinée"
    assert row["collection"] == "Series"


def test_source_changes_remain_invisible_until_explicit_refresh(file_sessions):
    engine, factory, _database_path = file_sessions
    with factory() as db:
        _record_id, item_id = _populate(db)
        assert refresh_usage_snapshot(db)["available"] is True
        initial = get_usage_report(db, group_by="shelf", report_period="all")
        assert initial["groups"][0]["label"] == "Shelf A"

    # A second SQLite connection models a write by another process/client.
    with engine.connect() as external:
        external.execute(
            text("UPDATE item SET shelf_location='Shelf B' WHERE id=:item_id"),
            {"item_id": item_id},
        )
        external.commit()

    with factory() as db:
        unchanged = get_usage_report(db, group_by="shelf", report_period="all")
        assert unchanged["groups"][0]["label"] == "Shelf A"

        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True
        current = get_usage_report(db, group_by="shelf", report_period="all")
        assert current["groups"][0]["label"] == "Shelf B"


def test_failed_build_keeps_the_previous_generation_readable(file_sessions, monkeypatch):
    from src.bcd_api.services.report import usage_snapshot

    _engine, factory, _database_path = file_sessions
    with factory() as db:
        _populate(db)
        assert refresh_usage_snapshot(db)["available"] is True
        before = get_usage_report(db, group_by="title", report_period="all")

        def fail_author_normalization(_value):
            raise RuntimeError("injected build failure")

        with monkeypatch.context() as patch:
            patch.setattr(
                usage_snapshot,
                "_normalized_author_pairs",
                fail_author_normalization,
            )
            failed_refresh = refresh_usage_snapshot(db)
        subsequent_refresh = refresh_usage_snapshot(db)

        after = get_usage_report(db, group_by="title", report_period="all")

    assert failed_refresh["available"] is True
    assert failed_refresh["state"] == "error"
    assert subsequent_refresh["available"] is True
    assert subsequent_refresh["state"] == "ready"
    assert after["source"] == "snapshot"
    assert after["groups"] == before["groups"]
    assert after["summary"] == before["summary"]


def test_snapshot_report_uses_archived_checkouts_from_relational_history(file_sessions):
    engine, factory, _database_path = file_sessions
    with factory() as db:
        _record_id, item_id = _populate(db)
        assert refresh_usage_snapshot(db)["available"] is True
        initial = get_usage_report(db, group_by="shelf", report_period="all")
        current_transaction_id = db.execute(
            text("SELECT id FROM circulation_transaction WHERE item_id=:item_id"),
            {"item_id": item_id},
        ).scalar_one()
        assert initial["summary"]["loan_count"] == 1

    with engine.connect() as external:
        external.execute(
            text(
                "CREATE TABLE circulation_transaction_archive "
                "(id INTEGER, item_id INTEGER, checkout_date DATETIME, return_date DATETIME)"
            )
        )
        external.execute(
            text(
                "INSERT INTO circulation_transaction_archive "
                "(id, item_id, checkout_date, return_date) "
                "VALUES (:id, :item_id, :checkout_date, :return_date)"
            ),
            {
                "id": current_transaction_id + 1000,
                "item_id": item_id,
                "checkout_date": datetime.now() - timedelta(days=40),
                "return_date": datetime.now() - timedelta(days=30),
            },
        )
        external.commit()

    with factory() as db:
        unchanged = get_usage_report(db, group_by="shelf", report_period="all")

    assert unchanged["summary"]["loan_count"] == 1
    assert unchanged["groups"][0]["loan_count"] == 1

    with factory() as db:
        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True
        archived_snapshot = get_usage_report(db, group_by="shelf", report_period="all")

    assert archived_snapshot["summary"]["loan_count"] == 2
    assert archived_snapshot["groups"][0]["loan_count"] == 2


def test_custom_period_metric_filter_uses_snapshot_dates(file_sessions, monkeypatch):

    _engine, factory, _database_path = file_sessions
    today = date.today()
    with factory() as db:
        _populate(db)
        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True

        selected = get_usage_report(
            db,
            group_by="title",
            report_period="custom",
            start_date=today - timedelta(days=7),
            end_date=today,
            loan_count_min=1,
        )
        excluded = get_usage_report(
            db,
            group_by="title",
            report_period="custom",
            start_date=today - timedelta(days=2),
            end_date=today,
            loan_count_min=1,
        )

    assert selected["summary"]["loan_count"] == 1
    assert selected["groups"][0]["label"] == "Snapshot title"
    assert excluded["groups"] == []


def test_custom_period_facet_uses_published_snapshot_dates(file_sessions, monkeypatch):

    _engine, factory, _database_path = file_sessions
    today = date.today()
    with factory() as db:
        _populate(db)
        assert refresh_usage_snapshot(db)["available"] is True

        facet = get_usage_facet_options(
            db,
            "author",
            report_period="custom",
            start_date=today - timedelta(days=10),
            end_date=today,
        )

    assert facet["source"] == "snapshot"
    assert {option["label"] for option in facet["options"]} == {"A. Author", "B, Writer"}


def test_current_and_previous_school_year_comparison_uses_snapshot_periods(
    file_sessions, monkeypatch
):

    _engine, factory, _database_path = file_sessions
    with factory() as db:
        _build_comparison_dataset(db)
        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True

        current_window = resolve_report_period(db, "school_year_to_date")
        previous_window = previous_year_window(current_window)
        current_start, current_end = (
            current_window.start_date,
            current_window.end_date_exclusive,
        )
        previous_start, previous_end = (
            previous_window.start_date,
            previous_window.end_date_exclusive,
        )
        current_report = get_usage_report(
            db,
            group_by="title",
            report_period="custom",
            start_date=current_start,
            end_date=current_end - timedelta(days=1),
        )
        previous_report = get_usage_report(
            db,
            group_by="title",
            report_period="custom",
            start_date=previous_start,
            end_date=previous_end - timedelta(days=1),
        )

        comparison = get_usage_comparison(db, group_by="title", limit=10)

    title = next(group for group in comparison["groups"] if group["label"] == "A title")
    expected_current = next(
        group for group in current_report["groups"] if group["key"] == title["key"]
    )
    expected_previous = next(
        group for group in previous_report["groups"] if group["key"] == title["key"]
    )
    assert title["current"]["loan_count"] == expected_current["loan_count"]
    assert title["current"]["copy_count"] == expected_current["copy_count"]
    assert title["previous"]["loan_count"] == expected_previous["loan_count"]
    assert title["previous"]["copy_count"] == expected_previous["copy_count"]
    assert comparison["pagination"]["total"] == 2


def test_default_comparison_uses_snapshot_reference_date(file_sessions, monkeypatch):
    from src.bcd_api.services.report import usage_snapshot

    _engine, factory, _database_path = file_sessions
    frozen_reference = date(2024, 2, 15)
    with factory() as db:
        _build_comparison_dataset(db)
        assert refresh_usage_snapshot(db)["available"] is True
        snapshot_status = usage_snapshot.get_usage_snapshot_status(db)
        monkeypatch.setattr(
            usage_snapshot,
            "get_usage_snapshot_status",
            lambda _db: {**snapshot_status, "reference_date": frozen_reference.isoformat()},
        )

        comparison = get_usage_comparison(db, group_by="title", limit=10)

    assert comparison["current_period"]["observed_at"] == "2024-02-15"
    assert comparison["current_period"]["end_date"] == "2024-02-15"
    assert comparison["previous_period"]["end_date"] == "2023-02-15"


def test_local_commits_stay_invisible_and_refresh_rejects_pending_writes(file_sessions):
    _engine, factory, _database_path = file_sessions
    with factory() as db:
        _populate(db)
        assert refresh_usage_snapshot(db)["available"] is True
        get_usage_report(db, group_by="shelf", report_period="all")
        item = db.query(Item).one()
        item.condition = "damaged"
        db.commit()
        assert (
            get_usage_report(db, group_by="item", report_period="all")["groups"][0]["condition"]
            == "good"
        )

        item.shelf_location = "Uncommitted shelf"
        rejected = refresh_usage_snapshot(db)
        assert rejected["available"] is True
        assert rejected["state"] == "error"
        db.rollback()

        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True


def test_previous_snapshot_schema_requires_explicit_rebuild(file_sessions):
    _engine, factory, _database_path = file_sessions
    with factory() as db:
        _populate(db)
        assert refresh_usage_snapshot(db)["available"] is True
        with usage_analytics_connection(db) as analytics_connection:
            analytics_connection.exec_driver_sql(
                "UPDATE bcd_usage_snapshot_metadata SET schema_version=3 WHERE id=1"
            )
            analytics_connection.commit()

        status = get_usage_snapshot_status(db)
        assert status["available"] is False
        assert status["schema_version"] == 3
        with pytest.raises(RuntimeError, match="analytics database is unavailable"):
            get_usage_report(db, report_period="all")

        refreshed = refresh_usage_snapshot(db)
        assert refreshed["available"] is True
        assert refreshed["schema_version"] == 4
