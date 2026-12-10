"""Локальный ASF в отдельной консоли Windows с контролем принадлежащего панели процесса."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import time
from pathlib import Path

from services.asf_installations import read_asf_installations
from services.asf_lifecycle import AsfSnapshot, ProcessIdentity
from services.asf_log_diagnostics import _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления


_SIGNAL = r"""
$ErrorActionPreference = 'Stop'
Add-Type @'
using System.Runtime.InteropServices;
public static class AsfPrivateConsole {
    [DllImport("kernel32.dll")] public static extern bool AttachConsole(uint pid);
    [DllImport("kernel32.dll")] public static extern bool FreeConsole();
    [DllImport("kernel32.dll")] public static extern uint GetConsoleProcessList(uint[] ids, uint count);
    [DllImport("kernel32.dll")] public static extern bool SetConsoleCtrlHandler(System.IntPtr handler, bool add);
    [DllImport("kernel32.dll")] public static extern bool GenerateConsoleCtrlEvent(uint signal, uint group);
}
'@
$target = [uint32]$env:STEAM_CART_ASF_OWNED_PID
[void][AsfPrivateConsole]::FreeConsole()
if (-not [AsfPrivateConsole]::AttachConsole($target)) { exit 1 }
try {
    $members = [uint32[]]::new(3)
    if ([AsfPrivateConsole]::GetConsoleProcessList($members, 3) -ne 2 -or
        $members -notcontains $target -or $members -notcontains $PID) { exit 2 }
    if (-not [AsfPrivateConsole]::SetConsoleCtrlHandler([IntPtr]::Zero, $true)) { exit 3 }
    if (-not [AsfPrivateConsole]::GenerateConsoleCtrlEvent(0, 0)) { exit 4 }
} finally {
    [void][AsfPrivateConsole]::FreeConsole()
}
"""


def request_console_shutdown(child: subprocess.Popen, *, timeout: float = 15) -> None:
    """Послать Ctrl+C только в консоль, где находится этот дочерний процесс."""
    if child.poll() is not None:
        raise RuntimeError("Выбранный процесс ASF завершился до остановки.")
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _SIGNAL],
            env={**os.environ, "STEAM_CART_ASF_OWNED_PID": str(child.pid)},
            capture_output=True, timeout=timeout, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        child.wait(timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Штатная остановка процесса ASF не подтверждена.") from None


def _validate_directory(path: Path) -> None:
    if (
        not path.is_absolute()
        or ".." in path.parts
        or _сетевой_путь(path)
        or _каталог_и_родители_обычные(path) is not True
    ):
        raise ValueError("Нужен существующий локальный каталог ASF.")


class WindowsAsfProcessHost:
    def __init__(self, executable: Path, work_dir: Path, sha256: str) -> None:
        if os.name != "nt":
            raise ValueError("Управление локальным ASF доступно в Windows.")
        if executable.name.casefold() != "archisteamfarm.exe" or not re.fullmatch(r"[a-fA-F0-9]{64}", sha256):
            raise ValueError("Укажите ArchiSteamFarm.exe и SHA-256 доверенной сборки.")
        self._executable = executable
        self._work_dir = work_dir
        self._sha256 = sha256.lower()
        self._child: subprocess.Popen | None = None
        self._identity: ProcessIdentity | None = None
        self._verify_binary()

    def _verify_binary(self) -> str:
        _validate_directory(self._executable.parent)
        _validate_directory(self._work_dir)
        before = self._executable.lstat()
        if not stat.S_ISREG(before.st_mode) or _точка_перенаправления(before):
            raise ValueError("ASF должен быть обычным локальным файлом.")
        with self._executable.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = self._executable.lstat()
        if (
            not os.path.samestat(before, opened)
            or not os.path.samestat(opened, after)
            or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or digest != self._sha256
        ):
            raise ValueError("Исполняемый файл ASF не совпадает с зарегистрированной сборкой.")
        return digest

    def inspect(self) -> AsfSnapshot:
        fingerprint = self._verify_binary()
        if self._child is not None and self._child.poll() is None:
            return AsfSnapshot(fingerprint, self._identity)
        found = read_asf_installations(str(self._executable.parent))
        if not found["проверено"] or [row["состояние"] for row in found["установки"]] != ["остановлен"]:
            raise RuntimeError("Нельзя подтвердить отсутствие незарегистрированного процесса ASF.")
        return AsfSnapshot(fingerprint, None)

    def start(self, binary_id: str) -> None:
        if self.inspect() != AsfSnapshot(binary_id, None):
            raise RuntimeError("Экземпляр ASF уже запущен или изменился.")
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        child = subprocess.Popen(
            [str(self._executable), "--path", str(self._work_dir)],
            cwd=self._work_dir, creationflags=subprocess.CREATE_NEW_CONSOLE,
            startupinfo=startup,
        )
        self._child = child
        self._identity = ProcessIdentity(child.pid, time.monotonic_ns())

    def stop(self, expected: ProcessIdentity) -> None:
        child = self._child
        if child is None or child.poll() is not None or self._identity != expected:
            raise RuntimeError("Процесс ASF не принадлежит этому сеансу панели.")
        request_console_shutdown(child)
