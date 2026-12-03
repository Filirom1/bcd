"""Import and export local cover images as safe, ISBN-named ZIP archives."""

import io
import logging
import re
import tempfile
import zipfile
from pathlib import Path
from typing import BinaryIO

from sqlalchemy.orm import Session

from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.services.external.cover import _isbn10_to_isbn13
from src.shared.validators import validate_isbn

logger = logging.getLogger(__name__)

MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10_000
MAX_COVER_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 200 * 1024 * 1024
_SUPPORTED_EXTENSIONS = {".jpg", ".jpeg"}
_JPEG_SIGNATURE = b"\xff\xd8\xff"


def _canonical_isbn(value: str | None) -> str | None:
    """Return a validated ISBN-13/ISBN-10 cache stem, or None for other IDs."""
    if not value:
        return None
    value = value.strip()
    if value.lower().startswith("issn:"):
        return None
    if value.lower().startswith("isbn:"):
        value = value[5:]
    normalized = re.sub(r"[-.\s]", "", value).upper()
    if not validate_isbn(normalized):
        return None
    return _isbn10_to_isbn13(normalized) if len(normalized) == 10 else normalized


def _read_archive_entries(archive_data: bytes) -> tuple[dict[str, bytes], int]:
    if len(archive_data) > MAX_ARCHIVE_BYTES:
        raise ValueError("Cover archive exceeds the maximum upload size.")

    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError("Uploaded file is not a valid ZIP archive.") from exc

    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise ValueError("Cover archive contains too many files.")
        if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ValueError("Expanded cover archive exceeds the maximum size.")

        covers: dict[str, bytes] = {}
        skipped = 0
        for entry in entries:
            if entry.is_dir():
                continue
            # ZIP names use '/' by convention, but normalize backslashes too.
            filename = entry.filename.replace("\\", "/").rsplit("/", 1)[-1]
            path = Path(filename)
            if path.suffix.lower() not in _SUPPORTED_EXTENSIONS:
                skipped += 1
                continue
            isbn = _canonical_isbn(path.stem)
            if isbn is None:
                skipped += 1
                continue
            if entry.file_size > MAX_COVER_BYTES:
                raise ValueError(f"Cover file {filename!r} exceeds the maximum image size.")

            try:
                with archive.open(entry) as image_file:
                    image_data = image_file.read(MAX_COVER_BYTES + 1)
            except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                raise ValueError(f"Cover archive contains a damaged file: {filename!r}.") from exc
            if len(image_data) > MAX_COVER_BYTES:
                raise ValueError(f"Cover file {filename!r} exceeds the maximum image size.")
            if not image_data.startswith(_JPEG_SIGNATURE):
                skipped += 1
                continue

            target_name = f"{isbn}.jpg"
            if target_name in covers:
                skipped += 1
                continue
            covers[target_name] = image_data

    if not covers:
        raise ValueError("No valid ISBN-named JPEG covers were found in the ZIP archive.")
    return covers, skipped


def import_cover_archive(db: Session, archive_data: bytes, covers_dir: Path) -> dict[str, int]:
    """Safely add JPEG covers and associate imported files with matching records.

    Existing cache files are never overwritten. The archive is fully validated
    before any file is written, and files created by a failed DB transaction are
    removed again.
    """
    covers, skipped = _read_archive_entries(archive_data)
    covers_dir.mkdir(parents=True, exist_ok=True)
    created_paths: list[Path] = []

    associated = 0
    try:
        for filename, image_data in covers.items():
            destination = covers_dir / filename
            try:
                with destination.open("xb") as cover_file:
                    created_paths.append(destination)
                    cover_file.write(image_data)
            except FileExistsError:
                skipped += 1

        covers_root = covers_dir.resolve()
        available_names = {
            filename
            for filename in covers
            if (covers_dir / filename).is_file()
            and (covers_dir / filename).resolve().parent == covers_root
        }
        if available_names:
            records = (
                db.query(BibliographicRecord)
                .filter(
                    BibliographicRecord.cover_image.is_(None),
                    BibliographicRecord.isbn.isnot(None),
                )
                .all()
            )
            for record in records:
                canonical_isbn = _canonical_isbn(record.isbn)
                filename = f"{canonical_isbn}.jpg" if canonical_isbn else None
                if filename in available_names:
                    record.cover_image = filename
                    associated += 1
            if associated:
                db.commit()
    except Exception:
        db.rollback()
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise

    logger.info(
        "Imported %s cover(s) and associated %s catalog record(s)", len(created_paths), associated
    )
    return {"imported": len(created_paths), "associated": associated, "skipped": skipped}


def create_cover_archive(covers_dir: Path) -> Path:
    """Create a temporary ZIP containing local JPEG cover files and return its path."""
    covers_root = covers_dir.resolve()
    covers_dir.mkdir(parents=True, exist_ok=True)
    temp_file: BinaryIO | None = None
    try:
        temp_file = tempfile.NamedTemporaryFile(prefix="bcd-covers-", suffix=".zip", delete=False)
        archive_path = Path(temp_file.name)
        temp_file.close()
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(covers_dir.iterdir(), key=lambda item: item.name.casefold()):
                if path.suffix.lower() not in _SUPPORTED_EXTENSIONS or not path.is_file():
                    continue
                if path.resolve().parent != covers_root:
                    continue
                archive.write(path, arcname=path.name)
        return archive_path
    except Exception:
        if temp_file is not None:
            Path(temp_file.name).unlink(missing_ok=True)
        raise
