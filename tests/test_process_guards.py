import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from runtime.process_guards import (
    acquire_posix_file_lock,
    acquire_store_data_lock,
    acquire_store_snapshot_guard,
)


def test_store_data_lock_is_shared_between_processes(tmp_path):
    child_probe = (
        "import sys; from runtime.process_guards import acquire_store_data_lock; "
        "lock = acquire_store_data_lock(sys.argv[1]); "
        "sys.exit(1 if lock is None else 0)"
    )
    args = [sys.executable, "-c", child_probe, str(tmp_path / ".")]
    first = acquire_store_data_lock(tmp_path)
    assert first is not None
    with first:
        assert subprocess.run(args, timeout=10).returncode == 1
    assert subprocess.run(args, timeout=10).returncode == 0


def test_store_snapshot_guard_is_shared_between_processes(tmp_path):
    child_probe = (
        "import sys; from runtime.process_guards import acquire_store_snapshot_guard; "
        "lock = acquire_store_snapshot_guard(sys.argv[1]); "
        "sys.exit(1 if lock is None else 0)"
    )
    args = [sys.executable, "-c", child_probe, str(tmp_path / ".")]
    first = acquire_store_snapshot_guard(tmp_path)
    assert first is not None
    with first:
        assert subprocess.run(args, timeout=10).returncode == 1
    assert subprocess.run(args, timeout=10).returncode == 0


def _install_fake_fcntl(monkeypatch):
    held = {}

    def flock(descriptor, _operation):
        for inode, owner_descriptor in list(held.items()):
            try:
                os.fstat(owner_descriptor)
            except OSError:
                held.pop(inode, None)
        info = os.fstat(descriptor)
        inode = (info.st_dev, info.st_ino)
        if inode in held and held[inode] != descriptor:
            raise BlockingIOError
        held[inode] = descriptor

    monkeypatch.setitem(
        sys.modules,
        "fcntl",
        SimpleNamespace(LOCK_EX=1, LOCK_NB=2, flock=flock),
    )
    monkeypatch.setattr("runtime.process_guards.os.fchmod", lambda *_args: None, raising=False)


@pytest.mark.parametrize("name", ["", "Bad Name", "../escape", "x" * 49])
def test_process_lock_rejects_invalid_name_before_platform_import(name):
    with pytest.raises(ValueError, match="invalid process lock name"):
        acquire_posix_file_lock(name, Path.cwd())


@pytest.mark.parametrize("timeout_ms", [True, -1, 1.5, "10"])
def test_process_lock_rejects_invalid_timeout_before_platform_import(timeout_ms):
    with pytest.raises(ValueError, match="invalid process lock timeout"):
        acquire_posix_file_lock("test-lock", Path.cwd(), timeout_ms=timeout_ms)


def test_posix_lock_control_flow_rejects_duplicate_and_releases(monkeypatch, tmp_path):
    _install_fake_fcntl(monkeypatch)
    monkeypatch.setattr("runtime.process_guards.tempfile.gettempdir", lambda: str(tmp_path))

    first = acquire_posix_file_lock("polling", tmp_path)
    assert first is not None
    assert acquire_posix_file_lock("polling", tmp_path) is None

    first.close()
    second = acquire_posix_file_lock("polling", tmp_path)
    assert second is not None
    second.close()


def test_posix_lock_control_flow_times_out_when_busy(monkeypatch, tmp_path):
    _install_fake_fcntl(monkeypatch)
    monkeypatch.setattr("runtime.process_guards.tempfile.gettempdir", lambda: str(tmp_path))
    first = acquire_posix_file_lock("deployment", tmp_path)
    assert first is not None
    try:
        with pytest.raises(TimeoutError, match="process lock remained busy"):
            acquire_posix_file_lock("deployment", tmp_path, timeout_ms=25)
    finally:
        first.close()


@pytest.mark.skipif(os.name == "nt", reason="POSIX flock is exercised on Linux CI")
def test_posix_process_lock_blocks_duplicate_and_releases_on_close(tmp_path):
    first = acquire_posix_file_lock("polling", tmp_path)
    assert first is not None
    assert acquire_posix_file_lock("polling", tmp_path) is None

    first.close()
    second = acquire_posix_file_lock("polling", tmp_path)
    assert second is not None
    second.close()


@pytest.mark.skipif(os.name == "nt", reason="POSIX flock is exercised on Linux CI")
def test_posix_process_lock_timeout_is_bounded(tmp_path):
    first = acquire_posix_file_lock("deployment", tmp_path)
    assert first is not None
    try:
        with pytest.raises(TimeoutError, match="process lock remained busy"):
            acquire_posix_file_lock("deployment", tmp_path, timeout_ms=25)
    finally:
        first.close()
