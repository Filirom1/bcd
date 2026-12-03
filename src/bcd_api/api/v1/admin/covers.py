"""Book-cover administration endpoints."""

import logging
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ....core.deps import get_db
from ....services.cover_download_service import cover_download_manager

logger = logging.getLogger(__name__)
router = APIRouter()

# Preserve the shared manager state and public compatibility names.
_download_lock = cover_download_manager._lock
_download_status = cover_download_manager._status
_download_missing_covers_task = cover_download_manager._run_missing_cover_download


@router.post("/covers/backfill")
def backfill_covers(db: Session = Depends(get_db)):
    """Associate existing cached cover files with bibliographic records."""
    from . import admin_service, app_settings

    result = admin_service.backfill_covers_logic(db, app_settings.covers_dir_path)
    logger.info(
        "Cover backfill: %s records updated, %s broken references cleaned, %s records scanned",
        result["updated"],
        result["cleaned"],
        result["scanned"],
    )
    return result


@router.post("/covers/import")
def import_covers(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Import ISBN-named JPEG covers from a ZIP archive."""
    from ....services import cover_archive_service
    from . import app_settings

    archive_data = file.file.read(cover_archive_service.MAX_ARCHIVE_BYTES + 1)
    try:
        return cover_archive_service.import_cover_archive(
            db,
            archive_data,
            Path(app_settings.covers_dir_path or "data/covers"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Cover archive import failed")
        raise HTTPException(status_code=500, detail="Cover archive import failed.") from exc


@router.get("/covers/export")
def export_covers():
    """Download all local JPEG cover cache files as a ZIP archive."""
    from ....services.cover_archive_service import create_cover_archive
    from . import app_settings

    archive_path = create_cover_archive(Path(app_settings.covers_dir_path or "data/covers"))
    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename="bcd-covers.zip",
        background=BackgroundTask(archive_path.unlink, missing_ok=True),
    )


@router.post("/covers/download-missing")
def start_download_missing_covers(background_tasks: BackgroundTasks):
    """Start a background task to download missing covers."""
    return cover_download_manager.start_missing_cover_download(background_tasks)


@router.get("/covers/download-missing/status")
def get_download_missing_covers_status():
    """Get the status of the background cover download task."""
    return cover_download_manager.get_status()


@router.post("/covers/download-missing/cancel")
def cancel_download_missing_covers():
    """Cancel the background cover download task."""
    return cover_download_manager.cancel()
