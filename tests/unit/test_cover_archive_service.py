"""Unit tests for local cover ZIP archive validation and storage."""

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.bcd_api.services import cover_archive_service as service

ISBN = "9782070612758"
JPEG = b"\xff\xd8\xff\xe0cover"


def make_archive(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for filename, content in entries:
            archive.writestr(filename, content)
    return buffer.getvalue()


def test_canonical_isbn_accepts_isbn10_and_rejects_other_identifiers():
    assert service._canonical_isbn("isbn: 2-0706-1275-9") == ISBN
    assert service._canonical_isbn(None) is None
    assert service._canonical_isbn("") is None
    assert service._canonical_isbn("issn:1234-5678") is None
    assert service._canonical_isbn("not-an-isbn") is None


def test_archive_import_skips_noncover_invalid_and_duplicate_entries():
    data = make_archive(
        [
            (f"nested/{ISBN}.jpg", JPEG),
            (f"duplicate/{ISBN}.jpeg", JPEG),
            ("not-an-isbn.jpg", JPEG),
            (f"{ISBN}.png", JPEG),
            (f"{ISBN[:-1]}0.jpg", b"not a JPEG"),
        ]
    )

    covers, skipped = service._read_archive_entries(data)

    assert covers == {f"{ISBN}.jpg": JPEG}
    assert skipped == 4


def test_archive_import_enforces_expanded_size_limit(monkeypatch):
    monkeypatch.setattr(service, "MAX_EXPANDED_BYTES", 4)
    data = make_archive([("README.txt", b"12345")])

    with pytest.raises(ValueError, match="Expanded cover archive"):
        service._read_archive_entries(data)


def test_import_removes_new_files_when_database_commit_fails(tmp_path: Path):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [
        SimpleNamespace(isbn=ISBN, cover_image=None)
    ]
    db.commit.side_effect = RuntimeError("database unavailable")

    with pytest.raises(RuntimeError, match="database unavailable"):
        service.import_cover_archive(db, make_archive([(f"{ISBN}.jpg", JPEG)]), tmp_path)

    assert not (tmp_path / f"{ISBN}.jpg").exists()
    db.rollback.assert_called_once()


def test_export_includes_only_local_jpeg_files(tmp_path: Path):
    (tmp_path / f"{ISBN}.jpg").write_bytes(JPEG)
    (tmp_path / "other.jpeg").write_bytes(b"jpeg")
    (tmp_path / "not-a-cover.png").write_bytes(b"png")

    archive_path = service.create_cover_archive(tmp_path)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            assert set(archive.namelist()) == {f"{ISBN}.jpg", "other.jpeg"}
            assert archive.read(f"{ISBN}.jpg") == JPEG
    finally:
        archive_path.unlink(missing_ok=True)
