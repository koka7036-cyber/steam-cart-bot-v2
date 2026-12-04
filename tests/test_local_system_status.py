from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from local_system_status import компоненты_локальной_инфраструктуры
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
