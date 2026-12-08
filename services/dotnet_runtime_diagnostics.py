"""Read-only inspection of shared Microsoft.NETCore.App runtimes."""
from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path


_ВЕРСИЯ = re.compile(r"(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)\Z")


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
            }
        roots = _стандартные_корни()
    else:
        roots = tuple(Path(root) for root in корни)

    versions: dict[tuple[int, int, int], str] = {}
    for root in roots:
        runtime_root = root / "shared" / "Microsoft.NETCore.App"
        try:
            entries = tuple(runtime_root.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            continue
        for entry in entries:
            match = _ВЕРСИЯ.fullmatch(entry.name)
            if match is None:
                continue
            try:
                if not entry.is_dir():
                    continue
            except OSError:
                continue
            version = tuple(int(match.group(part)) for part in ("major", "minor", "patch"))
            versions[version] = entry.name

    ordered = [versions[key] for key in sorted(versions)]
    return {
        "проверено": True,
        "версии": ordered,
        "net_11_установлен": any(version[:2] == (11, 0) for version in versions),
    }
