"""Query services for inventory, including search and orphan record discovery."""

import logging
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from ...models.bibliographic_record import BibliographicRecord
from ...models.item import Item
from ...models.system_settings import SystemSettings
from ..circulation.history import archive_cutoff_date, loan_counts_by_item
from ._search import build_item_search_query
from ._serialization import parse_authors

logger = logging.getLogger(__name__)


def search_items(
    db: Session,
    q: Optional[str] = None,
    status: Optional[str] = None,
    condition: Optional[str] = None,
    shelf_location: Optional[str] = None,
    never_inventoried: Optional[bool] = None,
    inventoried_before: Optional[date] = None,
    acquired_before: Optional[date] = None,
    acquired_after: Optional[date] = None,
    medium_type: Optional[str] = None,
    target_audience: Optional[str] = None,
    level: Optional[str] = None,
    language: Optional[str] = None,
    publication_year_min: Optional[int] = None,
    publication_year_max: Optional[int] = None,
    max_borrows: Optional[int] = None,
    since_date: Optional[date] = None,
    never_borrowed: Optional[bool] = None,
    no_limit: bool = False,
    loanable: Optional[bool] = None,
    cql_filter: ColumnElement[bool] | None = None,
) -> dict:
    """
    Search items matching inventory criteria (rotation, last inventoried, condition, etc.).
    """
    query, period_loan_count_column = build_item_search_query(
        db,
        q=q,
        status=status,
        condition=condition,
        loanable=loanable,
        shelf_location=shelf_location,
        never_inventoried=never_inventoried,
        inventoried_before=inventoried_before,
        acquired_before=acquired_before,
        acquired_after=acquired_after,
        medium_type=medium_type,
        target_audience=target_audience,
        level=level,
        language=language,
        publication_year_min=publication_year_min,
        publication_year_max=publication_year_max,
        max_borrows=max_borrows,
        since_date=since_date,
        never_borrowed=never_borrowed,
        cql_filter=cql_filter,
    )

    # Get total count before limit
    total_count = query.count()

    # Apply the configured result cap unless the caller explicitly requests all items.
    capped = False
    if not no_limit:
        settings = db.query(SystemSettings).first()
        limit = settings.inventory_search_result_limit if settings else 200
        capped = total_count > limit
        query = query.limit(limit)

    # Execute query
    results = query.all()

    # Build response items
    items = []
    for result in results:
        item = result[0]  # Item object
        title = result[1]  # title from BibliographicRecord
        authors = result[2]  # authors JSON string from BibliographicRecord
        level = result[3]  # level from BibliographicRecord
        target_audience = result[4]  # target_audience from BibliographicRecord
        language = result[5]  # language from BibliographicRecord
        medium_type = result[6]  # medium_type from BibliographicRecord
        publication_year = result[7]  # publication_year from BibliographicRecord
        circulation_count = result[8]  # all-time loan count (always present)
        last_borrowed_at = result[9]
        metadata_index = 11 if period_loan_count_column is not None else 10
        subtitle, collection, series_number = result[metadata_index : metadata_index + 3]

        # Parse authors list
        authors_list = parse_authors(authors) if authors else None

        # Calculate age in days if acquisition_date exists
        age_days = None
        if item.acquisition_date:
            today = datetime.now(timezone.utc).date()
            age_days = (today - item.acquisition_date).days

        item_dict = {
            # Item fields
            "item_id": item.item_id,
            "bibliographic_record_id": item.bibliographic_record_id,
            "status": item.status,
            "condition": item.condition,
            "loanable": item.loanable,
            "shelf_location": item.shelf_location,
            "acquisition_date": item.acquisition_date,
            "last_borrowed_at": last_borrowed_at,
            "last_inventoried_at": item.last_inventoried_at,
            # Record fields (for display in working table)
            "title": title,
            "subtitle": subtitle,
            "collection": collection,
            "series_number": series_number,
            "authors": authors_list,
            "call_number": item.call_number,
            "level": level,
            "target_audience": target_audience,
            "language": language,
            "medium_type": medium_type,
            "publication_year": publication_year,
            # Calculated fields
            "age_days": age_days,
            "circulation_count": circulation_count,
        }

        # Add period_loan_count if rotation filter was active
        if period_loan_count_column is not None and len(result) > 10:
            item_dict["period_loan_count"] = result[10]

        items.append(item_dict)

    archive_cutoff = archive_cutoff_date(db)

    logger.info(f"Search found {total_count} items, returning {len(items)} (capped={capped})")

    return {
        "items": items,
        "total_count": total_count,
        "displayed_count": len(items),
        "capped": capped,
        "archive_cutoff_date": archive_cutoff,
    }


def resolve_inventory_selection(
    db: Session,
    record_ids: list[int] | None = None,
    item_ids: list[str] | None = None,
) -> dict:
    """Resolve an explicit notice/copy handoff into fresh Inventory table rows."""
    query = db.query(Item, BibliographicRecord).join(
        BibliographicRecord, Item.bibliographic_record_id == BibliographicRecord.id
    )
    if record_ids:
        query = query.filter(Item.bibliographic_record_id.in_(set(record_ids)))
    elif item_ids:
        query = query.filter(Item.item_id.in_(set(item_ids)))
    else:
        return {"items": [], "total_count": 0}

    resolved_rows = query.order_by(BibliographicRecord.title, Item.item_id).all()
    item_ids = [item.id for item, _record in resolved_rows]
    loan_counts = loan_counts_by_item(db)
    counts_by_item_id = (
        dict(
            db.query(loan_counts.c.item_id, loan_counts.c.loan_count)
            .filter(loan_counts.c.item_id.in_(item_ids))
            .all()
        )
        if item_ids
        else {}
    )
    today = datetime.now(timezone.utc).date()
    resolved = []
    for item, record in resolved_rows:
        age_days = (today - item.acquisition_date).days if item.acquisition_date else None
        resolved.append(
            {
                "item_id": item.item_id,
                "bibliographic_record_id": item.bibliographic_record_id,
                "status": item.status,
                "condition": item.condition,
                "loanable": item.loanable,
                "shelf_location": item.shelf_location,
                "acquisition_date": item.acquisition_date,
                "last_inventoried_at": item.last_inventoried_at,
                "title": record.title,
                "authors": parse_authors(record.authors) if record.authors else None,
                "call_number": item.call_number,
                "level": record.level,
                "target_audience": record.target_audience,
                "language": record.language,
                "medium_type": record.medium_type,
                "publication_year": record.publication_year,
                "age_days": age_days,
                "circulation_count": counts_by_item_id.get(item.id, 0),
            }
        )
    return {"items": resolved, "total_count": len(resolved)}


def get_orphan_records(db: Session) -> dict:
    """
    Get bibliographic records with no remaining items using real relationship existence checks.

    Args:
        db: Database session

    Returns:
        dict with:
            - count (int): Number of orphan records
            - records (list): Orphan record details (id, title, isbn)
    """
    # Use real NOT EXISTS query
    orphans = (
        db.query(BibliographicRecord)
        .filter(
            ~db.query(Item).filter(Item.bibliographic_record_id == BibliographicRecord.id).exists()
        )
        .all()
    )

    records = [{"id": record.id, "title": record.title, "isbn": record.isbn} for record in orphans]

    logger.info(f"Found {len(records)} orphan records")

    return {"count": len(records), "records": records}
