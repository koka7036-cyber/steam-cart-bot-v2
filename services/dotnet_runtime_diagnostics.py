"""Read-only inspection of shared .NET and ASP.NET Core runtimes."""
from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path


_ВЕРСИЯ = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\Z")


def _стандартные_корни() -> tuple[Path, ...]:
    roots: list[Path] = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(variable, "").strip()
        if value:
            roots.append(Path(value) / "dotnet")
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        roots.append(Path(local_app_data) / "Microsoft" / "dotnet")

    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        normalized = os.path.normcase(os.path.abspath(root))
        if normalized not in seen:
            unique.append(root)
            seen.add(normalized)
    return tuple(unique)


def _версии_среды(root: Path, framework: str) -> set[str]:
    try:
        return {
            entry.name for entry in (root / "shared" / framework).iterdir()
            if _ВЕРСИЯ.fullmatch(entry.name) and entry.is_dir()
        }
    except OSError:
        return set()


def прочитать_состояние_dotnet(
    корни: Iterable[str | os.PathLike[str]] | None = None,
) -> dict[str, object]:
    """Return installed shared runtime versions without launching a process.

    When *корни* is omitted, only standard Windows dotnet installation roots
    are inspected. Absolute paths are deliberately excluded from the result.
    """
    if корни is None:
        if os.name != "nt":
            return {
                "проверено": False,
                "версии": [],
                "net_11_установлен": False,
                "версии_aspnet": [],
                "пара_11_найдена": False,
            }
        roots = _стандартные_корни()
    else:
        roots = tuple(Path(root) for root in корни)

    versions: set[str] = set()
    aspnet_versions: set[str] = set()
    paired = False
    for root in roots:
        runtime = _версии_среды(root, "Microsoft.NETCore.App")
        aspnet = _версии_среды(root, "Microsoft.AspNetCore.App")
        versions.update(runtime)
        aspnet_versions.update(aspnet)
        paired |= (
            any(version.startswith("11.0.") for version in runtime)
            and any(version.startswith("11.0.") for version in aspnet)
        )

    return {
        "проверено": True,
        "версии": sorted(versions, key=lambda version: tuple(map(int, version.split(".")))),
        "net_11_установлен": any(version.startswith("11.0.") for version in versions),
        "версии_aspnet": sorted(aspnet_versions, key=lambda version: tuple(map(int, version.split(".")))),
        "пара_11_найдена": paired,
    }
