import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from services import windows_update_bridge as bridge_module


@pytest.fixture
def prepared(tmp_path):
    root = tmp_path / "project"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts/install_staged_windows_update.ps1").touch()
    directory = root / "var/update-staging" / ("a" * 32)
    directory.mkdir(parents=True)
    archive = directory / "SteamCartManager-3.0.1-playerok.zip"
    archive.write_bytes(b"synthetic archive")
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    bridge = bridge_module.DesktopUpdateBridge(root, "playerok")
    bridge._register({"каталог": directory.relative_to(root).as_posix(), "версия": "3.0.1", "sha256": checksum})
    class Window:
        url = "http://127.0.0.1:1234/"
        closed = False
        def get_current_url(self):
            return self.url
        def destroy(self):
            self.closed = True
    window = Window()
    bridge._bind(window, window.url)
    return bridge, window, archive, checksum


def test_refuses_foreign_origin_changed_archive_and_cancel(prepared, monkeypatch):
    bridge, window, archive, checksum = prepared
    monkeypatch.setattr(bridge_module, "_confirm", lambda *_: False)
    monkeypatch.setattr(bridge_module.subprocess, "Popen", lambda *a, **k: pytest.fail("Запуск запрещён"))
    window.url = "https://example.invalid/"
    assert not bridge.install_prepared_update()["ok"]
    window.url = "http://127.0.0.1:1234/"
    assert not bridge.install_prepared_update()["ok"]
    archive.write_bytes(b"changed")
    monkeypatch.setattr(bridge_module, "_confirm", lambda *_: pytest.fail("Пакет уже изменён"))
    assert not bridge.install_prepared_update()["ok"]


def test_confirmed_install_schedules_once_without_shell(prepared, monkeypatch):
    bridge, window, archive, checksum = prepared
    calls = []
    monkeypatch.setattr(bridge_module, "_confirm", lambda version, sha: version == "3.0.1" and sha == checksum)
    monkeypatch.setenv("SystemRoot", str(archive.parent))
    monkeypatch.setattr(bridge_module.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(bridge_module.subprocess, "Popen", lambda args, **kwargs: calls.append((args, kwargs)))
    class Timer:
        def __init__(self, delay, callback):
            self.callback = callback
        def start(self):
            self.callback()
    monkeypatch.setattr(bridge_module.threading, "Timer", Timer)
    assert bridge.install_prepared_update()["ok"]
    assert window.closed
    assert not bridge.install_prepared_update()["ok"]
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert str(archive) in args and checksum in args and "-IncludePlayerokSdk" in args
    assert "shell" not in kwargs
    assert not any(key.upper() == "PSMODULEPATH" for key in kwargs["env"])
    assert (archive.parent / "installation.log").exists()


@pytest.mark.skipif(os.name != "nt", reason="Установщик Windows")
def test_helper_checks_path_and_hash_before_calling_installer(tmp_path):
    root = tmp_path / "project"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    repository = Path(__file__).resolve().parents[1]
    shutil.copy2(repository / "scripts/install_staged_windows_update.ps1", scripts)
    marker = root / "called.txt"
    (scripts / "install_windows_app.ps1").write_text(
        "param([string]$UpdateArchive, [string]$ExpectedSha256, [switch]$IncludePlayerokSdk, [switch]$PreserveBackups)\n"
        "[IO.File]::WriteAllText((Join-Path (Split-Path -Parent $PSScriptRoot) 'called.txt'), 'ok')\n",
        encoding="utf-8-sig",
    )
    directory = root / "var/update-staging" / ("b" * 32)
    directory.mkdir(parents=True)
    archive = directory / "SteamCartManager-3.0.1-playerok.zip"
    archive.write_bytes(b"test")
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    def run(path, sha):
        environment = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
        shell = shutil.which("pwsh") or shutil.which("powershell")
        assert shell, "PowerShell недоступен"
        return subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-File", str(scripts / "install_staged_windows_update.ps1"),
             "-ArchivePath", str(path), "-ExpectedSha256", sha, "-ParentProcessId", "2147483647", "-IncludePlayerokSdk"],
            capture_output=True, timeout=30, env=environment,
        )
    assert run(archive, "0" * 64).returncode != 0
    assert run(root / archive.name, checksum).returncode != 0
    assert not marker.exists()
    result = run(archive, checksum)
    assert result.returncode == 0, (result.stdout, result.stderr.decode("cp866", errors="replace"))
    assert marker.read_text() == "ok"
