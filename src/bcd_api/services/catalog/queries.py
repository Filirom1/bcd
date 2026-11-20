"""Queries module for the catalog domain."""

import logging
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, column, false, func, or_, select, table, text
from sqlalchemy.orm import Session, joinedload

from src.bcd_api.core.catalog_search import CATALOG_FTS_TABLE
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.models.hold import Hold
from src.bcd_api.models.item import Item
from src.bcd_api.models.system_settings import SystemSettings
from src.shared.constants import IDFormat

from ._validation import item_id_search_values, require_item, require_record

logger = logging.getLogger(__name__)


def _fold_search_accents(value: str) -> str:
    value = value.casefold()
    value = "".join(
        character
        for character in unicodedata.normalize("NFD", value)
        if unicodedata.category(character) != "Mn"
    )
    return value.replace("œ", "oe").replace("æ", "ae")


def _quote_fts_phrase(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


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


def search_bibliographic_records(
    db: Session,
    q: Optional[str] = None,
    title: Optional[str] = None,
    author: Optional[str] = None,
    isbn: Optional[str] = None,
    level: Optional[str] = None,
    language: Optional[str] = None,
    target_audience: Optional[str] = None,
    medium_type: Optional[str] = None,
    available_only: Optional[bool] = None,
    borrowed_only: Optional[bool] = None,
    has_holds: Optional[bool] = None,
    shelf_location: Optional[str] = None,
    status: Optional[str] = None,
    condition: Optional[str] = None,
    loanable: Optional[bool] = None,
    acquired_before: Optional[date] = None,
    acquired_after: Optional[date] = None,
    publication_year_min: Optional[int] = None,
    publication_year_max: Optional[int] = None,
    limit: int = 50,
    offset: int = 0,
) -> Tuple[List[BibliographicRecord], int]:
    """Search bibliographic records with filters."""
    query = db.query(BibliographicRecord)

    if q:
        from sqlalchemy import exists

        settings = db.query(SystemSettings).first()
        prefix = (settings.item_barcode_prefix if settings else ".").strip()
        normalized_query = q.strip()
        item_search_terms = item_id_search_values(normalized_query, prefix)

        if prefix and normalized_query.startswith(prefix) and len(normalized_query) > len(prefix):
            query = query.filter(
                exists().where(
                    and_(
                        Item.bibliographic_record_id == BibliographicRecord.id,
                        Item.item_id.in_(item_search_terms),
                    )
                )
            )
        else:
            search_term = f"%{normalized_query}%"

            if len(normalized_query) >= 3:
                folded_query = _fold_search_accents(normalized_query)
                fts_table = table(CATALOG_FTS_TABLE, column("rowid"))
                matching_record_ids = (
                    select(fts_table.c.rowid)
                    .where(text(f"{CATALOG_FTS_TABLE} MATCH :fts_query"))
                    .params(fts_query=_quote_fts_phrase(folded_query))
                )
                search_conditions = [BibliographicRecord.id.in_(matching_record_ids)]
            else:
                search_conditions = [false()]

            if normalized_query.isdigit():
                search_conditions.append(BibliographicRecord.isbn.like(search_term))
            else:
                search_conditions.append(BibliographicRecord.isbn.ilike(search_term))

            if normalized_query.isdigit():
                search_conditions.append(BibliographicRecord.id == int(normalized_query))

            search_conditions.append(
                exists().where(
                    and_(
                        Item.bibliographic_record_id == BibliographicRecord.id,
                        or_(*(Item.item_id.ilike(f"%{term}%") for term in item_search_terms)),
                    )
                )
            )
            query = query.filter(or_(*search_conditions))

    if title:
        query = query.filter(BibliographicRecord.title.ilike(f"%{title}%"))

    if author:
        query = query.filter(BibliographicRecord.authors.ilike(f"%{author}%"))

    if isbn:
        query = query.filter(BibliographicRecord.isbn == isbn)

    if level:
        query = query.filter(BibliographicRecord.level == level)

    if language:
        query = query.filter(BibliographicRecord.language == language)

    if target_audience:
        query = query.filter(BibliographicRecord.target_audience == target_audience)

    if medium_type:
        query = query.filter(BibliographicRecord.medium_type == medium_type)

    if available_only:
        from sqlalchemy import exists

        query = query.filter(
            exists().where(
                and_(
                    Item.bibliographic_record_id == BibliographicRecord.id,
                    Item.status == "available",
                )
            )
        )

    if borrowed_only:
        from sqlalchemy import exists

        query = query.filter(
            exists().where(
                and_(
                    Item.bibliographic_record_id == BibliographicRecord.id, Item.status == "on_loan"
                )
            )
        )

    if has_holds:
        from sqlalchemy import exists

        query = query.filter(
            exists().where(
                and_(
                    Hold.bibliographic_record_id == BibliographicRecord.id,
                    Hold.status.in_(["waiting", "ready"]),
                )
            )
        )

    # Item-level filters apply to notices having at least one matching copy.
    # EXISTS avoids duplicate bibliographic records when a title has several copies.
    item_filters = []
    if status:
        item_filters.append(Item.status == status)
    if condition:
        item_filters.append(Item.condition == condition)
    if loanable is not None:
        item_filters.append(Item.loanable == loanable)
    if acquired_before:
        item_filters.append(Item.acquisition_date.is_not(None))
        item_filters.append(Item.acquisition_date < acquired_before)
    if acquired_after:
        item_filters.append(Item.acquisition_date.is_not(None))
        item_filters.append(Item.acquisition_date >= acquired_after)

    if shelf_location:
        item_filters.append(Item.shelf_location == shelf_location)

    if item_filters:
        from sqlalchemy import exists

        query = query.filter(
            exists().where(
                and_(
                    Item.bibliographic_record_id == BibliographicRecord.id,
                    *item_filters,
                )
            )
        )

    if publication_year_min is not None:
        query = query.filter(BibliographicRecord.publication_year >= publication_year_min)
    if publication_year_max is not None:
        query = query.filter(BibliographicRecord.publication_year <= publication_year_max)

    total = query.count()
    limit = min(limit, 100)
    records = query.offset(offset).limit(limit).all()

    return records, total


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
