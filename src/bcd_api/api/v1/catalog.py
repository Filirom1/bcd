"""Catalog API Endpoints

Handles bibliographic records and items management.
"""

import asyncio
import json
import logging
from datetime import datetime
from typing import Optional
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ...core.config import settings
from ...core.deps import get_db
from ...core.exceptions import (
    BCDException,
    ExportFailedException,
    ExportTooLargeException,
)
from ...models.bibliographic_record import BibliographicRecord
from ...models.system_settings import SystemSettings
from ...schemas.bibliographic_record import (
    BibliographicRecordBatchRequest,
    BibliographicRecordCreate,
    BibliographicRecordResponse,
    BibliographicRecordUpdate,
)
from ...schemas.catalog import CatalogCqlSearchRequest, CatalogCqlTranslateRequest
from ...schemas.cataloging import ExternalSourceTestRequest, NoticeLookupRequest
from ...schemas.common import PaginatedResponse
from ...schemas.export import CatalogExportFormat, CatalogExportSelectionRequest
from ...schemas.item import (
    AvailableIDsResponse,
    ItemCreate,
    ItemResponse,
    ItemUpdate,
    ItemWithCurrentLoan,
)
from ...schemas.notice_enrichment import (
    NoticeEnrichmentApplyRequest,
    NoticeEnrichmentApplyResponse,
    NoticeEnrichmentPreviewRequest,
    NoticeEnrichmentPreviewResponse,
)
from ...schemas.shelf_suggestion import ShelfSuggestionRequest, ShelfSuggestionResponse
from ...services import catalog as catalog_service
from ...services.catalog.cover_picker import (
    lookup_cover_previews,
    normalize_cover_isbn,
    save_selected_cover,
    snapshot_picker_settings,
)
from ...services.catalog.cql import catalog_cql_schema, catalog_cql_values
from ...services.catalog.export import ExportService
from ...services.cql import prepare_cql_query
from ...services.shelving import suggestion as shelf_suggestion_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/catalog", tags=["catalog"])


@router.post(
    "/notices/enrichment/preview",
    response_model=NoticeEnrichmentPreviewResponse,
)
async def preview_notice_enrichment_endpoint(
    request: NoticeEnrichmentPreviewRequest,
    db: Session = Depends(get_db),
):
    """Prepare one bounded, read-only enrichment preview for catalog notices."""
    try:
        return await asyncio.wait_for(
            catalog_service.preview_notice_enrichment(
                db,
                request.record_ids,
                request.fields,
                preferred_fields=request.preferred_fields,
                providers=request.providers,
                use_identifiers=request.use_identifiers,
                use_title_author=request.use_title_author,
                minimum_match_score=request.minimum_match_score,
            ),
            timeout=settings.catalog_enrichment_preview_timeout_seconds,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Catalog notice enrichment preview timed out.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/notices/enrichment/preview/stream")
async def stream_notice_enrichment_preview_endpoint(
    request: NoticeEnrichmentPreviewRequest,
    db: Session = Depends(get_db),
):
    """Stream provider progress followed by one bounded read-only preview result."""
    queue: asyncio.Queue = asyncio.Queue()

    def report_progress(event: dict):
        # The preview invokes this callback on the event loop; if provider work is
        # moved to worker threads, marshal queue writes with loop.call_soon_threadsafe.
        queue.put_nowait(("progress", event))

    async def run_preview():
        try:
            preview = await catalog_service.preview_notice_enrichment(
                db,
                request.record_ids,
                request.fields,
                progress_callback=report_progress,
                preferred_fields=request.preferred_fields,
                providers=request.providers,
                use_identifiers=request.use_identifiers,
                use_title_author=request.use_title_author,
                minimum_match_score=request.minimum_match_score,
            )
            payload = preview.model_dump(mode="json") if hasattr(preview, "model_dump") else preview
            queue.put_nowait(("result", payload))
        except Exception:
            logger.exception("Streaming catalog notice enrichment preview failed")
            queue.put_nowait(("error", {"detail": "Notice enrichment preview failed."}))
        finally:
            queue.put_nowait(None)

    async def event_stream():
        task = asyncio.create_task(run_preview())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if event is None:
                    break
                event_name, payload = event
                yield (f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n")
        except asyncio.CancelledError:
            task.cancel()
            raise
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/notices/enrichment/apply",
    response_model=NoticeEnrichmentApplyResponse,
)
async def apply_notice_enrichment_endpoint(
    request: NoticeEnrichmentApplyRequest,
    db: Session = Depends(get_db),
):
    """Apply one librarian-approved catalog notice enrichment lot."""
    try:
        return await catalog_service.apply_notice_enrichment(db, request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/shelf-suggestion", response_model=ShelfSuggestionResponse)
def suggest_shelf_location(payload: ShelfSuggestionRequest, db: Session = Depends(get_db)):
    """Suggest a shelf from the four cataloging metadata fields."""
    model = (
        shelf_suggestion_service.load_current_model(db)
        if shelf_suggestion_service.is_enabled()
        else None
    )
    suggested = shelf_suggestion_service.suggest(payload.model_dump(), model)
    return {"suggested_shelf": suggested}


@router.get("/locations")
def get_shelf_locations(db: Session = Depends(get_db)):
    """Returns distinct non-empty shelf_location values, sorted."""
    locations = catalog_service.get_shelf_locations(db)
    return {"locations": locations}


@router.get("/notices/search")
def search_cataloging_notices(
    q: str = Query(
        ..., min_length=1, max_length=200, description="ISBN, ISSN, barcode, title, or author"
    ),
    limit: int = Query(20, ge=1, le=100, description="Maximum notice choices"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    db: Session = Depends(get_db),
):
    """Search the local catalog for the Find a notice workflow.

    This endpoint is intentionally database-only. It classifies the input and
    reports which registered external providers can search it, but never calls
    those providers.
    """
    items, total, classified = catalog_service.search_local_notices(
        db, q, limit=limit, offset=offset
    )
    from ...services.catalog.notice_lookup import external_sources_for

    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "input_type": classified.kind,
        "normalized_identifier": classified.normalized_identifier,
        "identifier_type": classified.identifier_type,
        "derived_from_ean": classified.derived_from_ean,
        "external_sources": external_sources_for(classified, db),
    }


def _load_cover_picker_context(db: Session, record_id: int):
    record = db.query(BibliographicRecord).filter(BibliographicRecord.id == record_id).first()
    if record is None:
        return None, None
    system_settings = db.query(SystemSettings).filter(SystemSettings.id == 1).first()
    identifier = record.isbn
    provider_settings = snapshot_picker_settings(system_settings)
    db.rollback()
    return identifier, provider_settings


@router.post("/records/{record_id}/cover-options/stream")
async def stream_record_cover_options(record_id: int, db: Session = Depends(get_db)):
    """Stream enabled provider cover candidates for one existing notice."""
    identifier, provider_settings = await run_in_threadpool(
        _load_cover_picker_context, db, record_id
    )
    if provider_settings is None:
        raise HTTPException(status_code=404, detail="Bibliographic record not found")
    try:
        identifier = normalize_cover_isbn(identifier or "")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    queue: asyncio.Queue = asyncio.Queue()

    def report_progress(event: dict):
        queue.put_nowait(("progress", event))

    async def run_lookup():
        try:
            preview = await lookup_cover_previews(
                identifier, provider_settings, progress_callback=report_progress
            )
            queue.put_nowait(("result", preview.model_dump(mode="json")))
        except Exception:
            logger.exception("Streaming cover provider lookup failed for record %s", record_id)
            queue.put_nowait(("error", {"detail": "Cover provider lookup failed."}))
        finally:
            queue.put_nowait(None)

    async def event_stream():
        task = asyncio.create_task(run_lookup())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if event is None:
                    break
                event_name, payload = event
                yield f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            task.cancel()
            raise
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/notices/lookup")
async def lookup_cataloging_notice_source(
    request: NoticeLookupRequest,
    db: Session = Depends(get_db),
):
    """Call one applicable external source after a local-search recheck."""
    return await catalog_service.lookup_notice_source(
        db,
        request.query,
        request.source,
        include_external_on_local_match=request.include_external_on_local_match,
    )


@router.get("/external-sources")
def get_external_catalog_sources(db: Session = Depends(get_db)):
    """Return the registered external source configuration for cataloging."""
    return {"sources": catalog_service.source_configuration(db)}


@router.post("/external-sources/{source}/test")
async def test_external_catalog_source(
    source: str,
    request: Optional[ExternalSourceTestRequest] = Body(default=None),
    db: Session = Depends(get_db),
):
    """Test one configured external source without changing routing settings."""
    return await catalog_service.test_external_source(
        db, source, request.query if request else None
    )


@router.post("/bibliographic", response_model=BibliographicRecordResponse, status_code=201)
async def create_bibliographic_record(
    record_data: BibliographicRecordCreate,
    db: Session = Depends(get_db),
):
    """
    Create a new bibliographic record.

    **Request Body Example:**
    ```json
    {
        "title": "Example Book",
        "authors": ["Author Name"],
        "isbn": "978-1234567890",
        "publisher": "Publisher Name",
        "publication_year": 2024,
        "medium_type": "Livre",
        "target_audience": "child"
    }
    ```

    Metadata lookup is a separate cataloging operation. This endpoint only persists the
    supplied bibliographic data.

    **Returns:**
    - 201: Created bibliographic record
    - 400: Validation error
    - 409: Duplicate ISBN conflict
    """
    # Let BCDExceptions propagate to global handler
    return await run_in_threadpool(
        catalog_service.create_bibliographic_record, db=db, record_data=record_data
    )


@router.post("/bibliographic/batch", response_model=list[BibliographicRecordResponse])
def get_bibliographic_records_batch(
    request: BibliographicRecordBatchRequest,
    db: Session = Depends(get_db),
):
    """Hydrate a selected batch of catalog notices in one API request."""
    return catalog_service.get_bibliographic_records_with_counts(db, request.record_ids)


@router.get("/cql/schema")
def get_catalog_cql_schema(db: Session = Depends(get_db)):
    """Return canonical notice search fields and configured item-barcode prefixes."""
    system_settings = db.query(SystemSettings).first()
    return catalog_cql_schema(
        system_settings.item_barcode_prefix if system_settings else ".",
        system_settings.language if system_settings else "fr",
    )


@router.get("/cql/values")
def get_catalog_cql_values(
    index: str = Query(..., min_length=1),
    search: str = Query("", max_length=100),
    cql: str | None = Query(None, max_length=5000),
    db: Session = Depends(get_db),
):
    """Return bounded autocomplete values for a supported notice field."""
    system_settings = db.query(SystemSettings).first()
    try:
        return {
            "values": catalog_cql_values(
                db,
                index,
                search,
                system_settings.language if system_settings else "fr",
                cql,
                system_settings.item_barcode_prefix if system_settings else ".",
                system_settings.id_validation_regex if system_settings else r"^\d{1,6}$",
            )
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/cql/translate")
def translate_catalog_cql_query(
    request: CatalogCqlTranslateRequest,
    db: Session = Depends(get_db),
):
    """Translate hybrid catalog text before it is combined with explicit filters."""
    system_settings = db.query(SystemSettings).first()
    schema = catalog_cql_schema(
        system_settings.item_barcode_prefix if system_settings else ".",
        system_settings.language if system_settings else "fr",
    )
    known_fields = [
        *(field["index"] for field in schema["indexes"]),
        *schema["aliases"].keys(),
    ]
    try:
        prepared = prepare_cql_query(
            request.query,
            known_fields=known_fields,
            item_barcode_prefix=system_settings.item_barcode_prefix if system_settings else ".",
            item_id_validation_regex=(
                system_settings.id_validation_regex if system_settings else r"^\d{1,6}$"
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"cql": prepared.source if prepared and prepared.translated else request.query}


@router.post("/bibliographic/search")
def search_catalog_cql_endpoint(
    request: CatalogCqlSearchRequest,
    db: Session = Depends(get_db),
):
    """Search bibliographic notices through CQL, including correlated item fields."""
    try:
        records, total = catalog_service.search_catalog_cql(
            db=db,
            cql=request.cql,
            limit=request.limit,
            offset=request.offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    records_with_availability = catalog_service.enrich_bibliographic_records_with_availability(
        db, records, include_items=request.include_items
    )
    return PaginatedResponse(
        items=records_with_availability,
        total=total,
        limit=request.limit,
        offset=request.offset,
    )


@router.get("/bibliographic/{record_id}", response_model=BibliographicRecordResponse)
def get_bibliographic_record(record_id: int, db: Session = Depends(get_db)):
    """
    Get bibliographic record by ID.

    **Returns:**
    - 200: Bibliographic record with all metadata
    - 404: Record not found
    """
    return catalog_service.get_bibliographic_record_with_counts(db, record_id)


@router.get("/bibliographic/{record_id}/items", response_model=list[ItemWithCurrentLoan])
def get_items_for_bibliographic_record(record_id: int, db: Session = Depends(get_db)):
    """Get all items (copies) for a bibliographic record with availability status."""
    # First verify record exists
    catalog_service.get_bibliographic_record(db, record_id)
    # Get all items
    items = catalog_service.get_items_for_bibliographic_record(db, record_id)
    return items


@router.post("/items", response_model=ItemResponse, status_code=201)
def create_item(item: ItemCreate, db: Session = Depends(get_db)):
    """
    Create a new item (physical copy).

    **Required fields:**
    - item_id: Unique inventory number (configurable format: numeric or alphanumeric)
    - bibliographic_record_id: FK to bibliographic record

    **Optional fields:**
    - call_number: Dewey/CDU classification (e.g., "800.000")
    - shelf_location: Physical location (e.g., "Fiction - Section A")
    - condition: Item condition (good, damaged, lost, withdrawn)
    - loanable: Can be borrowed (default: true)
    - acquisition_date, funding_source
    """
    db_item = catalog_service.create_item(db, item)
    return db_item


@router.get(
    "/items/available-ids",
    response_model=AvailableIDsResponse,
    summary="Generate available item IDs for pre-printing barcode labels",
)
def get_available_item_ids_endpoint(
    count: int = Query(default=30, ge=1, le=1000, description="Number of IDs to generate"),
    start_from: Optional[str] = Query(
        default=None, description="Starting ID (optional, auto-detect if omitted)"
    ),
    contiguous: bool = Query(
        default=True,
        description="If true, IDs form a gapless block; if false, scatter (gaps allowed)",
    ),
    db: Session = Depends(get_db),
):
    """
    Generate a list of available item IDs that are not currently assigned to any items.

    This endpoint is used by the print labels page to generate free barcode IDs
    that can be pre-printed on sticker labels and applied to books before cataloging.

    **Workflow:**
    1. Librarian calls this endpoint to get a batch of free IDs
    2. Print barcode labels with these IDs
    3. Stick labels on physical books
    4. Later, scan barcode + ISBN to register books in the system

    **ID Format:**
    - Respects system settings (numeric or alphanumeric)
    - Numeric format: finds first contiguous block of free IDs (e.g., 2000, 2001, 2002...)
    - All returned IDs are guaranteed to be free and sequential with no gaps
    - Alphanumeric format: not yet implemented (raises NotImplementedError)

    **Parameters:**
    - count: How many IDs to generate (default: 30 labels = 2.5 Avery sheets)
    - start_from: Optional starting ID (if omitted, searches from 1)

    **Returns:**
    - start_id: First ID in range
    - end_id: Last ID in range
    - ids: Array of all generated IDs (all free, all contiguous)
    - count: Number of IDs generated
    - id_format: Current ID format setting

    **Example Response:**
    ```json
    {
      "start_id": "2000",
      "end_id": "2029",
      "ids": ["2000", "2001", "2002", ..., "2029"],
      "count": 30,
      "id_format": "numeric"
    }
    ```
    """
    try:
        return catalog_service.get_available_item_ids(db, count, start_from, contiguous)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))


@router.get("/items/{item_id}", response_model=ItemResponse)
def get_item(item_id: str, db: Session = Depends(get_db)):
    """Get item by item_id (inventory number)."""
    item = catalog_service.get_item(db, item_id)
    return item


@router.get("/importers")
def list_importers():
    """
    List supported catalog import formats.

    Lists the native format, the dedicated importer for older BCD exports,
    and catalog converters registered in ``bcd_converters.catalog``.

    **Returns**: List of importers with name, description and filename.
    """
    from bcd_converters import list_catalog_converters

    # Built-in native format always comes first
    importers = [
        {
            "name": "dublin_core",
            "description": "Dublin Core CSV — native BCD format (dc.title, dc.creator, dc.identifier, …)",
            "filename": None,
        },
        {
            "name": "legacy_bcd",
            "description": "Older BCD catalog CSV export",
            "filename": None,
        },
    ]

    for conv in list_catalog_converters():
        importers.append(
            {
                "name": conv["name"],
                "description": conv["description"],
                "filename": None,
            }
        )

    return {"importers": importers}


@router.get("/template")
def get_catalog_template():
    """
    Download the CSV template for catalog import (Dublin Core format).
    """
    from fastapi.responses import FileResponse

    from ...core.portable import get_bundled_resource

    template_path = get_bundled_resource("data/templates/catalog_dublin_core.csv")
    if not template_path or not template_path.exists():
        raise HTTPException(status_code=404, detail="Catalog CSV template file not found")
    return FileResponse(
        path=template_path, media_type="text/csv", filename="catalog_dublin_core_template.csv"
    )


@router.post("/import")
async def import_catalog(
    file: UploadFile = File(
        ..., description="CSV, BCDI MemoNotices XML, or Koha MARCXML/ISO 2709 file to import"
    ),
    format: str = Query(
        "dublin_core",
        description="Source format name (dublin_core, legacy_bcd, or any importer from /importers)",
    ),
    db: Session = Depends(get_db),
):
    """
    Import bibliographic records and items from a CSV or BCDI MemoNotices XML file.

    When **format** is `dublin_core` (default), the file is imported directly.
    `legacy_bcd` explicitly converts older BCD catalog exports before import.
    Other formats use their registered converter. The available formats are
    listed by the `GET /catalog/importers` endpoint.

    **Canonical catalog CSV format** (comma-separated):
    ```
    dc.title,dc.subtitle,dc.identifier,dc.creator,dc.subject,dc.description,
    dc.publisher,dc.contributor,dc.date,dc.type,dc.format,dc.language,
    dc.coverage,dc.rights,bcd.level,bcd.targetAudience,bcd.collection,
    bcd.seriesNumber,bcd.bindingType,bcd.deweyNumber,bcd.dimensions,
    bcd.physicalSize,    bcd.barcode,bcd.shelf,bcd.callNumber,bcd.acquired,bcd.fundingSource
    ```

    **Dublin Core Elements:**
    - dc.title (required): Title of the work
    - dc.subtitle: Bibliographic subtitle
    - dc.identifier: ISBN or ISSN; never used as an item barcode
    - dc.creator: Authors (pipe-separated for multiple)
    - dc.contributor: Illustrators (pipe-separated)
    - dc.subject: Keywords (pipe-separated)
    - dc.description: Description
    - dc.publisher: Publisher name
    - dc.date: Publication year (YYYY)
    - dc.type: Medium type (Text, Sound, MovingImage, etc.)
    - dc.format: Physical format (e.g., "300 pages")
    - dc.language: ISO 639 language code
    - dc.coverage: Country code
    - dc.rights: Loanable status

    **BCD CQL fields:**
    - bcd.level, bcd.targetAudience, bcd.collection, bcd.seriesNumber
    - bcd.bindingType, bcd.deweyNumber, bcd.dimensions, bcd.physicalSize
    - bcd.barcode: Physical copy inventory barcode
    - bcd.callNumber, bcd.acquired, bcd.fundingSource

    **Import Strategy:**
    1. Groups rows by ISBN (or Title if no ISBN) → creates one BibliographicRecord per title
    2. Creates one Item per row linked to BibliographicRecord
    3. Skips duplicates (existing ISBNs and item_ids)

    BCDI accepts MemoNotices XML before/since 2009 and tabular CSV exports.
    Only general notices are imported (including those nested in part notices).
    Missing exemplar inventory codes are reported; ISBN/document barcodes are
    never used as BCDI item IDs. Serial issues are grouped by ISSN + title.

    **Response:**
    - records_created: Number of new bibliographic records
    - items_created: Number of new items
    - records_skipped: Number of duplicate bibliographic records
    - items_skipped: Number of duplicate items
    - errors: List of errors with row numbers
    - total_rows: Total rows processed

    **Example:**
    ```bash
    curl -X POST "http://localhost:8888/api/v1/catalog/import" \\
      -F "file=@catalog_dublin_core.csv"

    curl -X POST "http://localhost:8888/api/v1/catalog/import?format=bcdi" \\
      -F "file=@bcdi_export.xml"
    ```
    """
    from src.bcd_api.services.catalog.import_dc import import_dublin_core_csv
    from src.bcd_api.services.catalog.import_legacy_bcd import import_legacy_bcd_csv

    try:
        content = await file.read()

        if format == "legacy_bcd":
            result = import_legacy_bcd_csv(db, content.decode("utf-8"))
            return result.to_dict()
        if format == "dublin_core":
            csv_content = content.decode("utf-8")
        else:
            from bcd_converters import get_catalog_converter

            try:
                module = get_catalog_converter(format)
            except ModuleNotFoundError:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown import format: '{format}'. See GET /catalog/importers for supported formats.",
                )

            if not hasattr(module, "convert"):
                raise HTTPException(
                    status_code=501,
                    detail=f"Format '{format}' does not support server-side conversion (missing convert() function).",
                )

            try:
                csv_content = module.convert(content)
            except ValueError as exc:
                logger.warning("Invalid catalog import (format=%s): %s", format, exc)
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        result = import_dublin_core_csv(db, csv_content, require_item_id=format == "bcdi")
        return result.to_dict()

    except HTTPException:
        raise
    except ValueError as exc:
        logger.warning("Invalid catalog CSV (format=%s): %s", format, exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as e:
        logger.exception("Error importing catalog CSV (format=%s)", format)
        raise HTTPException(status_code=500, detail=f"Import failed: {str(e)}")


@router.get("/export")
def export_catalog(
    format: CatalogExportFormat = CatalogExportFormat.CSV,
    db: Session = Depends(get_db),
):
    """
    Export the entire catalog as CSV, MARC21, or UNIMARC.

    CSV retains one row per item; MARC exports one ISO 2709 record per notice,
    with Koha item fields for each copy. The format query defaults to CSV.
    """
    return _export_catalog(db, format=format)


@router.post("/export/selected")
def export_selected_catalog(
    request: CatalogExportSelectionRequest,
    format: CatalogExportFormat = CatalogExportFormat.CSV,
    db: Session = Depends(get_db),
):
    """Export all copies belonging to the selected bibliographic records."""
    return _export_catalog(db, request.record_ids, selected=True, format=format)


def _export_catalog(
    db: Session,
    record_ids: list[int] | None = None,
    selected: bool = False,
    format: CatalogExportFormat = CatalogExportFormat.CSV,
):
    try:
        export_service = ExportService(db)
        if format == CatalogExportFormat.CSV:
            content, record_count, item_count = export_service.export_catalog_to_csv(record_ids)
            extension = "csv"
            media_type = "text/csv; charset=utf-8"
            content_bytes = content.encode("utf-8")
        else:
            content_bytes, record_count, item_count, skipped_records = (
                export_service.export_catalog_to_marc(record_ids, format.value)
            )
            if not record_count and skipped_records:
                details = "; ".join(
                    f"{issue.record_id}: {issue.title}" for issue in skipped_records[:5]
                )
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"No valid MARC records could be exported. "
                        f"{len(skipped_records)} record(s) were skipped: {details}"
                    ),
                )
            extension = "mrc"
            media_type = "application/marc"

        timestamp = datetime.now().strftime("%Y-%m-%d")
        selection_suffix = "_selection" if selected else ""
        format_suffix = "" if format == CatalogExportFormat.CSV else f"_{format.value}"
        filename = f"catalog_export{selection_suffix}{format_suffix}_{timestamp}.{extension}"
        headers = {
            "Content-Disposition": f"attachment; filename={filename}",
            "X-Record-Count": str(record_count),
            "X-Item-Count": str(item_count),
        }
        if format != CatalogExportFormat.CSV and skipped_records:
            samples = [
                {"record_id": issue.record_id, "title": issue.title}
                for issue in skipped_records[:5]
            ]
            headers.update(
                {
                    "X-BCD-Skipped-Count": str(len(skipped_records)),
                    "X-BCD-Skipped-Samples": quote(json.dumps(samples, ensure_ascii=True), safe=""),
                }
            )
        return Response(
            content=content_bytes,
            media_type=media_type,
            headers=headers,
        )

    except HTTPException:
        raise
    except ExportTooLargeException as e:
        logger.warning(f"Export too large: {e.context}")
        raise HTTPException(status_code=400, detail=e.detail)
    except ExportFailedException as e:
        logger.exception(f"Export failed: {e.detail}")
        raise HTTPException(status_code=500, detail=e.detail)
    except Exception as e:
        logger.exception("Unexpected error during catalog export")
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")


# === US6: Single Catalog Record/Item Editing ===


@router.patch("/records/{record_id}", response_model=BibliographicRecordResponse)
async def update_record_endpoint(
    record_id: int, request: BibliographicRecordUpdate, db: Session = Depends(get_db)
):
    """Update one catalog record, optionally downloading an explicitly selected cover."""
    saved_cover_path = None
    try:
        update_dict = request.model_dump(exclude_unset=True, exclude={"cover_selection"})
        if request.cover_selection is not None:
            identifier, provider_settings = await run_in_threadpool(
                _load_cover_picker_context, db, record_id
            )
            if provider_settings is None:
                raise HTTPException(status_code=404, detail="Bibliographic record not found")
            if not identifier:
                raise HTTPException(status_code=422, detail="The notice has no ISBN for a cover")
            selected_isbn = update_dict.get("isbn", identifier)
            if not selected_isbn:
                raise HTTPException(status_code=422, detail="The notice has no ISBN for a cover")
            try:
                saved_cover_path = await save_selected_cover(
                    record_id, selected_isbn, request.cover_selection, provider_settings
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            update_dict["cover_image"] = saved_cover_path.name

        record = await run_in_threadpool(
            catalog_service.update_record,
            db=db,
            record_id=record_id,
            update_data=update_dict,
        )
        return record
    except HTTPException:
        if saved_cover_path is not None:
            await asyncio.to_thread(saved_cover_path.unlink, missing_ok=True)
        raise
    except BCDException:
        if saved_cover_path is not None:
            await asyncio.to_thread(saved_cover_path.unlink, missing_ok=True)
        raise
    except Exception as e:
        if saved_cover_path is not None:
            await asyncio.to_thread(saved_cover_path.unlink, missing_ok=True)
        logger.error("Update record failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Update record failed: {str(e)}") from e


@router.patch("/items/{item_id}", response_model=ItemResponse)
def update_item_endpoint(item_id: str, request: ItemUpdate, db: Session = Depends(get_db)):
    """
    Update a single item (US6).

    Allows editing item details including barcode, call number, location, etc.
    Validates barcode uniqueness if item_id is being changed.

    Args:
        item_id: Item database ID (not item_id/barcode)
        request: Fields to update
        db: Database session

    Returns:
        Updated item

    Raises:
        404: Item not found
        409: Duplicate barcode
    """
    try:
        update_dict = (
            request if isinstance(request, dict) else request.model_dump(exclude_unset=True)
        )
        item = catalog_service.update_item(db=db, item_id=item_id, update_data=update_dict)
        return item
    except BCDException:
        raise
    except Exception as e:
        logger.error(f"Update item failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Update item failed: {str(e)}")


@router.delete("/items/{item_id}", status_code=204)
def delete_item_endpoint(item_id: str, db: Session = Depends(get_db)):
    """
    Delete a single item.

    WARNING: This permanently deletes the physical item and all associated circulation history.
    """
    catalog_service.delete_item(db, item_id)
    return Response(status_code=204)


@router.delete("/records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bibliographic_record(record_id: int, db: Session = Depends(get_db)):
    """
    Delete a bibliographic record and all associated items.

    Validates that no items have active loans before deletion.
    CASCADE deletes all items and circulation history.

    **Errors**:
    - 404: Record not found
    - 400: One or more items have active loans (cannot delete)
    """
    # Reuse bulk delete with single ID
    catalog_service.bulk_delete_records(db, [record_id])
    return None
