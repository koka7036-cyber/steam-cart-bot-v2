"""Локальная отметка последней попытки автоматического копирования."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
import time

_NAME = ".steam-cart-live-backup-status.json"


def read_backup_run_status(directory: Path) -> dict | None:
    path = Path(directory) / _NAME
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 or info.st_size > 512:
        raise ValueError("Отметка копирования недоступна.")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("Отметка копирования изменилась.")
        raw = stream.read(513)
    if len(raw) > 512:
        raise ValueError("Отметка копирования слишком велика.")
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {"version", "state", "timestamp"}
            or type(data["version"]) is not int or data["version"] != 1
            or data["state"] not in ("verified", "failed")
            or type(data["timestamp"]) is not int or not 0 < data["timestamp"] <= time.time()):
        raise ValueError("Отметка копирования некорректна.")
    return data


def write_backup_run_status(directory: Path, *, verified: bool) -> None:
    directory = Path(directory)
    read_backup_run_status(directory)  # Не заменяем неизвестный или повреждённый файл.
    fd, temporary = tempfile.mkstemp(prefix=".steam-cart-backup-status-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"version": 1, "state": "verified" if verified else "failed",
                       "timestamp": int(time.time())}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, directory / _NAME)
    finally:
        Path(temporary).unlink(missing_ok=True)
