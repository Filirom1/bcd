"""API boundary tests for the progressive cover picker and chosen cover save."""

import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from src.bcd_api.core.deps import get_db
from src.bcd_api.main import app
from src.bcd_api.models.bibliographic_record import BibliographicRecord
from src.bcd_api.schemas.cover_picker import CoverPickerPreviewResponse, CoverProviderPreview
from src.bcd_api.services.admin.settings import initialize_default_settings


@pytest.fixture
def cover_client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)


def _record(db_session, *, isbn="isbn:9782070612758"):
    record = BibliographicRecord(title="Le Petit Prince", isbn=isbn, medium_type="Livre")
    db_session.add(record)
    db_session.commit()
    return record


def test_cover_options_streams_provider_progress_and_final_response(
    cover_client, db_session, monkeypatch
):
    record = _record(db_session)
    settings = initialize_default_settings(db_session)
    settings.catalog_provider_settings = json.dumps({"bnf": {"enabled": True}})
    db_session.commit()
    final = CoverPickerPreviewResponse(
        identifier="9782070612758",
        providers=[
            CoverProviderPreview(
                source="bnf",
                status="candidate",
                cover_url="https://openapi.bnf.fr/couverture/image?ark=example",
            )
        ],
    )

    async def lookup(identifier, provider_settings, progress_callback=None):
        assert identifier == "9782070612758"
        assert provider_settings["catalog_provider_bnf_enabled"] is True
        progress_callback(
            {
                "source": "bnf",
                "status": "candidate",
                "cover_url": "https://openapi.bnf.fr/couverture/image?ark=example",
                "fallback_urls": [],
                "error": None,
            }
        )
        return final

    monkeypatch.setattr("src.bcd_api.api.v1.catalog.lookup_cover_previews", lookup)

    response = cover_client.post(
        f"/api/v1/catalog/records/{record.id}/cover-options/stream", json={}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: progress\ndata:" in response.text
    assert "event: result\ndata:" in response.text
    assert '"identifier": "9782070612758"' in response.text


def test_cover_options_stream_returns_not_found_for_unknown_record(cover_client):
    response = cover_client.post("/api/v1/catalog/records/9999/cover-options/stream")

    assert response.status_code == 404


def test_patch_saves_explicitly_selected_cover_filename(
    cover_client, db_session, monkeypatch, tmp_path
):
    record = _record(db_session)
    saved_path = tmp_path / "42-bnf-deadbeef1234.jpg"
    saved_path.write_bytes(b"selected cover")
    save_cover = AsyncMock(return_value=saved_path)
    monkeypatch.setattr("src.bcd_api.api.v1.catalog.save_selected_cover", save_cover)

    response = cover_client.patch(
        f"/api/v1/catalog/records/{record.id}",
        json={
            "title": "Le Petit Prince, édition revue",
            "cover_selection": {
                "source": "bnf",
                "identifier": "9782070612758",
                "cover_url": "https://openapi.bnf.fr/couverture/image?ark=example",
            },
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["cover_image"] == saved_path.name
    assert response.json()["title"] == "Le Petit Prince, édition revue"
    assert save_cover.await_args.args[0:2] == (record.id, "isbn:9782070612758")
    assert save_cover.await_args.args[2].source == "bnf"


def test_patch_rejects_cover_for_previous_isbn_when_notice_is_changed(cover_client, db_session):
    record = _record(db_session)

    response = cover_client.patch(
        f"/api/v1/catalog/records/{record.id}",
        json={
            "isbn": "9782010023828",
            "cover_selection": {
                "source": "bnf",
                "identifier": "9782070612758",
                "cover_url": "https://openapi.bnf.fr/couverture/image?ark=example",
            },
        },
    )

    assert response.status_code == 422
    assert "does not match" in response.json()["detail"]


def test_patch_ignores_untrusted_cover_filename_input(cover_client, db_session):
    record = _record(db_session)

    response = cover_client.patch(
        f"/api/v1/catalog/records/{record.id}",
        json={"cover_image": "../../etc/passwd"},
    )

    assert response.status_code == 200
    assert response.json()["cover_image"] is None
