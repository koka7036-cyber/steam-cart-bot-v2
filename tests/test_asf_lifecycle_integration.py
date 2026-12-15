"""Opt-in проверка официального ASF без аккаунтов, IPC и рабочих данных."""

import hashlib
import json
import os
from pathlib import Path
import time

import pytest

from services.asf_windows_host import WindowsAsfProcessHost


_ASF_7010_EXE_SHA256 = "f2effeb44ac7fad18f8fe440ca71ff20a35db1d70c9c296200b517396cd11f05"


def _wait_for_empty_profile(host, profile):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        assert host.inspect().process is not None, "ASF завершился при запуске"
        log = profile / "log.txt"
        if log.exists():
            contents = log.read_text(encoding="utf-8-sig", errors="replace")
            assert "|ERROR|" not in contents and "|FATAL|" not in contents
            if "RegisterBots()" in contents:
                return
        time.sleep(0.25)
    pytest.fail("ASF не завершил регистрацию пустого профиля")


@pytest.mark.skipif(
    os.name != "nt" or not os.environ.get("STEAM_CART_ASF_SMOKE_EXE"),
    reason="Нужна явно указанная официальная сборка ASF для изолированной проверки Windows",
)
def test_two_empty_asf_profiles_start_and_stop(tmp_path, monkeypatch):
    executable = Path(os.environ["STEAM_CART_ASF_SMOKE_EXE"]).resolve(strict=True)
    with executable.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == _ASF_7010_EXE_SHA256
    for key in list(os.environ):
        if key.upper().startswith("ASF_"):
            monkeypatch.delenv(key)

    hosts = []
    for name in ("first", "second"):
        profile = tmp_path / name
        config = profile / "config"
        config.mkdir(parents=True)
        (config / "ASF.json").write_text(json.dumps({
            "IPC": False, "Headless": True, "AutoRestart": False,
            "UpdateChannel": 0, "UpdatePeriod": 0,
        }), encoding="utf-8")
        hosts.append(WindowsAsfProcessHost(executable, profile, _ASF_7010_EXE_SHA256))

    try:
        for host, name in zip(hosts, ("first", "second")):
            host.start(_ASF_7010_EXE_SHA256)
            _wait_for_empty_profile(host, tmp_path / name)
        for host in reversed(hosts):
            identity = host.inspect().process
            assert identity is not None
            host.stop(identity)
            assert host.inspect().process is None
    finally:
        # При сбое завершаем только созданные этим тестом дочерние процессы.
        for host in reversed(hosts):
            child = host._child
            if child is not None and child.poll() is None:
                child.kill()
                child.wait(timeout=10)
