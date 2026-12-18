"""Локальный ASF в отдельной консоли Windows с контролем принадлежащего панели процесса."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import time
from pathlib import Path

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

_PROCESS_QUERY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$rows = @(Get-CimInstance Win32_Process -Filter "Name='ArchiSteamFarm.exe'" |
    ForEach-Object { @{path = $_.ExecutablePath; command = $_.CommandLine} })
ConvertTo-Json -InputObject $rows -Compress -Depth 3
"""

_ASF_PRIVATE_ENVIRONMENT = re.compile(
    r"^(?:TG|TELEGRAM|STEAM|STEAM_CART|CARDBOT|PLAYEROK|SUPPLIER|FUNPAY|ASF_IPC)(?:_|$)|"
    r"(?:TOKEN|PASS(?:WORD|WD)?|SECRET|API.?KEY|PRIVATE.?KEY|SIGNING.?KEY|"
    r"CREDENTIAL|COOKIE|SESSION|BEARER|AUTH)",
    re.IGNORECASE,
)


def _environment_for_asf(source=None) -> dict[str, str]:
    """Keep system/.NET settings but don't copy store credentials into helpers or ASF."""
    environment = os.environ if source is None else source
    return {
        name: value for name, value in environment.items()
        if not _ASF_PRIVATE_ENVIRONMENT.search(name)
    }


def _windows_arguments(command: str) -> list[str]:
    import ctypes
    from ctypes import wintypes

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    shell.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    count = ctypes.c_int()
    arguments = shell.CommandLineToArgvW(command, ctypes.byref(count))
    if not arguments:
        raise ValueError("Не удалось определить аргументы процесса ASF.")
    try:
        return [arguments[index] for index in range(count.value)]
    finally:
        kernel.LocalFree(ctypes.cast(arguments, ctypes.c_void_p))


def _check_other_instances(rows, work_dir: Path, parse_arguments) -> None:
    """Разрешить только однозначно различимые процессы с другим каталогом."""
    if not isinstance(rows, list):
        raise RuntimeError("Не удалось проверить процессы ASF.")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str) or not row["path"]:
            raise RuntimeError("Путь работающего процесса ASF не определён.")
        try:
            process_path = Path(row["path"])
            _validate_directory(process_path.parent)
            info = process_path.lstat()
            if not stat.S_ISREG(info.st_mode) or _точка_перенаправления(info):
                raise OSError("invalid process executable")
        except (OSError, ValueError):
            raise RuntimeError("Путь работающего процесса ASF не подтверждён.") from None
        command = row.get("command")
        if not isinstance(command, str) or not command:
            raise RuntimeError("Аргументы работающего процесса ASF не определены.")
        args = parse_arguments(command)
        if (len(args) != 3 or args[1] != "--path" or not Path(args[2]).is_absolute()
                or ".." in args[2].replace("/", "\\").split("\\")):
            raise RuntimeError("Рабочий каталог процесса ASF не определён однозначно.")
        try:
            _validate_directory(Path(args[2]))
            _validate_directory(Path(args[0]).parent)
            if not os.path.samefile(args[0], process_path):
                raise OSError("different executable")
            same_directory = os.path.samefile(args[2], work_dir)
        except (OSError, ValueError):
            raise RuntimeError("Рабочий каталог процесса ASF не подтверждён.") from None
        if same_directory:
            raise RuntimeError("В этом каталоге уже работает незарегистрированный процесс ASF.")


def _check_running_instances(work_dir: Path) -> None:
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        response = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _PROCESS_QUERY],
            env=_environment_for_asf(),
            capture_output=True, encoding="utf-8", timeout=10, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        rows = json.loads(response.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError("Не удалось проверить процессы ASF.") from None
    _check_other_instances(rows, work_dir, _windows_arguments)


def request_console_shutdown(child: subprocess.Popen, *, timeout: float = 15) -> None:
    """Послать Ctrl+C только в консоль, где находится этот дочерний процесс."""
    if child.poll() is not None:
        raise RuntimeError("Выбранный процесс ASF завершился до остановки.")
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _SIGNAL],
            env={**_environment_for_asf(), "STEAM_CART_ASF_OWNED_PID": str(child.pid)},
            capture_output=True, timeout=timeout, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        try:
            if child.wait(timeout=timeout) == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass
        raise RuntimeError("Штатная остановка процесса ASF не подтверждена.") from None
    try:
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
        _check_running_instances(self._work_dir)
        return AsfSnapshot(fingerprint, None)

    def start(self, binary_id: str) -> None:
        if self.inspect() != AsfSnapshot(binary_id, None):
            raise RuntimeError("Экземпляр ASF уже запущен или изменился.")
        child = subprocess.Popen(
            [str(self._executable), "--path", str(self._work_dir)],
            cwd=self._work_dir, creationflags=subprocess.CREATE_NEW_CONSOLE,
            env=_environment_for_asf(),
        )
        self._child = child
        self._identity = ProcessIdentity(child.pid, time.monotonic_ns())

    def stop(self, expected: ProcessIdentity) -> None:
        child = self._child
        if child is None or child.poll() is not None or self._identity != expected:
            raise RuntimeError("Процесс ASF не принадлежит этому сеансу панели.")
        request_console_shutdown(child)
