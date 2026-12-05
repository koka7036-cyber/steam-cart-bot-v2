import json
import time

import pytest
from offline_recovery import InterProcessFileLock, OfflineRecoveryError, verify_backup
from scheduled_backup import ScheduledBackupWorker, default_backup_root


def _wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_default_backup_root_uses_configured_path_outside_runtime(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    configured = tmp_path / "safe-backups"
    monkeypatch.setenv("CARDBOT_BACKUP_DIR", str(configured))

    assert default_backup_root(runtime) == configured.resolve()


def test_default_backup_root_rejects_runtime_subdirectory(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("CARDBOT_BACKUP_DIR", str(runtime / "backups"))

    with pytest.raises(OfflineRecoveryError, match="вне runtime-каталога"):
        default_backup_root(runtime)


def test_worker_creates_verified_backups_and_stops_cleanly(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "playerok_orders.json").write_text(
        '{"orders": {"synthetic-deal": {}}}', encoding="utf-8"
    )
    root = tmp_path / "backups"
    worker = ScheduledBackupWorker(
        runtime,
        root,
        lock=InterProcessFileLock(tmp_path / "runtime.lock", timeout=3),
        interval_seconds=0.03,
    )

    assert worker.start()
    assert _wait_for(lambda: worker.status()["successful_backups"] >= 1)
    assert worker.stop(timeout=2)

    status = worker.status()
    assert status["last_error"] is None
    snapshots = sorted(root.glob("steam-cart-bot-backup-*"))
    assert snapshots
    assert all(verify_backup(snapshot)["valid"] for snapshot in snapshots)
    restore_dir = tmp_path / "isolated-restore"
    restore_dir.mkdir()
    restored_file = restore_dir / "playerok_orders.json"
    restored_file.write_bytes((snapshots[-1] / "playerok_orders.json").read_bytes())
    assert restored_file.read_bytes() == (runtime / "playerok_orders.json").read_bytes()
    restored = json.loads(restored_file.read_text(encoding="utf-8"))
    assert "synthetic-deal" in restored["orders"]


def test_worker_retries_after_backup_failure_and_preserves_existing_backups(
    tmp_path, monkeypatch
):
    import scheduled_backup

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    root = tmp_path / "backups"
    existing = root / "previous-verified-copy"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("preserve", encoding="utf-8")
    attempts = 0
    original = scheduled_backup.create_backup

    def fail_once(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("synthetic backup error")
        return original(*args, **kwargs)

    monkeypatch.setattr(scheduled_backup, "create_backup", fail_once)
    worker = ScheduledBackupWorker(
        runtime,
        root,
        lock=InterProcessFileLock(tmp_path / "runtime.lock", timeout=3),
        interval_seconds=0.03,
    )

    assert worker.start()
    assert _wait_for(lambda: worker.status()["successful_backups"] >= 1)
    assert worker.stop(timeout=2)

    assert attempts >= 2
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "preserve"
    assert worker.status()["last_error"] is None
