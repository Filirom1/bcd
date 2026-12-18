"""Durable SQLite read model for usage reports.

The ordinary SQLite tables remain authoritative. Reports may read the last
atomically published snapshot; only an explicit refresh rebuilds it.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from ...core.config import settings
from ..circulation.history import ARCHIVE_TABLE
from .periods import (
    ReportPeriodWindow,
    get_academic_year_start_month,
    resolve_report_period,
)
from .scope import ELIGIBLE_STATUSES
from .usage._common import (
    MISSING_KEY,
    SEARCH_FIELD_SOURCES,
    _authors,
    _date_bound,
    normalize_exact_text,
    normalize_label,
    normalize_search_text,
)

logger = logging.getLogger(__name__)
_ANALYTICS_ENGINES: dict[str, Any] = {}
_ANALYTICS_ENGINE_LOCK = Lock()
_SNAPSHOT_REFRESH_LOCK = Lock()

TABLE_NAME = "bcd_usage_facts"
TITLE_COUNTS_TABLE = "bcd_usage_title_counts"
LOAN_DATES_TABLE = "bcd_usage_loan_dates"
AGE_LOAN_DATES_TABLE = "bcd_usage_age_loan_dates"
METADATA_TABLE = "bcd_usage_snapshot_metadata"
SCHEMA_VERSION = 7
_BUILD_SUFFIX = "_building"


INDEXED_FACT_COLUMNS = (
    "title_id",
    "shelf_key",
    "medium_type_key",
    "target_audience_key",
    "level_key",
    "collection_key",
    "language_key",
    "condition",
    "status",
    "publication_year",
    "acquisition_date",
)

_FACT_COLUMNS = (
    "item_pk",
    "barcode",
    "title_id",
    "title",
    "series_number",
    "authors_json",
    "author_pairs_json",
    "shelf",
    "shelf_key",
    "medium_type",
    "medium_type_key",
    "target_audience",
    "target_audience_key",
    "level",
    "level_key",
    "collection",
    "collection_key",
    "search_text",
    "search_fields_json",
    "search_fields_equal_json",
    "search_fields_exact_json",
    "publication_year",
    "language",
    "language_key",
    "condition",
    "status",
    "last_inventoried_at",
    "crew_score",
    "acquisition_date",
    "loans_all",
    "last_all",
    "loans_365d",
    "last_365d",
    "loans_730d",
    "last_730d",
    "loans_school_year_to_date",
    "last_school_year_to_date",
)


def _database_paths(db: Session) -> tuple[str, str] | None:
    """Return file-backed source and analytics SQLite paths."""
    bind = db.get_bind()
    if bind.dialect.name != "sqlite":
        return None
    source_url = getattr(getattr(bind, "engine", bind), "url", None)
    if source_url is None:
        return None
    database = source_url.database
    query = source_url.query
    if (
        not database
        or ":memory:" in database
        or "mode=memory" in database
        or query.get("mode") == "memory"
    ):
        return None
    analytics_url = make_url(settings.analytics_database_url)
    if analytics_url.get_backend_name() != "sqlite" or not analytics_url.database:
        return None
    source_path = str(Path(database).resolve())
    analytics_path = str(Path(analytics_url.database).resolve())
    if source_path == analytics_path:
        return None
    return source_path, analytics_path


def _analytics_engine(url: str):
    with _ANALYTICS_ENGINE_LOCK:
        if url in _ANALYTICS_ENGINES:
            return _ANALYTICS_ENGINES[url]
    database_url = make_url(url)
    database_path = database_url.database
    if database_path and database_path != ":memory:":
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False, "timeout": 5},
        poolclass=QueuePool,
        pool_size=4,
        max_overflow=0,
        pool_timeout=5,
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def configure_analytics_connection(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA temp_store=MEMORY")
        connection.create_function(
            "bcd_usage_normalize", 1, _normalized_or_missing, deterministic=True
        )
        cursor.close()

    with _ANALYTICS_ENGINE_LOCK:
        existing = _ANALYTICS_ENGINES.setdefault(url, engine)
    if existing is not engine:
        engine.dispose()
    return existing


def close_usage_analytics_engines() -> None:
    """Dispose cached analytics pools during test teardown or application shutdown."""
    with _ANALYTICS_ENGINE_LOCK:
        engines = tuple(_ANALYTICS_ENGINES.values())
        _ANALYTICS_ENGINES.clear()
    for engine in engines:
        engine.dispose()


def _sqlite_url(path: str) -> URL:
    return URL.create("sqlite", database=path)


@contextmanager
def usage_analytics_connection(db: Session):
    """Yield a bounded-pool connection to the independent analytics database."""
    paths = _database_paths(db)
    if paths is None:
        yield None
        return
    analytics_path = paths[1]
    with _analytics_engine(
        _sqlite_url(analytics_path).render_as_string(hide_password=False)
    ).connect() as connection:
        yield connection


def _has_snapshot(connection: Any) -> bool:
    return bool(
        connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (TABLE_NAME,),
        ).first()
    )


def _column_type(name: str) -> str:
    if name in {
        "item_pk",
        "title_id",
        "publication_year",
        "crew_score",
        "loans_all",
        "loans_365d",
        "loans_730d",
        "loans_school_year_to_date",
    }:
        return "INTEGER"
    return "TEXT"


def _ensure_schema(connection: Any) -> None:
    columns = ", ".join(f'"{name}" {_column_type(name)}' for name in _FACT_COLUMNS)
    connection.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {TABLE_NAME} ({columns}, PRIMARY KEY (item_pk))"
    )
    connection.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {LOAN_DATES_TABLE} "
        "(item_pk INTEGER NOT NULL, checkout_date TEXT NOT NULL)"
    )
    connection.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {AGE_LOAN_DATES_TABLE} "
        "(item_pk INTEGER NOT NULL, reader_age INTEGER, checkout_date TEXT NOT NULL)"
    )
    connection.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {TITLE_COUNTS_TABLE} "
        "(title_id INTEGER PRIMARY KEY, copy_count INTEGER NOT NULL)"
    )
    connection.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {METADATA_TABLE} ("
        "id INTEGER PRIMARY KEY CHECK (id=1), schema_version INTEGER NOT NULL, "
        "built_at TEXT NOT NULL, reference_date TEXT NOT NULL, "
        "row_count INTEGER NOT NULL, checkout_count INTEGER NOT NULL, "
        "eligible_copy_count INTEGER NOT NULL, excluded_copy_count INTEGER NOT NULL, "
        "non_loanable_count INTEGER NOT NULL, in_repair_count INTEGER NOT NULL, "
        "lost_count INTEGER NOT NULL, withdrawn_count INTEGER NOT NULL)"
    )


def _archive_present(raw: sqlite3.Connection) -> bool:
    return bool(
        raw.execute(
            "SELECT 1 FROM source.sqlite_master WHERE type='table' AND name=?",
            (ARCHIVE_TABLE,),
        ).fetchone()
    )


def _get_inventory_counts(connection: Any) -> dict[str, int]:
    result = {
        "eligible_copy_count": 0,
        "excluded_copy_count": 0,
        "non_loanable_count": 0,
        "in_repair_count": 0,
        "lost_count": 0,
        "withdrawn_count": 0,
    }
    rows = connection.exec_driver_sql(
        "SELECT status, loanable, COUNT(id) AS copy_count FROM source.item "
        "GROUP BY status, loanable"
    )
    for status, loanable, count in rows:
        count = int(count)
        if bool(loanable) and status in ELIGIBLE_STATUSES:
            result["eligible_copy_count"] += count
        else:
            result["excluded_copy_count"] += count
        if not bool(loanable):
            result["non_loanable_count"] += count
        if status == "in_repair":
            result["in_repair_count"] += count
        elif status == "lost":
            result["lost_count"] += count
        elif status == "withdrawn":
            result["withdrawn_count"] += count
    return result


def _period_windows(db: Session, observed_on: date) -> dict[str, ReportPeriodWindow]:
    """Resolve all pre-aggregated snapshot windows through the canonical resolver."""
    academic_start_month = get_academic_year_start_month(db)
    presets = {
        "365d": "last_365_days",
        "730d": "last_730_days",
        "school_year_to_date": "school_year_to_date",
    }
    return {
        key: resolve_report_period(
            db,
            preset,
            observed_at=observed_on,
            _academic_year_start_month=academic_start_month,
        )
        for key, preset in presets.items()
    }


def _normalized_or_missing(value: str | None) -> str:
    key = normalize_label(value)
    return key or MISSING_KEY


def _normalized_author_pairs(raw: str | None) -> str:
    return json.dumps(
        [{"key": normalize_label(label), "label": label} for label in _authors(raw)],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _normalized_search_index(*values: str | None) -> str:
    searchable_values = []
    for value in values:
        if not value:
            continue
        try:
            decoded = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            decoded = None
        if isinstance(decoded, list):
            searchable_values.extend(str(entry) for entry in decoded if entry is not None)
        else:
            searchable_values.append(str(value))
    return normalize_search_text(" ".join(searchable_values))


def _normalized_search_values(
    normalizer: Any, *values: str | None
) -> str:
    searchable_values = []
    seen: set[str] = set()
    for value in values:
        if not value:
            continue
        try:
            decoded = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            decoded = None
        entries = decoded if isinstance(decoded, list) else [value]
        for entry in entries:
            if entry is None:
                continue
            normalized = normalizer(str(entry))
            if normalized and normalized not in seen:
                searchable_values.append(normalized)
                seen.add(normalized)
    return json.dumps(searchable_values, ensure_ascii=False, separators=(",", ":"))


def _normalized_search_equal_values(*values: str | None) -> str:
    return _normalized_search_values(normalize_search_text, *values)


def _normalized_search_exact_values(*values: str | None) -> str:
    return _normalized_search_values(normalize_exact_text, *values)


def _build_snapshot(
    db: Session,
    connection: Any,
    raw: sqlite3.Connection,
    source_path: str,
) -> dict[str, Any]:
    if db.new or db.dirty or db.deleted:
        raise RuntimeError("Cannot refresh the usage snapshot with pending ORM writes")

    raw.execute("ATTACH DATABASE ? AS source", (source_path,))
    try:
        return _build_attached_snapshot(db, connection, raw)
    finally:
        if raw.in_transaction:
            connection.rollback()
        raw.execute("DETACH DATABASE source")


def _build_attached_snapshot(
    db: Session,
    connection: Any,
    raw: sqlite3.Connection,
) -> dict[str, Any]:
    with connection.begin():
        return _build_attached_snapshot_in_transaction(db, connection, raw)


def _build_attached_snapshot_in_transaction(
    db: Session,
    connection: Any,
    raw: sqlite3.Connection,
) -> dict[str, Any]:
    # Keep normalization identical to the report contract.
    raw.create_function("bcd_usage_normalize", 1, _normalized_or_missing, deterministic=True)
    raw.create_function("bcd_usage_author_pairs", 1, _normalized_author_pairs, deterministic=True)
    raw.create_function("bcd_usage_search_index", -1, _normalized_search_index, deterministic=True)
    raw.create_function(
        "bcd_usage_search_equal_values",
        -1,
        _normalized_search_equal_values,
        deterministic=True,
    )
    raw.create_function(
        "bcd_usage_search_exact_values",
        -1,
        _normalized_search_exact_values,
        deterministic=True,
    )

    _ensure_schema(connection)
    reference_date = date.today()
    windows = _period_windows(db, reference_date)
    state = _get_inventory_counts(connection)
    build_facts = TABLE_NAME + _BUILD_SUFFIX
    build_dates = LOAN_DATES_TABLE + _BUILD_SUFFIX
    build_age_dates = AGE_LOAN_DATES_TABLE + _BUILD_SUFFIX
    build_title_counts = TITLE_COUNTS_TABLE + _BUILD_SUFFIX
    for table in (build_facts, build_dates, build_age_dates, build_title_counts):
        connection.exec_driver_sql(f"DROP TABLE IF EXISTS main.{table}")
    column_defs = ", ".join(f'"{name}" {_column_type(name)}' for name in _FACT_COLUMNS)
    connection.exec_driver_sql(f"CREATE TABLE {build_facts} ({column_defs}, PRIMARY KEY (item_pk))")
    connection.exec_driver_sql(
        f"CREATE TABLE {build_dates} (item_pk INTEGER NOT NULL, checkout_date TEXT NOT NULL)"
    )
    connection.exec_driver_sql(
        f"CREATE TABLE {build_age_dates} "
        "(item_pk INTEGER NOT NULL, reader_age INTEGER, checkout_date TEXT NOT NULL)"
    )
    connection.exec_driver_sql(
        f"CREATE TABLE {build_title_counts} "
        "(title_id INTEGER PRIMARY KEY, copy_count INTEGER NOT NULL)"
    )

    loan_selects = [
        "COUNT(id) AS loans_all",
        "MAX(checkout_date) AS last_all",
    ]
    parameters: list[str] = []
    for name, window in windows.items():
        start_bound = _date_bound(window.start_date)
        end_bound = _date_bound(window.end_date_exclusive)
        loan_selects.extend(
            [
                "SUM(CASE WHEN checkout_date >= ? AND checkout_date < ? THEN 1 ELSE 0 END) "
                f"AS loans_{name}",
                "MAX(CASE WHEN checkout_date >= ? AND checkout_date < ? "
                f"THEN checkout_date END) AS last_{name}",
            ]
        )
        parameters.extend([start_bound, end_bound, start_bound, end_bound])
    archive_exists = _archive_present(raw)
    history_selects = [
        "SELECT id, item_id, borrower_id, checkout_date FROM source.circulation_transaction"
    ]
    if archive_exists:
        archive_columns = {
            row[1] for row in raw.execute(f"PRAGMA source.table_info({ARCHIVE_TABLE})")
        }
        archive_borrower_id = "borrower_id" if "borrower_id" in archive_columns else "NULL"
        history_selects.append(
            f"SELECT id, item_id, {archive_borrower_id} AS borrower_id, checkout_date "
            f"FROM source.{ARCHIVE_TABLE}"
        )
    history_cte = (
        "WITH history_rows AS ("
        + " UNION ALL ".join(history_selects)
        + "), history_deduplicated AS ("
        "SELECT id, MIN(item_id) AS item_id, MIN(borrower_id) AS borrower_id, "
        "MIN(checkout_date) AS checkout_date FROM history_rows GROUP BY id) "
    )
    connection.exec_driver_sql(
        history_cte + f"INSERT INTO {build_dates} (item_pk, checkout_date) "
        "SELECT item_id, CAST(checkout_date AS TEXT) FROM history_deduplicated "
        "WHERE item_id IS NOT NULL AND checkout_date IS NOT NULL"
    )
    age_at_checkout = (
        "CAST(c.average_age AS INTEGER) - ("
        "CAST(strftime('%Y', ?) AS INTEGER) - CAST(strftime('%Y', h.checkout_date) AS INTEGER) - "
        "CASE WHEN strftime('%m-%d', ?) < strftime('%m-%d', h.checkout_date) "
        "THEN 1 ELSE 0 END)"
    )
    connection.exec_driver_sql(
        history_cte
        + f"INSERT INTO {build_age_dates} (item_pk, reader_age, checkout_date) "
        + f"SELECT h.item_id, CASE WHEN c.average_age IS NULL THEN NULL ELSE {age_at_checkout} END, "
        "CAST(h.checkout_date AS TEXT) FROM history_deduplicated AS h "
        "LEFT JOIN source.borrower AS b ON b.id=h.borrower_id "
        'LEFT JOIN source."class" AS c ON c.id=b.class_id '
        "WHERE h.item_id IS NOT NULL AND h.checkout_date IS NOT NULL",
        (reference_date.isoformat(), reference_date.isoformat()),
    )
    loan_cte = (
        history_cte
        + ", "
        + "loan_rollup AS (SELECT item_id, "
        + ", ".join(loan_selects)
        + " FROM history_deduplicated GROUP BY item_id) "
    )
    search_field_values = ", ".join(
        f"'{field}', bcd_usage_search_index({', '.join(sources)})"
        for field, sources in SEARCH_FIELD_SOURCES.items()
    )
    equal_search_field_values = ", ".join(
        f"'{field}', json(bcd_usage_search_equal_values({', '.join(sources)}))"
        for field, sources in SEARCH_FIELD_SOURCES.items()
    )
    exact_search_field_values = ", ".join(
        f"'{field}', json(bcd_usage_search_exact_values({', '.join(sources)}))"
        for field, sources in SEARCH_FIELD_SOURCES.items()
    )
    search_index_sources = ", ".join(
        source
        for field, sources in SEARCH_FIELD_SOURCES.items()
        if field != "status"
        for source in sources
    )
    select_facts = [
        "i.id",
        "i.item_id",
        "b.id",
        "b.title",
        "b.series_number",
        "b.authors",
        "bcd_usage_author_pairs(b.authors)",
        "i.shelf_location",
        "bcd_usage_normalize(i.shelf_location)",
        "b.medium_type",
        "bcd_usage_normalize(b.medium_type)",
        "b.target_audience",
        "bcd_usage_normalize(b.target_audience)",
        "b.level",
        "bcd_usage_normalize(b.level)",
        "b.collection",
        "bcd_usage_normalize(b.collection)",
        f"bcd_usage_search_index({search_index_sources})",
        f"json_object({search_field_values})",
        f"json_object({equal_search_field_values})",
        f"json_object({exact_search_field_values})",
        "b.publication_year",
        "b.language",
        "bcd_usage_normalize(b.language)",
        "i.condition",
        "i.status",
        "i.last_inventoried_at",
        (
            "CASE WHEN i.acquisition_date < '"
            + (reference_date - timedelta(days=1095)).isoformat()
            + "' THEN 3 WHEN i.acquisition_date < '"
            + (reference_date - timedelta(days=730)).isoformat()
            + "' THEN 2 WHEN i.acquisition_date < '"
            + (reference_date - timedelta(days=365)).isoformat()
            + "' THEN 1 ELSE 0 END "
            "+ CASE WHEN i.condition='damaged' THEN 2 ELSE 0 END "
            "+ CASE WHEN lower(COALESCE(b.medium_type, '')) LIKE '%document%' "
            "AND ("
            + str(reference_date.year)
            + "-b.publication_year)>10 THEN 2 WHEN lower(COALESCE(b.medium_type, '')) "
            "LIKE '%document%' AND ("
            + str(reference_date.year)
            + "-b.publication_year)>5 THEN 1 ELSE 0 END "
            "+ CASE WHEN COALESCE(l.loans_all, 0)=0 THEN 2 "
            "WHEN l.loans_all=1 THEN 1 ELSE 0 END"
        ),
        "i.acquisition_date",
        "COALESCE(l.loans_all, 0)",
        "l.last_all",
    ]
    for name in windows:
        select_facts.extend([f"COALESCE(l.loans_{name}, 0)", f"l.last_{name}"])
    status_placeholders = ", ".join("?" for _ in ELIGIBLE_STATUSES)
    insert_sql = (
        loan_cte
        + f"INSERT INTO {build_facts} SELECT "
        + ", ".join(select_facts)
        + " FROM source.item AS i JOIN source.bibliographic_record AS b "
        "ON b.id=i.bibliographic_record_id "
        "LEFT JOIN loan_rollup AS l ON l.item_id=i.id "
        f"WHERE i.loanable=1 AND i.status IN ({status_placeholders}) "
        "ORDER BY i.item_id"
    )
    connection.exec_driver_sql(insert_sql, (*parameters, *ELIGIBLE_STATUSES))
    connection.exec_driver_sql(
        f"INSERT INTO {build_title_counts} "
        f"SELECT title_id, COUNT(*) AS copy_count FROM {build_facts} GROUP BY title_id"
    )
    copy_and_loan_counts = connection.exec_driver_sql(
        f"SELECT COUNT(*), COALESCE(SUM(loans_all),0) FROM {build_facts}"
    ).one()

    # Publish facts and their helper tables together so readers never observe
    # a partially built generation.
    for table in (TABLE_NAME, LOAN_DATES_TABLE, AGE_LOAN_DATES_TABLE, TITLE_COUNTS_TABLE):
        connection.exec_driver_sql(f"DROP TABLE {table}")
    for staging, target in (
        (build_facts, TABLE_NAME),
        (build_dates, LOAN_DATES_TABLE),
        (build_age_dates, AGE_LOAN_DATES_TABLE),
        (build_title_counts, TITLE_COUNTS_TABLE),
    ):
        connection.exec_driver_sql(f"ALTER TABLE {staging} RENAME TO {target}")
    connection.exec_driver_sql(
        f"CREATE INDEX ix_{AGE_LOAN_DATES_TABLE}_age_item_date "
        f"ON {AGE_LOAN_DATES_TABLE} (reader_age, item_pk, checkout_date)"
    )
    connection.exec_driver_sql(
        f"CREATE INDEX ix_{AGE_LOAN_DATES_TABLE}_date_age_item "
        f"ON {AGE_LOAN_DATES_TABLE} (checkout_date, reader_age, item_pk)"
    )
    connection.exec_driver_sql(
        f"CREATE INDEX ix_{LOAN_DATES_TABLE}_item_date "
        f"ON {LOAN_DATES_TABLE} (item_pk, checkout_date)"
    )
    connection.exec_driver_sql(
        f"CREATE INDEX ix_{LOAN_DATES_TABLE}_date_item "
        f"ON {LOAN_DATES_TABLE} (checkout_date, item_pk)"
    )
    for column in INDEXED_FACT_COLUMNS:
        connection.exec_driver_sql(
            f"CREATE INDEX ix_{TABLE_NAME}_{column} ON {TABLE_NAME} ({column})"
        )

    snapshot = {
        "available": True,
        "built_at": datetime.now().astimezone().isoformat(timespec="microseconds"),
        "reference_date": reference_date.isoformat(),
        "state": "ready",
        "schema_version": SCHEMA_VERSION,
        "row_count": int(copy_and_loan_counts[0]),
        "eligible_copy_count": int(copy_and_loan_counts[0]),
        "checkout_count": int(copy_and_loan_counts[1]),
        **state,
    }
    connection.exec_driver_sql(
        f"INSERT OR REPLACE INTO {METADATA_TABLE} "
        "(id, schema_version, built_at, reference_date, row_count, checkout_count, "
        "eligible_copy_count, excluded_copy_count, non_loanable_count, in_repair_count, "
        "lost_count, withdrawn_count) "
        "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            SCHEMA_VERSION,
            snapshot["built_at"],
            snapshot["reference_date"],
            snapshot["row_count"],
            snapshot["checkout_count"],
            snapshot["eligible_copy_count"],
            snapshot["excluded_copy_count"],
            snapshot["non_loanable_count"],
            snapshot["in_repair_count"],
            snapshot["lost_count"],
            snapshot["withdrawn_count"],
        ),
    )
    return snapshot


def _public_status(state: dict[str, Any]) -> dict[str, Any]:
    available = bool(state.get("available"))
    return {
        "available": available,
        "built_at": state.get("built_at"),
        "reference_date": state.get("reference_date"),
        "state": state.get("state", "ready" if available else "refresh_required"),
        "schema_version": int(state.get("schema_version", SCHEMA_VERSION)),
        "row_count": int(state.get("row_count", 0)),
        "eligible_copy_count": int(state.get("eligible_copy_count", 0)),
        "checkout_count": int(state.get("checkout_count", 0)),
    }


def get_usage_snapshot_status(db: Session, *, refresh: bool = False) -> dict[str, Any]:
    """Return persisted analytics status; only explicit refresh rebuilds the database."""
    paths = _database_paths(db)
    if paths is None:
        return _public_status({"available": False})
    if not refresh and not Path(paths[1]).exists():
        return _public_status({"available": False})
    engine = _analytics_engine(_sqlite_url(paths[1]).render_as_string(hide_password=False))
    with engine.connect() as connection:
        if refresh:
            with _SNAPSHOT_REFRESH_LOCK:
                raw = connection.connection.driver_connection
                try:
                    status = _build_snapshot(db, connection, raw, paths[0])
                    return _public_status(status)
                except (SQLAlchemyError, sqlite3.Error, OSError, RuntimeError, ValueError):
                    connection.rollback()
                    logger.exception("Could not build the independent usage analytics database")
                    prior = _read_snapshot_status(connection)
                    prior["state"] = "error"
                    return _public_status(prior)
        return _public_status(_read_snapshot_status(connection))


def _read_snapshot_status(connection: Any) -> dict[str, Any]:
    if not _has_snapshot(connection):
        return {"available": False, "state": "refresh_required"}
    row = connection.exec_driver_sql(
        f"SELECT schema_version, built_at, reference_date, row_count, checkout_count, "
        f"eligible_copy_count, excluded_copy_count, non_loanable_count, in_repair_count, "
        f"lost_count, withdrawn_count FROM {METADATA_TABLE} WHERE id=1"
    ).first()
    if row is None:
        return {"available": False, "state": "refresh_required"}
    return {
        "available": int(row[0]) == SCHEMA_VERSION,
        "schema_version": int(row[0]),
        "built_at": row[1],
        "reference_date": row[2],
        "row_count": int(row[3]),
        "checkout_count": int(row[4]),
        "eligible_copy_count": int(row[5]),
        "excluded_copy_count": int(row[6]),
        "non_loanable_count": int(row[7]),
        "in_repair_count": int(row[8]),
        "lost_count": int(row[9]),
        "withdrawn_count": int(row[10]),
        "state": "ready" if int(row[0]) == SCHEMA_VERSION else "error",
    }


def refresh_usage_snapshot(db: Session) -> dict[str, Any]:
    """Atomically rebuild the durable read model from authoritative SQLite tables."""
    return get_usage_snapshot_status(db, refresh=True)


def _read_inventory_metadata(connection: Any) -> dict[str, int]:
    """Read whole-inventory and exclusion counts from the published snapshot."""
    row = connection.exec_driver_sql(
        f"SELECT eligible_copy_count, excluded_copy_count, non_loanable_count, "
        f"in_repair_count, lost_count, withdrawn_count FROM {METADATA_TABLE} WHERE id=1"
    ).one()
    return {
        "eligible_copy_count": int(row[0]),
        "excluded_copy_count": int(row[1]),
        "non_loanable_count": int(row[2]),
        "in_repair_count": int(row[3]),
        "lost_count": int(row[4]),
        "withdrawn_count": int(row[5]),
    }
