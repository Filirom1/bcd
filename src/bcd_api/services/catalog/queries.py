"""Queries module for the catalog domain."""

import logging
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session, joinedload

from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.shared.constants import IDFormat

from ._validation import require_item, require_record
from .cql import compile_catalog_cql

logger = logging.getLogger(__name__)


def search_catalog_cql(
    db: Session,
    cql: str | None,
    *,
    limit: int = 50,
    offset: int = 0,
) -> Tuple[List[BibliographicRecord], int]:
    """Search notices with CQL, including scoped notice and physical-item fields."""
    settings = db.query(SystemSettings).first()
    predicate = compile_catalog_cql(
        cql,
        db=db,
        barcode_prefix=settings.item_barcode_prefix if settings else ".",
        item_id_validation_regex=settings.id_validation_regex if settings else r"^\d{1,6}$",
        language=settings.language if settings else "fr",
    )
    query = db.query(BibliographicRecord)
    if predicate is not None:
        query = query.filter(predicate)
    total = query.count()
    records = (
        query.order_by(BibliographicRecord.title, BibliographicRecord.id)
        .limit(limit)
        .offset(offset)
        .all()
    )
    return records, total


def get_bibliographic_record(db: Session, record_id: int) -> BibliographicRecord:
    """Retrieve bibliographic record by ID."""
    return require_record(db, record_id)


def get_bibliographic_record_with_counts(db: Session, record_id: int) -> BibliographicRecord:
    """Retrieve bibliographic record by ID and compute the real total_items."""
    record = require_record(db, record_id)
    record.total_items = db.query(Item).filter(Item.bibliographic_record_id == record_id).count()
    return record


def get_bibliographic_records_with_counts(db: Session, record_ids: list[int]):
    """Batch-load existing notices in request order with their copy counts."""
    records = db.query(BibliographicRecord).filter(BibliographicRecord.id.in_(record_ids)).all()
    counts = dict(
        db.query(Item.bibliographic_record_id, func.count(Item.id))
        .filter(Item.bibliographic_record_id.in_(record_ids))
        .group_by(Item.bibliographic_record_id)
        .all()
    )
    records_by_id = {record.id: record for record in records}
    ordered_records = []
    for record_id in record_ids:
        record = records_by_id.get(record_id)
        if record is None:
            continue
        record.total_items = counts.get(record_id, 0)
        ordered_records.append(record)
    return ordered_records


def get_item(db: Session, item_id: str) -> Item:
    """Retrieve single item by ID."""
    return require_item(db, item_id)


def get_items_for_bibliographic_record(db: Session, bibliographic_record_id: int) -> list[dict]:
    """Get all items for a bibliographic record with optimized circulation details."""
    items = db.query(Item).filter(Item.bibliographic_record_id == bibliographic_record_id).all()

    item_ids = [item.id for item in items]
    active_loans_map = {}

    if item_ids:
        from ...models.circulation import CirculationTransaction
        from ..circulation.query_filters import active_loan_predicate

        active_loans = (
            db.query(CirculationTransaction)
            .filter(and_(CirculationTransaction.item_id.in_(item_ids), active_loan_predicate()))
            .options(joinedload(CirculationTransaction.borrower))
            .all()
        )
        active_loans_map = {loan.item_id: loan for loan in active_loans}

    result = []
    for item in items:
        item_dict = {
            "id": item.id,
            "item_id": item.item_id,
            "call_number": item.call_number,
            "shelf_location": item.shelf_location,
            "status": item.status,
            "condition": item.condition,
            "loanable": item.loanable,
            "acquisition_date": item.acquisition_date,
            "funding_source": item.funding_source,
            "current_loan": None,
        }

        if item.status == "on_loan" and item.id in active_loans_map:
            from ..circulation import policy as circ_policy

            active_loan = active_loans_map[item.id]
            is_overdue_val = circ_policy.is_overdue(active_loan.due_date, date.today())
            days_overdue_val = circ_policy.overdue_days(active_loan.due_date, date.today())
            item_dict["current_loan"] = {
                "borrower_id": active_loan.borrower.borrower_id,
                "borrower_name": active_loan.borrower.full_name,
                "due_date": active_loan.due_date.strftime("%d/%m/%Y"),
                "is_overdue": is_overdue_val,
                "days_overdue": days_overdue_val,
            }

        result.append(item_dict)

    return result


def get_available_item_ids(
    db: Session, count: int = 30, start_from: Optional[str] = None, contiguous: bool = True
) -> Dict[str, Any]:
    """Generate available sequential/isolated item IDs that are not in use."""
    from ..settings_service import get_settings

    settings = get_settings(db)

    if count < 1 or count > 1000:
        raise ValueError("Count must be between 1 and 1000")

    if settings.id_format == IDFormat.NUMERIC.value:
        rows = db.query(Item.item_id).all()
        used_ids = set()
        for (iid,) in rows:
            try:
                n = int(iid)
                if n > 0:
                    used_ids.add(n)
            except (ValueError, TypeError):
                pass

        if start_from:
            try:
                start_point = int(start_from)
            except ValueError:
                raise ValueError(f"Invalid start_from value for numeric format: {start_from}")
        else:
            start_point = 1

        ids = []
        candidate = start_point

        if contiguous:
            while len(ids) < count:
                all_free = True
                for offset in range(count - len(ids)):
                    if (candidate + offset) in used_ids:
                        all_free = False
                        candidate = candidate + offset + 1
                        break

                if all_free:
                    for offset in range(count - len(ids)):
                        ids.append(str(candidate + offset))
                    break
        else:
            while len(ids) < count:
                if candidate not in used_ids:
                    ids.append(str(candidate))
                candidate += 1

        return {
            "start_id": ids[0],
            "end_id": ids[-1],
            "ids": ids,
            "count": count,
            "id_format": settings.id_format,
            "contiguous": contiguous,
        }

    else:
        raise NotImplementedError(
            "Alphanumeric ID generation not yet implemented. "
            "Please set id_format to 'numeric' in system settings."
        )


def get_shelf_locations(db: Session) -> list[str]:
    """Returns distinct non-empty shelf_location values, sorted."""
    results = (
        db.query(Item.shelf_location)
        .filter(Item.shelf_location.isnot(None), Item.shelf_location != "")
        .distinct()
        .order_by(Item.shelf_location)
        .all()
    )
    return [r[0] for r in results]
