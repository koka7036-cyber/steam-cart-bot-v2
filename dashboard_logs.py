"""Bounded, read-only access to the dashboard's allowlisted local logs."""
from __future__ import annotations

import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from log_redaction import redact_text

_РАЗРЕШЁННЫЕ_ЖУРНАЛЫ = (
    "bot_errors.log",
    "launcher_start.log",
    "autostart_task.log",
    "update_bot.log",
)
_МАКС_БАЙТОВ_ХВОСТА = 128 * 1024
_МАКС_СТРОК = 200
_МАКС_ДЛИНА_СТРОКИ = 4096
_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
_TRADE_URL = re.compile(
    r"(?i)https?://steamcommunity\.com/tradeoffer/new/\?[^\s\"'<>]+"
)
_AUTH_HEADER = re.compile(r"(?i)\bauthorization\s*[:=]\s*(?:bearer|basic)\s+[^\s,;]+")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b([a-z0-9_-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|"
    r"refresh[_-]?token|cookie|session(?:id)?|steam[_-]?guard|golden[_-]?key))"
    r"(\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_SECRET_QUERY = re.compile(
    r"(?i)([?&](?:token|key|api[_-]?key|password|secret|session(?:id)?|cookie)=)"
    r"[^&\s#]+"
)


def _безопасная_строка(value: str) -> str:
    value = redact_text(value)
    value = _TRADE_URL.sub("[ССЫЛКА STEAM СКРЫТА]", value)
    value = _AUTH_HEADER.sub("Authorization: [СКРЫТО]", value)
    value = _SECRET_ASSIGNMENT.sub(r"\1\2[СКРЫТО]", value)
    value = _SECRET_QUERY.sub(r"\1[СКРЫТО]", value)
    value = _ANSI.sub("", value)
    value = "".join(character for character in value if character in "\t" or ord(character) >= 0x20)
    if len(value) > _МАКС_ДЛИНА_СТРОКИ:
        value = value[: _МАКС_ДЛИНА_СТРОКИ - 1] + "…"
    return value


def _обычный_файл(path: Path, root: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            return None
        if reparse_flag and getattr(info, "st_file_attributes", 0) & reparse_flag:
            return None
        resolved = path.resolve(strict=True)
        if resolved.parent != root:
            return None
        return info
    except (OSError, RuntimeError, ValueError):
        return None


def _прочитать_хвост(path: Path, expected: os.stat_result) -> tuple[list[str], bool, os.stat_result]:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or (
            opened.st_dev != expected.st_dev or opened.st_ino != expected.st_ino
        ):
            raise OSError("Журнал изменился во время чтения")
        start = max(0, opened.st_size - _МАКС_БАЙТОВ_ХВОСТА)
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            stream.seek(start)
            raw = stream.read(_МАКС_БАЙТОВ_ХВОСТА)
        lines = raw.decode("utf-8", errors="replace").splitlines()
        truncated = start > 0 or len(lines) > _МАКС_СТРОК
        if start > 0 and lines:
            lines = lines[1:]
        lines = lines[-_МАКС_СТРОК:]
        return [_безопасная_строка(line) for line in lines], truncated, opened
    finally:
        os.close(descriptor)


def read_local_logs(directory: str | Path) -> dict[str, Any]:
    """Return bounded, redacted tails for known direct-child logs only."""
    root = Path(directory).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Каталог журналов должен быть папкой")

    logs: list[dict[str, Any]] = []
    for name in _РАЗРЕШЁННЫЕ_ЖУРНАЛЫ:
        path = root / name
        info = _обычный_файл(path, root)
        if info is None:
            continue
        try:
            lines, truncated, opened = _прочитать_хвост(path, info)
            changed = datetime.fromtimestamp(opened.st_mtime, timezone.utc).strftime(
                "%Y-%m-%d %H:%M UTC"
            )
            logs.append({"имя": name, "строки": lines, "обрезано": truncated, "изменено": changed})
        except (OSError, OverflowError, ValueError):
            logs.append({"имя": name, "строки": [], "ошибка": "Файл журнала недоступен."})
    return {"журналы": logs}


def synthetic_demo_logs() -> dict[str, Any]:
    """Return clearly synthetic log lines for the isolated demo mode."""
    return {
        "журналы": [
            {
                "имя": "демо.log",
                "строки": [
                    "ДЕМО: панель запущена на локальном компьютере.",
                    "ДЕМО: внешние подключения и торговые операции отключены.",
                ],
                "обрезано": False,
                "синтетические": True,
            }
        ]
    }
