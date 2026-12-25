"""Изолированная проверка свойств каталога для односерверного SQLite."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time


_LOCAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs"}
_NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "ceph",
               "glusterfs", "fuse.sshfs", "fuse.rclone", "afs"}


def _mount_unescape(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value)


def _linux_fs_status(target: Path, mountinfo: str) -> str:
    """Выбрать наиболее глубокую точку монтирования без вывода её пути."""
    candidates = []
    for line in mountinfo.splitlines():
        try:
            left, right = line.split(" - ", 1)
            mount = Path(_mount_unescape(left.split()[4]))
            fs = right.split()[0].lower()
            if target == mount or mount in target.parents:
                candidates.append((len(mount.parts), fs))
        except (ValueError, IndexError):
            continue
    if not candidates:
        return "unknown"
    fs = max(candidates, key=lambda item: item[0])[1]
    if fs in _NETWORK_FS or fs.startswith(("nfs", "fuse.sshfs")):
        return "fail"
    return "pass" if fs in _LOCAL_FS else "unknown"


def filesystem_status(target: Path) -> str:
    try:
        if sys.platform.startswith("linux"):
            data = Path("/proc/self/mountinfo").read_text(encoding="utf-8")
            return _linux_fs_status(target, data)
        if os.name == "nt":
            root = target.anchor
            if not root:
                return "unknown"
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(str(root))
            if drive_type == 4:
                return "fail"
            return "pass" if drive_type == 3 else "unknown"
    except (OSError, ValueError, AttributeError):
        pass
    return "unknown"


def _connect(path: Path, timeout: float = 1.0) -> sqlite3.Connection:
    return sqlite3.connect(path.as_uri() + "?mode=rw", uri=True,
                           timeout=timeout, isolation_level=None)


def _worker(path: Path, nonce: str) -> str:
    with contextlib.closing(_connect(path, 0.25)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT nonce FROM probe_token").fetchone()
            if not row or not isinstance(row[0], str) or not secrets.compare_digest(row[0], nonce):
                db.execute("ROLLBACK")
                raise ValueError("Пробная база не подтверждена")
            db.execute("INSERT INTO probe VALUES (2)")
            db.execute("COMMIT")
            return "acquired"
        except sqlite3.OperationalError as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            if code is not None and (code & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return "locked"
            raise


def _run_worker(path: Path, nonce: str) -> str:
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--internal-worker", str(path)],
        input=nonce, capture_output=True, text=True, timeout=8, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Проверка дочернего процесса не выполнена")
    response = result.stdout.strip()
    if response not in {"locked", "acquired"}:
        raise RuntimeError("Некорректный ответ дочернего процесса")
    return response


def _check_sqlite(directory: Path) -> dict[str, str]:
    checks = {"locking": "unknown", "backup_restore": "unknown", "sqlite_clock": "unknown"}
    path = directory / "probe.sqlite"
    with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db:
        nonce = secrets.token_hex(32)
        db.execute("CREATE TABLE probe_token (nonce TEXT NOT NULL)")
        db.execute("INSERT INTO probe_token VALUES (?)", (nonce,))
        db.execute("CREATE TABLE probe (value INTEGER NOT NULL)")
        db.execute("INSERT INTO probe VALUES (1)")
        before = time.time()
        sqlite_now = int(db.execute("SELECT strftime('%s', 'now')").fetchone()[0])
        after = time.time()
        checks["sqlite_clock"] = "pass" if before - 2 <= sqlite_now <= after + 2 else "fail"
        db.execute("BEGIN IMMEDIATE")
        try:
            blocked = _run_worker(path, nonce)
        finally:
            db.execute("ROLLBACK")
        acquired = _run_worker(path, nonce)
        rows = db.execute("SELECT value FROM probe ORDER BY value").fetchall()
        checks["locking"] = "pass" if blocked == "locked" and acquired == "acquired" and rows == [(1,), (2,)] else "fail"
        backup = directory / "backup.sqlite"
        with contextlib.closing(sqlite3.connect(backup)) as copy:
            db.backup(copy)
        restored = directory / "restored.sqlite"
        with contextlib.closing(sqlite3.connect(backup)) as copy:
            with contextlib.closing(sqlite3.connect(restored)) as recovery:
                copy.backup(recovery)
                integrity = recovery.execute("PRAGMA integrity_check").fetchall()
                restored_rows = recovery.execute("SELECT value FROM probe ORDER BY value").fetchall()
                checks["backup_restore"] = "pass" if integrity == [("ok",)] and restored_rows == rows else "fail"
    return checks


def check_storage(directory: Path) -> dict:
    checks = {"filesystem": "unknown", "private_directory": "unknown",
              "locking": "unknown", "backup_restore": "unknown", "sqlite_clock": "unknown"}
    try:
        target = directory.resolve(strict=True)
        if not target.is_dir():
            raise ValueError("Требуется существующий каталог")
        checks["filesystem"] = filesystem_status(target)
        if checks["filesystem"] == "fail":
            return _report(checks)
        with tempfile.TemporaryDirectory(prefix="steam-cart-probe-", dir=target) as temporary:
            probe = Path(temporary)
            if os.name == "posix":
                checks["private_directory"] = "pass" if probe.stat().st_mode & 0o077 == 0 else "fail"
            checks.update(_check_sqlite(probe))
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError):
        checks["probe"] = "fail"
    return _report(checks)


def _report(checks: dict[str, str]) -> dict:
    status = "fail" if "fail" in checks.values() else "unknown" if "unknown" in checks.values() else "pass"
    return {"status": status, "checks": checks}


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--internal-worker":
        try:
            path = Path(sys.argv[2]).resolve(strict=True)
            if path.name != "probe.sqlite" or not path.parent.name.startswith("steam-cart-probe-"):
                return 1
            nonce = sys.stdin.read(65)
            if not re.fullmatch(r"[0-9a-f]{64}", nonce):
                return 1
            print(_worker(path, nonce))
            return 0
        except (OSError, ValueError, sqlite3.Error):
            return 1
    parser = argparse.ArgumentParser(description="Проверка каталога на временных SQLite-файлах")
    parser.add_argument("directory", type=Path, help="Существующий каталог данных")
    args = parser.parse_args()
    report = check_storage(args.directory)
    print(json.dumps(report, ensure_ascii=False))
    return {"pass": 0, "fail": 1, "unknown": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
