"""Проверки только на временных файлах SQLite."""
import json
from pathlib import Path
import subprocess
import sqlite3
import sys

from scripts import check_single_host_storage as probe


def test_linux_mount_selection_and_escaped_paths():
    mounts = "\n".join([
        "1 0 0:1 / / rw - ext4 /dev/root rw",
        r"2 1 0:2 / /srv/shared\040data rw - nfs4 host:/share rw",
        r"3 1 0:3 / /srv/shared\040data/local rw - xfs /dev/disk rw",
        "4 1 0:4 / /srv/overlay rw - overlay overlay rw",
        "broken",
    ])
    assert probe._linux_fs_status(Path("/srv/shared data/orders"), mounts) == "fail"
    assert probe._linux_fs_status(Path("/srv/shared data/local/orders"), mounts) == "pass"
    assert probe._linux_fs_status(Path("/srv/overlay/orders"), mounts) == "unknown"
    assert probe._linux_fs_status(Path("/srv/other"), mounts) == "pass"
    assert probe._linux_fs_status(Path("/srv/other"), "") == "unknown"


def test_real_lock_backup_and_clock_are_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "filesystem_status", lambda _: "pass")
    sentinel = tmp_path / "existing.sqlite"
    sentinel.write_bytes(b"untouched")
    result = probe.check_storage(tmp_path)
    assert result["checks"]["locking"] == "pass"
    assert result["checks"]["backup_restore"] == "pass"
    assert result["checks"]["sqlite_clock"] == "pass"
    assert result["checks"]["private_directory"] == ("pass" if sys.platform != "win32" else "unknown")
    assert list(tmp_path.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"untouched"
    assert str(tmp_path) not in json.dumps(result)


def test_network_filesystem_never_creates_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "filesystem_status", lambda _: "fail")
    def forbidden(*args, **kwargs):
        raise AssertionError("Не следует создавать временные файлы")
    monkeypatch.setattr(probe.tempfile, "TemporaryDirectory", forbidden)
    result = probe.check_storage(tmp_path)
    assert result["status"] == "fail"
    assert result["checks"]["filesystem"] == "fail"
    assert not list(tmp_path.iterdir())


def test_missing_path_is_redacted_and_not_created(tmp_path):
    missing = tmp_path / "secret-path"
    result = probe.check_storage(missing)
    assert result["status"] == "fail"
    assert "secret-path" not in json.dumps(result)
    assert not missing.exists()


def test_unknown_filesystem_does_not_claim_success(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "filesystem_status", lambda _: "unknown")
    result = probe.check_storage(tmp_path)
    assert result["status"] == "unknown"
    assert result["checks"]["locking"] == "pass"


def test_failed_worker_cleans_own_files_and_redacts(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "filesystem_status", lambda _: "pass")
    def fail(*_):
        raise RuntimeError("sensitive path")
    monkeypatch.setattr(probe, "_run_worker", fail)
    result = probe.check_storage(tmp_path)
    assert result["status"] == "fail"
    assert "sensitive" not in json.dumps(result)
    assert not list(tmp_path.iterdir())


def test_cli_exit_codes_and_internal_worker_rejects_other_database(tmp_path):
    script = str(Path(probe.__file__).resolve())
    missing = tmp_path / "missing"
    result = subprocess.run([sys.executable, script, str(missing)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "fail"
    assert str(missing) not in result.stdout + result.stderr
    other = tmp_path / "other.sqlite"
    other.write_bytes(b"unchanged")
    result = subprocess.run([sys.executable, script, "--internal-worker", str(other)],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 1
    assert other.read_bytes() == b"unchanged"


def test_worker_rejects_foreign_database_even_with_matching_name(tmp_path):
    directory = tmp_path / "steam-cart-probe-foreign"
    directory.mkdir()
    database = directory / "probe.sqlite"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE probe_token (nonce TEXT NOT NULL)")
        db.execute("INSERT INTO probe_token VALUES (?)", ("a" * 64,))
        db.execute("CREATE TABLE probe (value INTEGER NOT NULL)")
        db.execute("INSERT INTO probe VALUES (1)")
    result = subprocess.run(
        [sys.executable, str(Path(probe.__file__).resolve()), "--internal-worker", str(database)],
        input="b" * 64, capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT value FROM probe").fetchall() == [(1,)]
        assert db.execute("SELECT nonce FROM probe_token").fetchall() == [("a" * 64,)]
