"""Проверка состава изменений перед передачей результата диспетчера."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat
import subprocess

from dispatcher.dispatcher import _is_protected_path

_MAX_FILES = 20
_MAX_FILE_BYTES = 1_048_576
_MAX_TOTAL_BYTES = 5 * _MAX_FILE_BYTES
_MAX_GIT_OUTPUT = 2 * _MAX_FILE_BYTES


class ChangeValidationError(ValueError):
    pass


def _git(root: Path, *arguments: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", str(root), *arguments],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ChangeValidationError("Не удалось проверить рабочее дерево Git.") from None
    if result.returncode or len(result.stdout) > _MAX_GIT_OUTPUT:
        raise ChangeValidationError("Не удалось проверить рабочее дерево Git.")
    return result.stdout


def _decode_path(raw: bytes) -> str:
    try:
        path = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        raise ChangeValidationError("Некорректное имя файла.") from None
    if _is_protected_path(path) or Path(path).suffix.lower() in {".exe", ".dll", ".bat", ".cmd", ".ps1", ".sh"}:
        raise ChangeValidationError("Защищённый или некорректный путь.")
    return path


def validate_worktree(root: Path, base_sha: str, allowed_paths: tuple[str, ...]) -> tuple[str, ...]:
    """Проверить изменения относительно закреплённого коммита без запуска кода проекта."""
    root = Path(root).absolute()
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ChangeValidationError("Рабочее дерево содержит ссылку или отсутствует.")
    if not isinstance(base_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", base_sha):
        raise ChangeValidationError("Нужен полный SHA базового коммита.")
    if (not isinstance(allowed_paths, (tuple, list)) or not allowed_paths or len(allowed_paths) > _MAX_FILES
            or any(not isinstance(path, str) or _is_protected_path(path) for path in allowed_paths)
            or len(set(allowed_paths)) != len(allowed_paths)):
        raise ChangeValidationError("Некорректный список разрешённых файлов.")
    top = _git(root, "rev-parse", "--show-toplevel").decode("utf-8").strip()
    if Path(top).resolve() != root or _git(root, "rev-parse", "HEAD").decode("ascii").strip() != base_sha:
        raise ChangeValidationError("Рабочее дерево или базовый коммит изменились.")
    index = _git(root, "ls-files", "-v", "-z")
    if any(entry and not entry.startswith(b"H ") for entry in index.split(b"\0")):
        raise ChangeValidationError("Особые флаги индекса Git требуют ручной проверки.")
    raw = _git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--raw", "-z", base_sha, "--")
    parts = raw.split(b"\0")
    if parts[-1] != b"" or len(parts) % 2 != 1:
        raise ChangeValidationError("Некорректный список изменений Git.")
    changed = set()
    for index in range(0, len(parts) - 1, 2):
        fields = parts[index].split()
        if (len(fields) != 5 or fields[0] not in (b":000000", b":100644")
                or fields[1] != b"100644" or fields[4] not in (b"A", b"M")):
            raise ChangeValidationError("Удаления, ссылки и смена типа файла требуют ручной проверки.")
        changed.add(_decode_path(parts[index + 1]))
    # Без exclude-standard Git перечисляет также игнорируемые файлы.
    for entry in _git(root, "ls-files", "--others", "-z").split(b"\0"):
        if entry:
            changed.add(_decode_path(entry))
    if not changed or len(changed) > _MAX_FILES or not changed.issubset(set(allowed_paths)):
        raise ChangeValidationError("Нет изменений или затронуты файлы вне разрешённого списка.")
    total = 0
    for name in sorted(changed):
        path = root / name
        for parent in path.parents:
            if parent == root:
                break
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ChangeValidationError("Ссылка в пути изменения запрещена.")
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ChangeValidationError("Изменённый путь должен быть обычным файлом.")
        if os.name == "posix" and info.st_mode & 0o111:
            raise ChangeValidationError("Исполняемые файлы требуют ручной проверки.")
        total += info.st_size
        if info.st_size > _MAX_FILE_BYTES or total > _MAX_TOTAL_BYTES:
            raise ChangeValidationError("Изменения превышают допустимый размер.")
    return tuple(sorted(changed))
