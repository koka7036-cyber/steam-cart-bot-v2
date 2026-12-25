"""Локальная диагностика файлов и процессов ASF без запуска программы."""

import json
import ntpath
import os
import re
import stat
import subprocess
from pathlib import Path

from services.asf_log_diagnostics import _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления
from services.asf_windows_host import _environment_for_asf
from services.asf_read_only_client import valid_asf_instance_version


_EXE = "ArchiSteamFarm.exe"
_PACKAGE = re.compile(r"ASF-win-(?:x64|x86|arm64)(?: \([1-9][0-9]{0,2}\))?", re.IGNORECASE)
_QUERY = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$files = ConvertFrom-Json -InputObject $env:STEAM_CART_ASF_FILES
$complete = $true
$rows = @(foreach ($file in $files) {
    try { $version = (Get-Item -LiteralPath $file).VersionInfo.FileVersion }
    catch { $version = $null; $complete = $false }
    @{file = $file; version = $version}
})
try {
    $paths = @(Get-CimInstance Win32_Process -Filter "Name='ArchiSteamFarm.exe'" |
        ForEach-Object { $_.ExecutablePath })
} catch {
    $paths = @()
    $complete = $false
}
@{files = $rows; processes = $paths; complete = $complete} | ConvertTo-Json -Compress -Depth 4
"""


def summarize_installations(files, processes, *, complete: bool) -> dict:
    running = {ntpath.normcase(path) for path in processes if path}
    complete = complete and all(processes)
    seen = set()
    installations = []
    for row in files:
        filename = row["файл"]
        key = ntpath.normcase(filename)
        if key in seen:
            continue
        seen.add(key)
        version = row["версия"]
        state = "запущен" if key in running else ("остановлен" if complete else "не определено")
        installations.append({
            "каталог": ntpath.dirname(filename),
            "версия": version if valid_asf_instance_version(version) else None,
            "состояние": state,
        })
    return {"проверено": complete, "установки": installations}


def _read_asf_installations(selected: str = "") -> dict:
    if os.name != "nt":
        return summarize_installations([], [], complete=False)
    complete = True
    dirs = []
    if selected:
        dirs.append(Path(selected))
    else:
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Programs" / "appwin" / "resources" / "asf")
        desktops = {Path.home() / "Desktop"}
        onedrive = os.environ.get("OneDrive")
        if onedrive:
            desktops.add(Path(onedrive) / "Desktop")
        for desktop in sorted(desktops):
            if _сетевой_путь(desktop) or _каталог_и_родители_обычные(desktop) is not True:
                continue
            try:
                dirs.extend(sorted(path for path in desktop.iterdir() if _PACKAGE.fullmatch(path.name))[:32])
            except OSError:
                complete = False

    files = []
    for directory in dirs:
        if (
            not directory.is_absolute()
            or any(part == ".." or re.search(r'[<>:"|?*]', part) for part in directory.parts[1:])
            or _сетевой_путь(directory)
        ):
            complete = False
            continue
        ordinary = _каталог_и_родители_обычные(directory)
        if ordinary is not True:
            complete = complete and ordinary is None
            continue
        target = directory / _EXE
        try:
            info = target.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            complete = False
            continue
        if _точка_перенаправления(info) or not stat.S_ISREG(info.st_mode):
            complete = False
            continue
        files.append(str(target))

    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        response = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _QUERY],
            env={**_environment_for_asf(), "STEAM_CART_ASF_FILES": json.dumps(files)},
            capture_output=True, encoding="utf-8", timeout=10, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        snapshot = json.loads(response.stdout)
        return summarize_installations(
            [{"файл": row["file"], "версия": row["version"]} for row in snapshot["files"]],
            snapshot["processes"],
            complete=complete and snapshot["complete"],
        )
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, TypeError):
        return summarize_installations(
            [{"файл": path, "версия": None} for path in files], [], complete=False,
        )

def read_asf_installations(selected: str = "") -> dict:
    """Сводка установок с требованиями .NET выбранных сборок без запуска ASF."""
    from services.asf_runtime_requirements import прочитать_требования_dotnet
    from services.dotnet_runtime_diagnostics import прочитать_состояние_dotnet

    result = _read_asf_installations(selected)
    if not result["установки"]:
        return result
    runtimes = прочитать_состояние_dotnet()
    for installation in result["установки"]:
        installation["требования_dotnet"] = прочитать_требования_dotnet(
            installation["каталог"], runtimes
        )
    return result