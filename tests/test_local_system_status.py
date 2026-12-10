from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from local_system_status import (
    компонент_состояния_heartbeat,
    компоненты_локальной_инфраструктуры,
)
from system_status import Состояние


def components(backup_dir, marker):
    return {
        item.имя: item
        for item in компоненты_локальной_инфраструктуры(
            backup_directory=backup_dir,
            update_recovery_marker=marker,
        )
    }


def test_unconfigured_backup_and_missing_update_marker_are_reported_truthfully(tmp_path):
    statuses = components(None, tmp_path / "missing-marker")

    assert statuses["Резервная копия"].состояние is Состояние.НЕИЗВЕСТНО
    assert statuses["Резервная копия"].подробности == "Каталог резервных копий не настроен."
    assert statuses["Восстановление обновления"].состояние is Состояние.ОК
    assert "актуальность версии не проверялась" in statuses["Восстановление обновления"].подробности


def test_backup_status_reports_latest_archive_time_without_claiming_integrity(tmp_path, monkeypatch):
    backup_dir = tmp_path / "private-backups"
    backup_dir.mkdir()
    earlier = backup_dir / "first.scbkp"
    latest = backup_dir / "secret-name.scbkp"
    earlier.write_bytes(b"not opened")
    latest.write_bytes(b"opaque")
    os.utime(earlier, (1_700_000_000, 1_700_000_000))
    os.utime(latest, (1_700_000_123, 1_700_000_123))
    (backup_dir / "notes.txt").write_text("ignored", encoding="utf-8")
    monkeypatch.setattr(
        Path, "open",
        lambda *_args, **_kwargs: pytest.fail("Проверка статуса не должна читать архив."),
    )

    statuses = components(backup_dir, tmp_path / "missing-marker")
    backup = statuses["Резервная копия"]

    assert backup.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert datetime.fromtimestamp(1_700_000_123, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") in backup.подробности
    assert "содержимое не проверено" in backup.подробности
    assert str(backup_dir) not in backup.подробности
    assert "secret-name" not in backup.подробности


@pytest.mark.parametrize(("age", "expected"), [
    (-61, "в будущем"),
    (3600, "менее суток"),
    (86400, "сутки или больше"),
])
def test_backup_status_explains_archive_age(tmp_path, monkeypatch, age, expected):
    now = 1_700_000_000
    archive = tmp_path / "store.scbkp"
    archive.write_bytes(b"opaque")
    os.utime(archive, (now - age, now - age))
    monkeypatch.setattr("local_system_status.time.time", lambda: now)

    backup = components(tmp_path, None)["Резервная копия"]

    assert backup.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert expected in backup.подробности
    assert "содержимое не проверено" in backup.подробности


def test_backup_status_shows_verification_only_for_the_latest_matching_archive(tmp_path, monkeypatch):
    import runtime_backup

    source = tmp_path / "source"
    source.mkdir()
    (source / "vouchers.json").write_text("{}", encoding="utf-8")
    archive = tmp_path / "private-name.scbkp"
    phrase = "synthetic-backup-verification-test-0123456789"
    runtime_backup.create_backup(source, archive, phrase)
    monkeypatch.setattr(runtime_backup, "_prompt_passphrase", lambda confirm: phrase)
    assert runtime_backup.main(["verify", "--backup", str(archive), "--record-verification"]) == 0

    status = components(tmp_path, None)["Резервная копия"]
    assert status.состояние is Состояние.ОК
    assert "Проверка записана" in status.подробности
    assert "private-name" not in status.подробности

    newer = tmp_path / "newer.scbkp"
    newer.write_bytes(b"opaque")
    timestamp = archive.stat().st_mtime + 10
    os.utime(newer, (timestamp, timestamp))
    assert "содержимое не проверено" in components(tmp_path, None)["Резервная копия"].подробности
    newer.unlink()

    replacement = tmp_path / "replacement"
    replacement.write_bytes(archive.read_bytes())
    replacement.replace(archive)
    assert "содержимое не проверено" in components(tmp_path, None)["Резервная копия"].подробности


def test_backup_status_keeps_remaining_archive_during_rotation(tmp_path, monkeypatch):
    remaining = tmp_path / "remaining.scbkp"
    removed = tmp_path / "removed.scbkp"
    remaining.write_bytes(b"opaque")
    os.utime(remaining, (1_700_000_123, 1_700_000_123))
    original_iterdir = Path.iterdir

    def list_during_rotation(path):
        if path == tmp_path:
            return iter((removed, remaining))
        return original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", list_during_rotation)
    backup = components(tmp_path, None)["Резервная копия"]

    assert "2023-11-14 22:15 UTC" in backup.подробности
    assert "содержимое не проверено" in backup.подробности


def test_empty_configured_backup_directory_is_a_warning(tmp_path):
    backup_dir = tmp_path / "empty"
    backup_dir.mkdir()

    backup = components(backup_dir, tmp_path / "marker")["Резервная копия"]

    assert backup.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert "архивы .scbkp не найдены" in backup.подробности


def test_present_update_recovery_marker_blocks_healthy_update_status(tmp_path):
    marker = tmp_path / "recovery-required"
    marker.write_text("secret path should not be shown", encoding="utf-8")

    update = components(None, marker)["Восстановление обновления"]

    assert update.состояние is Состояние.ОШИБКА
    assert update.ошибка
    assert "требуется ручная проверка" in update.подробности
    assert "secret path" not in update.подробности
    assert str(marker) not in update.подробности


def test_heartbeat_status_reports_freshness_without_exposing_process_metadata(tmp_path):
    heartbeat = tmp_path / "bot_heartbeat.json"
    heartbeat.write_text(json.dumps({
        "timestamp": 1_700_000_100,
        "pid": 54321,
        "revision": "private-revision-value",
    }), encoding="utf-8")

    component = компонент_состояния_heartbeat(heartbeat, сейчас=1_700_000_110)

    assert component.состояние is Состояние.ОК
    assert "heartbeat" in component.подробности.lower()
    assert "Telegram" in component.подробности
    assert "54321" not in component.подробности
    assert "private-revision-value" not in component.подробности
    assert str(heartbeat) not in component.подробности


def test_heartbeat_status_marks_stale_and_future_timestamps_as_unconfirmed(tmp_path):
    heartbeat = tmp_path / "bot_heartbeat.json"
    heartbeat.write_text(json.dumps({
        "timestamp": 1_700_000_000, "pid": 1, "revision": "a" * 40,
    }), encoding="utf-8")

    stale = компонент_состояния_heartbeat(heartbeat, сейчас=1_700_000_121)
    future = компонент_состояния_heartbeat(heartbeat, сейчас=1_699_999_900)

    assert stale.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert "устарел" in stale.подробности
    assert future.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert "будущем" in future.подробности


def test_heartbeat_status_is_unknown_when_missing_and_error_when_malformed(tmp_path):
    missing = компонент_состояния_heartbeat(tmp_path / "missing.json", сейчас=100)
    malformed_path = tmp_path / "bot_heartbeat.json"
    malformed_path.write_text("{broken", encoding="utf-8")
    malformed = компонент_состояния_heartbeat(malformed_path, сейчас=100)

    assert missing.состояние is Состояние.НЕИЗВЕСТНО
    assert "не подтверждено" in missing.подробности
    assert malformed.состояние is Состояние.ОШИБКА
    assert malformed.ошибка
    assert str(malformed_path) not in malformed.подробности


def test_heartbeat_status_rejects_symlink_before_opening(tmp_path, monkeypatch):
    heartbeat = tmp_path / "bot_heartbeat.json"
    real_lstat = Path.lstat

    def fake_lstat(path):
        if path == heartbeat:
            return SimpleNamespace(
                st_mode=stat.S_IFLNK, st_size=1, st_dev=1, st_ino=1,
            )
        return real_lstat(path)

    monkeypatch.setattr(Path, "lstat", fake_lstat)
    monkeypatch.setattr(
        Path, "open",
        lambda *_args, **_kwargs: pytest.fail("Symlink heartbeat must not be opened."),
    )

    component = компонент_состояния_heartbeat(heartbeat, сейчас=100)

    assert component.состояние is Состояние.ОШИБКА
    assert "недоступен" in component.подробности.lower()
