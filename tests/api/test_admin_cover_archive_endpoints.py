"""API tests for ZIP import/export of local cover images."""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from src.bcd_api.core.deps import get_db as admin_get_db
from src.bcd_api.main import app
from src.bcd_api.models.bibliographic_record import BibliographicRecord

ISBN = "9782070612758"
JPEG = b"\xff\xd8\xff\xe0test-jpeg-data"


def cover_archive(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for filename, content in entries:
            archive.writestr(filename, content)
    return buffer.getvalue()


@pytest.fixture
def cover_client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[admin_get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_import_cover_zip_associates_matching_record_and_export_round_trips(
    cover_client, db_session, monkeypatch, tmp_path
):
    record = BibliographicRecord(isbn=ISBN, title="A book", medium_type="Book")
    db_session.add(record)
    db_session.flush()
    monkeypatch.setattr("src.bcd_api.api.v1.admin.app_settings.covers_dir_path", str(tmp_path))
    upload = cover_archive(
        [
            (f"../../outside/{ISBN}.jpg", JPEG),
            ("README.txt", b"not a cover"),
        ]
    )

    response = cover_client.post(
        "/api/v1/admin/covers/import",
        files={"file": ("covers.zip", upload, "application/zip")},
    )

    assert response.status_code == 200
    assert response.json()["imported"] == 1
    assert response.json()["associated"] == 1
    assert record.cover_image == f"{ISBN}.jpg"
    assert (tmp_path / f"{ISBN}.jpg").read_bytes() == JPEG
    unsafe_destination = (tmp_path / f"../../outside/{ISBN}.jpg").resolve()
    assert not unsafe_destination.exists()

    exported = cover_client.get("/api/v1/admin/covers/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        assert archive.namelist() == [f"{ISBN}.jpg"]
        assert archive.read(f"{ISBN}.jpg") == JPEG


def test_import_does_not_overwrite_an_existing_cover(
    cover_client, db_session, monkeypatch, tmp_path
):
    record = BibliographicRecord(isbn=ISBN, title="A book", medium_type="Book")
    db_session.add(record)
    db_session.flush()
    existing = tmp_path / f"{ISBN}.jpg"
    existing.write_bytes(b"existing cover")
    monkeypatch.setattr("src.bcd_api.api.v1.admin.app_settings.covers_dir_path", str(tmp_path))

    response = cover_client.post(
        "/api/v1/admin/covers/import",
        files={
            "file": (
                "covers.zip",
                cover_archive([(f"{ISBN}.jpg", JPEG)]),
                "application/zip",
            )
        },
    )

    assert response.status_code == 200
    assert response.json()["imported"] == 0
    assert response.json()["skipped"] == 1
    assert response.json()["associated"] == 1
    assert record.cover_image == existing.name
    assert existing.read_bytes() == b"existing cover"


def test_import_cover_zip_rejects_non_zip_upload(cover_client, monkeypatch, tmp_path):
    monkeypatch.setattr("src.bcd_api.api.v1.admin.app_settings.covers_dir_path", str(tmp_path))

    response = cover_client.post(
        "/api/v1/admin/covers/import",
        files={"file": ("covers.zip", b"not a zip", "application/zip")},
    )

    assert response.status_code == 400
    assert not list(tmp_path.glob("*"))
