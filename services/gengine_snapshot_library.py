"""Локальная библиотека снимков G-Engine без сетевых обращений."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

from services.gengine_catalog_preview import MAX_SNAPSHOT_BYTES

_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}


def validate_snapshot_name(name):
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\.json", name, re.ASCII)
            or name.split(".", 1)[0].upper() in _RESERVED):
        raise ValueError("Некорректное имя снимка")
    return name


def _plain(info, directory=False):
    return (not getattr(info, "st_file_attributes", 0) & 0x400
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)))


class GEngineSnapshotLibrary:
    """Читает только обычные файлы в проектной папке снимков."""

    folder_name = "gengine-snapshots"

    def __init__(self, project):
        self.root = Path(project).resolve(strict=True)

    def _folder(self):
        folder = self.root
        for part in ("var", self.folder_name):
            folder = folder / part
            if not _plain(folder.lstat(), directory=True):
                raise ValueError("Недопустимая папка снимков")
        return folder

    def list(self):
        try:
            folder = self._folder()
        except FileNotFoundError:
            return []
        names = []
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= 1000:
                    raise ValueError("Слишком много файлов в папке снимков")
                try:
                    validate_snapshot_name(entry.name)
                    info = os.lstat(entry.path)
                    if _plain(info) and info.st_nlink == 1 and info.st_size <= MAX_SNAPSHOT_BYTES:
                        names.append(entry.name)
                except (ValueError, FileNotFoundError):
                    continue
        return sorted(names, reverse=True)[:100]

    def read(self, name):
        validate_snapshot_name(name)
        target = None
        with os.scandir(self._folder()) as entries:
            for index, entry in enumerate(entries):
                if index >= 1000:
                    raise ValueError("Слишком много файлов в папке снимков")
                if entry.name == name:
                    target = entry.path
                    break
        if target is None:
            raise ValueError("Снимок не найден")
        before = os.lstat(target)
        if not _plain(before) or before.st_nlink != 1 or before.st_size > MAX_SNAPSHOT_BYTES:
            raise ValueError("Недопустимый файл снимка")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(target, flags)
        with os.fdopen(fd, "rb") as stream:
            after = os.fstat(stream.fileno())
            if not _plain(after) or after.st_nlink != 1 or not os.path.samestat(before, after):
                raise ValueError("Файл снимка изменился")
            raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
        if len(raw) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Снимок превышает допустимый размер")
        return raw.decode("utf-8-sig", errors="strict")


class DemoGEngineSnapshotLibrary:
    """Синтетический снимок, существующий только в памяти демоверсии."""

    def list(self):
        return ["demo.json"]

    def read(self, name):
        if validate_snapshot_name(name) != "demo.json":
            raise ValueError("Снимок не найден")
        return json.dumps({"total": 1, "offset": 0, "limit": 100, "items": [
            {"id": 1, "name": "Пробный ключ", "denominations": [
                {"id": 2, "amount": "10", "unit": "USD", "activation_required": False,
                 "listings": [{"id": 3, "price": "12.5", "stock": 5}]}]}]}, ensure_ascii=False)
