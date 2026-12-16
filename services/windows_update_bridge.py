"""Подтверждённая установка подготовленного пакета из Windows-окна."""
from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import threading


def installed_panel() -> bool:
    if os.name != "nt" or not getattr(sys, "frozen", False) or not os.environ.get("LOCALAPPDATA"):
        return False
    expected = Path(os.environ["LOCALAPPDATA"]) / "Programs/SteamCartManager/SteamCartManager.exe"
    return Path(sys.executable).resolve() == expected.resolve()


def _plain(path: Path) -> bool:
    info = path.lstat()
    return not path.is_symlink() and not (getattr(info, "st_file_attributes", 0) & 0x400)


def _confirm(version: str, checksum: str) -> bool:
    # По умолчанию выбран отказ. Подтверждение показывает Windows.
    flags = 0x00000004 | 0x00000020 | 0x00000100 | 0x00040000
    return ctypes.windll.user32.MessageBoxW(
        None, f"Установить версию {version} и закрыть панель?\nSHA-256: {checksum}\nБот и ASF не будут запущены.",
        "Обновление Steam Cart Manager", flags,
    ) == 6


class DesktopUpdateBridge:
    def __init__(self, project: Path, edition: str):
        self._project = project.resolve(strict=True)
        self._edition = edition
        self._window = None
        self._address = None
        self._prepared = None
        self._lock = threading.Lock()
        self._scheduled = False

    def _bind(self, window, address: str):
        self._window, self._address = window, address

    def _register(self, result: dict[str, str]):
        with self._lock:
            if not self._scheduled:
                self._prepared = dict(result)

    def _archive(self) -> tuple[Path, str, str]:
        data = self._prepared
        if not data or self._edition not in {"standard", "playerok"}:
            raise ValueError("Нет подготовленного пакета")
        folder, version, checksum = data.get("каталог"), data.get("версия"), data.get("sha256")
        if (not isinstance(folder, str) or not re.fullmatch(r"var/update-staging/[0-9a-f]{32}", folder)
                or not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version)
                or not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
            raise ValueError("Некорректная запись пакета")
        directory = self._project / folder
        archive = directory / f"SteamCartManager-{version}-{self._edition}.zip"
        for path in (self._project / "var", self._project / "var/update-staging", directory, archive):
            if not _plain(path):
                raise ValueError("Ссылки в пути пакета запрещены")
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                raise ValueError("Контрольная сумма пакета изменилась")
        return archive, version, checksum

    def _local_page(self) -> bool:
        url = self._window.get_current_url() if self._window else None
        return bool(url and url.partition("#")[0] == self._address)

    def install_prepared_update(self):
        """Вызывается только после подготовки пакета в этом окне."""
        with self._lock:
            if self._scheduled or not self._local_page():
                return {"ok": False}
            try:
                archive, version, checksum = self._archive()
                helper = self._project / "scripts/install_staged_windows_update.ps1"
                if not helper.is_file() or not _plain(helper.parent) or not _plain(helper) or not _confirm(version, checksum):
                    return {"ok": False}
                if not self._local_page():
                    return {"ok": False}
                powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
                args = [str(powershell), "-NoProfile", "-NonInteractive", "-File", str(helper),
                        "-ArchivePath", str(archive), "-ExpectedSha256", checksum,
                        "-ParentProcessId", str(os.getpid())]
                if self._edition == "playerok":
                    args.append("-IncludePlayerokSdk")
                environment = os.environ.copy()
                # Windows PowerShell должен выбрать собственные системные модули.
                environment.pop("PSModulePath", None)
                environment.pop("PSMODULEPATH", None)
                with (archive.parent / "installation.log").open("ab") as log:
                    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=subprocess.CREATE_NO_WINDOW, env=environment)
                self._scheduled = True
                self._prepared = None
                timer = threading.Timer(0.5, self._window.destroy)
                timer.daemon = True
                timer.start()
                return {"ok": True}
            except (OSError, ValueError, KeyError):
                return {"ok": False}
