"""Shared checkout history queries for report and inventory services."""

from datetime import date, datetime, time

from sqlalchemy import DateTime, Integer, column, func, inspect, select, table, union_all
from sqlalchemy.orm import Session

from ...models.circulation import CirculationTransaction

ARCHIVE_TABLE = "circulation_transaction_archive"


def _archive_history_table():
    return table(
        ARCHIVE_TABLE,
        column("id", Integer),
        column("item_id", Integer),
        column("checkout_date", DateTime),
        column("return_date", DateTime),
    )


def _archive_table_exists(db: Session) -> bool:
    return inspect(db.connection()).has_table(ARCHIVE_TABLE)


def has_archived_transactions(db: Session) -> bool:
    """Return whether the optional archive currently contributes report history."""
    if not _archive_table_exists(db):
        return False
    archived = _archive_history_table()
    return db.execute(select(archived.c.id).limit(1)).first() is not None


def archive_cutoff_date(db: Session):
    """Return the oldest checkout date stored in the archive, not live history."""
    if not _archive_table_exists(db):
        return None
    archived = _archive_history_table()
    return db.execute(select(func.min(archived.c.checkout_date))).scalar()


def circulation_history_subquery(db: Session):
    """Combine checkout rows and deduplicate copied archive rows by transaction id."""
    current = select(
        CirculationTransaction.id.label("id"),
        CirculationTransaction.item_id.label("item_id"),
        CirculationTransaction.checkout_date.label("checkout_date"),
        CirculationTransaction.return_date.label("return_date"),
    )
    if _archive_table_exists(db):
        archived = _archive_history_table()
        rows = union_all(
            current,
            select(
                archived.c.id,
                archived.c.item_id,
                archived.c.checkout_date,
                archived.c.return_date,
            ),
        )
    else:
        rows = current

    combined = rows.subquery("circulation_history_rows")
    return (
        select(
            combined.c.id,
            func.min(combined.c.item_id).label("item_id"),
            func.min(combined.c.checkout_date).label("checkout_date"),
            func.max(combined.c.return_date).label("return_date"),
        )
        .group_by(combined.c.id)
        .subquery("circulation_history")
    )


def loan_counts_by_item(
    db: Session,
    *,
    start_date: date | None = None,
    end_date_exclusive: date | None = None,
    start_at: datetime | None = None,
    end_at_exclusive: datetime | None = None,
):
    """Return distinct checkout-event counts and last checkout per item."""
    history = circulation_history_subquery(db)
    query = db.query(
        history.c.item_id,
        func.count(history.c.id).label("loan_count"),
        func.max(history.c.checkout_date).label("last_checkout"),
    )
    if start_at is not None:
        query = query.filter(history.c.checkout_date >= start_at)
    elif start_date is not None:
        query = query.filter(history.c.checkout_date >= datetime.combine(start_date, time.min))
    if end_at_exclusive is not None:
        query = query.filter(history.c.checkout_date < end_at_exclusive)
    elif end_date_exclusive is not None:
        query = query.filter(
            history.c.checkout_date < datetime.combine(end_date_exclusive, time.min)
        )
    return query.group_by(history.c.item_id).subquery("report_item_loan_counts")
