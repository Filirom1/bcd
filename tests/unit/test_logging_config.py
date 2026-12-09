import os
from pathlib import Path

from src.bcd_api.core.logging_config import _rotate_log


def test_rotate_log_moves_previous_file_to_backup(tmp_path):
    log_file = tmp_path / "bcd.log"
    log_file.write_text("previous run", encoding="utf-8")

    selected_log = _rotate_log(log_file)

    assert selected_log == log_file
    assert not log_file.exists()
    assert (tmp_path / "bcd.log.1").read_text(encoding="utf-8") == "previous run"


def test_rotate_log_uses_process_file_when_windows_locks_log(tmp_path, monkeypatch):
    log_file = tmp_path / "bcd.log"
    log_file.write_text("locked previous run", encoding="utf-8")
    original_rename = Path.rename

    def rename_or_fail(path, target):
        if path == log_file:
            raise PermissionError("file is locked")
        return original_rename(path, target)

    monkeypatch.setattr(Path, "rename", rename_or_fail)

    selected_log = _rotate_log(log_file)

    assert selected_log == tmp_path / f"bcd-{os.getpid()}.log"
    assert log_file.read_text(encoding="utf-8") == "locked previous run"
