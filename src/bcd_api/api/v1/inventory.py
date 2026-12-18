"""Inventory API Endpoints

REST API for collection inventory operations (récolement/weeding).
"""

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...core.deps import get_db
from ...core.exceptions import ItemNotFoundException
from ...schemas.inventory import (
    BulkDeleteRequest,
    BulkDeleteResponse,
    BulkInventoryRequest,
    BulkInventoryResponse,
    BulkUpdateRequest,
    BulkUpdateResponse,
    ExportCSVRequest,
    InventorySearchRequest,
    InventorySearchResponse,
    InventorySelectionRequest,
    InventorySelectionResponse,
    ItemInventoryResponse,
)
from ...schemas.notice_enrichment import (
    NoticeEnrichmentApplyRequest,
    NoticeEnrichmentApplyResponse,
    NoticeEnrichmentPreviewRequest,
    NoticeEnrichmentPreviewResponse,
)
from ...services import inventory_service
from ...services.inventory.cql import (
    compile_inventory_cql,
    inventory_cql_schema,
    inventory_cql_values,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/inventory", tags=["inventory"])


# ==================== User Story 1: Barcode Scanning ====================


@router.patch("/items/{item_id}", response_model=ItemInventoryResponse)
def mark_item_inventoried_endpoint(item_id: str, db: Session = Depends(get_db)):
    """
    Mark a single item as inventoried (barcode scan).

    Updates `last_inventoried_at` timestamp to current time.

    **Path Parameters:**
    - item_id: Item barcode (e.g., "0785")

    **Returns:**
    - 200: Item marked successfully with inventory timestamp
    - 404: Item not found

    **Usage:** Barcode scanner workflow
    """
    try:
        item = inventory_service.mark_item_inventoried(db, item_id)

        # Build response from item + bibliographic_record (all fields for working table display)
        record = item.bibliographic_record
        return ItemInventoryResponse(
            # Item fields
            item_id=item.item_id,
            bibliographic_record_id=item.bibliographic_record_id,
            status=item.status,
            condition=item.condition,
            loanable=item.loanable,
            shelf_location=item.shelf_location,
            call_number=item.call_number,
            last_inventoried_at=item.last_inventoried_at,
            # Record fields
            title=record.title,
            level=record.level,
            target_audience=record.target_audience,
            language=record.language,
            medium_type=record.medium_type,
        )

    except ItemNotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error marking item {item_id} as inventoried: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to mark item as inventoried: {str(e)}")


# ==================== User Story 2: Search-Based Item Discovery ====================


@router.post("/items/bulk-mark", response_model=BulkInventoryResponse)
def bulk_mark_inventoried_endpoint(request: BulkInventoryRequest, db: Session = Depends(get_db)):
    """
    Mark multiple items as inventoried (file import, search add).

    Updates `last_inventoried_at` timestamp for all items in the list.

    **Request Body:**
    - item_ids: List of item barcodes (e.g., ["0785", "0784", "0312"])

    **Returns:**
    - 200: Items marked successfully with counts and timestamp
    - 422: Validation error (empty list, etc.)

    **Usage:** File import workflow, search results bulk add
    """
    try:
        result = inventory_service.bulk_mark_inventoried(db, request.item_ids)
        return BulkInventoryResponse(**result)

    except Exception as e:
        logger.error(f"Error bulk marking items as inventoried: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to bulk mark items: {str(e)}")


@router.post("/items/selection", response_model=InventorySelectionResponse)
def resolve_inventory_selection_endpoint(
    request: InventorySelectionRequest,
    db: Session = Depends(get_db),
):
    """Resolve a deliberately transferred set of notices or copies for Inventory."""
    result = inventory_service.resolve_inventory_selection(
        db, record_ids=request.record_ids, item_ids=request.item_ids
    )
    return InventorySelectionResponse(**result)


@router.get("/cql/schema")
def get_inventory_cql_schema(db: Session = Depends(get_db)):
    """Return the catalog CQL fields configured for inventory searches."""
    return inventory_cql_schema(db)


@router.get("/cql/values")
def get_inventory_cql_values(
    index: str = Query(..., min_length=1),
    search: str = Query("", max_length=100),
    cql: Optional[str] = Query(None, max_length=5000),
    db: Session = Depends(get_db),
):
    """Return bounded CQL suggestions in the same item scope as inventory search."""
    try:
        return {"values": inventory_cql_values(db, index, search, cql)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _search_inventory_items(
    request: InventorySearchRequest, db: Session
) -> InventorySearchResponse:
    try:
        params = request.model_dump(exclude={"cql"})
        cql_filter = (
            compile_inventory_cql(request.cql, db) if request.cql and request.cql.strip() else None
        )
        result = inventory_service.search_items(
            db=db,
            cql_filter=cql_filter,
            **params,
        )
        return InventorySearchResponse(**result)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Error searching inventory: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to search items: {str(exc)}") from exc


@router.get("/items/search", response_model=InventorySearchResponse)
def search_items_endpoint(
    db: Session = Depends(get_db),
    q: Optional[str] = Query(
        None, description="Free text search (title, author, ISBN, call number)"
    ),
    status: Optional[str] = Query(None, description="Item status filter"),
    condition: Optional[str] = Query(None, description="Item condition filter"),
    shelf_location: Optional[str] = Query(None, description="Partial match on location"),
    never_inventoried: Optional[bool] = Query(
        None, description="Only items with NULL last_inventoried_at"
    ),
    inventoried_before: Optional[date] = Query(
        None, description="Items not inventoried since this date"
    ),
    acquired_before: Optional[date] = Query(
        None, description="Items acquired before this date (for age filtering)"
    ),
    acquired_after: Optional[date] = Query(None, description="Items acquired after this date"),
    medium_type: Optional[str] = Query(None, description="Bibliographic medium type"),
    target_audience: Optional[str] = Query(None, description="child, youth, adult"),
    level: Optional[str] = Query(None, description="Partial match on reading level"),
    language: Optional[str] = Query(
        None,
        description="Language code filter (ISO 639-1, e.g. 'fr', 'en'); use '__none__' for records with no language set",
    ),
    publication_year_min: Optional[int] = Query(None, description="Min publication year"),
    publication_year_max: Optional[int] = Query(None, description="Max publication year"),
    max_borrows: Optional[int] = Query(None, description="Max loans in period (rotation filter)"),
    since_date: Optional[date] = Query(None, description="Start date for rotation filter"),
    never_borrowed: Optional[bool] = Query(
        None, description="Only items with no current or archived checkout"
    ),
    no_limit: bool = Query(False, description="Skip result limit, return all matching items"),
    loanable: Optional[bool] = Query(None, description="Whether the item can be loaned"),
    cql: Optional[str] = Query(None, max_length=5000, description="Additional CQL item filter"),
):
    """
    Search items matching inventory criteria (rotation, last inventoried, condition, etc.).

    Supports optional query parameters for filtering. Results are capped according to the configured inventory search limit.

    **Query Parameters:** (all optional)
    - Text search: q
    - CQL: cql (combined with the other filters)
    - Item filters: status, condition, loanable, shelf_location
    - Inventory filters: never_inventoried, inventoried_before, acquired_before
    - Record filters: medium_type, target_audience, level, language
    - Publication year: publication_year_min, publication_year_max
    - Rotation filter (CREW method): max_borrows + since_date

    **Returns:**
    - 200: Search results with items, counts, and archive cutoff date
    - 422: Validation error

    **Usage:** Search tab in inventory page
    """
    return _search_inventory_items(
        InventorySearchRequest(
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
            no_limit=no_limit,
            cql=cql,
        ),
        db,
    )


@router.post("/items/search", response_model=InventorySearchResponse)
def search_items_post_endpoint(
    request: InventorySearchRequest,
    db: Session = Depends(get_db),
):
    """Search Inventory through a request body for long query strings."""
    return _search_inventory_items(request, db)


# ==================== Bulk Bibliographic Notice Enrichment ====================


@router.post(
    "/notices/enrichment/preview",
    response_model=NoticeEnrichmentPreviewResponse,
    deprecated=True,
)
async def preview_notice_enrichment_endpoint(
    request: NoticeEnrichmentPreviewRequest,
    db: Session = Depends(get_db),
):
    """Compatibility alias for the catalog notice-enrichment preview."""
    try:
        return await inventory_service.preview_notice_enrichment(
            db, request.record_ids, request.fields
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/notices/enrichment/apply",
    response_model=NoticeEnrichmentApplyResponse,
    deprecated=True,
)
async def apply_notice_enrichment_endpoint(
    request: NoticeEnrichmentApplyRequest,
    db: Session = Depends(get_db),
):
    """Compatibility alias for applying an approved catalog enrichment lot."""
    try:
        return await inventory_service.apply_notice_enrichment(db, request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ==================== User Story 3: Bulk Edit of Items and Records ====================


@router.post("/items/bulk-update", response_model=BulkUpdateResponse)
def bulk_update_items_endpoint(request: BulkUpdateRequest, db: Session = Depends(get_db)):
    """
    Apply same changes to multiple items + their parent records (bulk edit).

    **Request Body:**
    - item_ids: List of item barcodes to update
    - item_updates: Optional item field updates (status, condition, loanable, shelf_location, call_number)
    - record_updates: Optional record field updates (level, target_audience)
    - auto_call_number: Generate each selected copy's call number from the configured rules

    **Returns:**
    - 200: Items and records updated successfully with counts
    - 422: Validation error

    **Usage:** Bulk edit panel in inventory page
    """
    try:
        # Convert Pydantic models to dictionaries while preserving explicitly supplied null values.
        # This lets the CLI opt in to clearing an existing call number.
        item_updates_dict = (
            request.item_updates.model_dump(exclude_unset=True, exclude_none=False)
            if request.item_updates
            else None
        )
        record_updates_dict = (
            request.record_updates.model_dump(exclude_none=True) if request.record_updates else None
        )

        # Keep the legacy service call shape when automatic call-number generation
        # is not requested.  Besides avoiding an unnecessary argument, this keeps
        # integrations that provide a compatible bulk-update implementation from
        # breaking as the optional feature is introduced.
        update_kwargs = {
            "db": db,
            "item_ids": request.item_ids,
            "item_updates": item_updates_dict,
            "record_updates": record_updates_dict,
        }
        if request.auto_call_number:
            update_kwargs["auto_call_number"] = True

        result = inventory_service.bulk_update_items(**update_kwargs)
        return BulkUpdateResponse(**result)

    except Exception as e:
        logger.error(f"Error bulk updating items: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to bulk update items: {str(e)}")


# ==================== User Story 5: Bulk Deaccessioning and Deletion ====================


@router.delete("/items/bulk", response_model=BulkDeleteResponse)
def delete_items_bulk_endpoint(request: BulkDeleteRequest, db: Session = Depends(get_db)):
    """
    Permanently delete items from system (on_loan items excluded, holds cancelled).

    **Request Body:**
    - item_ids: List of item barcodes to delete

    **Returns:**
    - 200: Items deleted successfully with counts
    - 422: Validation error

    **Usage:** Delete button in bulk edit panel
    """
    try:
        result = inventory_service.delete_items_bulk(db, request.item_ids)
        return BulkDeleteResponse(**result)

    except Exception as e:
        logger.error(f"Error deleting items in bulk: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete items: {str(e)}")


# ==================== User Story 6: Working Table Management and Export ====================


@router.post("/export-csv")
def export_csv_endpoint(request: ExportCSVRequest, db: Session = Depends(get_db)):
    """
    Export working table to CSV file.

    **Request Body:**
    - item_ids: List of item barcodes to export

    **Returns:**
    - 200: CSV file with Content-Type: text/csv
    - 422: Validation error

    **Usage:** Export CSV button in admin dropdown
    """
    from datetime import datetime

    from fastapi.responses import Response

    try:
        csv_content = inventory_service.get_items_csv(db, request.item_ids)

        # Generate filename with current date
        filename = f"inventory_{datetime.now().strftime('%Y-%m-%d')}.csv"

        return Response(
            content=csv_content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    except Exception as e:
        logger.error(f"Error exporting CSV: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to export CSV: {str(e)}")
