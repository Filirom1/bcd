from unittest.mock import MagicMock

from src.bcd_api.api.v1 import admin


def test_cover_download_status_and_cancel():
    admin._download_status.update(scanning=False, cancelled=False, error=None)
    admin._download_status.update(running=True, processed=2, total=5, found=1)
    status = admin.get_download_missing_covers_status()
    assert status["running"] is True
    assert admin.cancel_download_missing_covers()["status"] == "cancelling"
    assert admin.cancel_download_missing_covers()["status"] == "not_running"
    admin._download_status.update(running=False, scanning=False, cancelled=False, error=None)


def test_start_cover_download_schedules_task():
    admin._download_status["running"] = False
    admin._download_status["scanning"] = False
    background = MagicMock()
    result = admin.start_download_missing_covers(background)
    assert result["status"] == "started"
    background.add_task.assert_called_once_with(admin._download_missing_covers_task)
    admin._download_status.update(running=False, scanning=False)


def test_start_cover_download_does_not_duplicate_running_task():
    admin._download_status["running"] = True
    admin._download_status["scanning"] = False
    background = MagicMock()
    result = admin.start_download_missing_covers(background)
    assert result["status"] == "already_running"
    background.add_task.assert_not_called()
    admin._download_status.update(running=False, scanning=False)


def test_backfill_covers_updates_cached_records(monkeypatch, tmp_path):
    record = MagicMock(isbn="123", cover_image=None)
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [record]
    monkeypatch.setattr(admin.app_settings, "covers_dir_path", str(tmp_path))
    monkeypatch.setattr(
        "src.bcd_api.services.external.covers.service.find_cached_cover",
        lambda isbn, covers_dir: "123.jpg",
    )
    result = admin.backfill_covers(db)
    assert result == {"updated": 1, "cleaned": 0, "scanned": 1}
    assert record.cover_image == "123.jpg"
    db.commit.assert_called_once()


def test_backfill_covers_clears_references_to_deleted_files(monkeypatch, tmp_path):
    missing = MagicMock(isbn="9780000000000", cover_image="deleted.jpg")
    cached = MagicMock(isbn="9781111111111", cover_image="cached.jpg")
    (tmp_path / "cached.jpg").write_bytes(b"image")

    db = MagicMock()
    db.query.return_value.filter.return_value.all.side_effect = [
        [missing, cached],
        [],
    ]
    monkeypatch.setattr(admin.app_settings, "covers_dir_path", str(tmp_path))

    result = admin.backfill_covers(db)

    assert result == {"updated": 0, "cleaned": 1, "scanned": 0}
    assert missing.cover_image is None
    assert cached.cover_image == "cached.jpg"
    db.commit.assert_called_once()
