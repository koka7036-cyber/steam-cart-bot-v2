"""Локальные наблюдения привязанных лотов с отдельным временем для каждого ID."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
import stat

from listing_snapshots import ListingSnapshot

_LIMIT = 10_000
_PLATFORMS = {"FunPay", "Playerok"}


def _plain(path: Path, directory: bool = False) -> None:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise ValueError("Недопустимый путь наблюдений")


def _database(project: Path, *, create: bool) -> Path:
    root = project.resolve(strict=True)
    if not (root / "listing_snapshots.py").is_file():
        raise ValueError("Каталог проекта не подтверждён")
    folder = root / "var"
    if create:
        folder.mkdir(exist_ok=True)
    _plain(folder, directory=True)
    path = folder / "listing-observations.sqlite3"
    if path.exists() or path.is_symlink():
        _plain(path)
    return path


def _text(value, limit, *, nullable=False, empty=False):
    if value is None and nullable:
        return None
    if (not isinstance(value, str) or len(value) > limit or (not empty and not value.strip())
            or any(ord(c) < 32 and c not in "\r\n\t" for c in value) or "\x7f" in value):
        raise ValueError("Некорректное поле наблюдения")
    return value


def _row(platform: str, value: object) -> dict:
    if platform not in _PLATFORMS or not isinstance(value, dict):
        raise ValueError("Некорректное наблюдение")
    required = {"id", "title", "category", "description", "price", "currency", "quantity"}
    if set(value) not in (required, required | {"localized"}):
        raise ValueError("Неизвестные поля наблюдения")
    identity = _text(value["id"], 128)
    pattern = r"[1-9][0-9]{0,14}" if platform == "FunPay" else r"[A-Za-z0-9_-]{1,128}"
    if not re.fullmatch(pattern, identity) or any(value[k] is not None for k in ("price", "currency", "quantity")):
        raise ValueError("ID или непроверенные поля наблюдения некорректны")
    result = {"id": identity, "title": _text(value["title"], 256),
              "category": _text(value["category"], 256),
              "description": _text(value["description"], 2000, nullable=True, empty=True),
              "price": None, "currency": None, "quantity": None}
    if "localized" in value:
        localized = value["localized"]
        if not isinstance(localized, dict) or set(localized) != {"ru", "en"}:
            raise ValueError("Некорректные языковые поля")
        result["localized"] = {}
        for language, fields in localized.items():
            if not isinstance(fields, dict) or set(fields) != {"title", "description"}:
                raise ValueError("Некорректные языковые поля")
            result["localized"][language] = {
                "title": _text(fields["title"], 256, nullable=True, empty=True),
                "description": _text(fields["description"], 2000, nullable=True, empty=True),
            }
    return result


def _timestamp(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Время наблюдения должно содержать часовой пояс")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def save_listing_observations(project: Path, snapshot: ListingSnapshot, allowed_ids: tuple[str, ...]) -> int:
    if (not isinstance(snapshot, ListingSnapshot) or snapshot.platform not in _PLATFORMS or snapshot.complete
            or not isinstance(allowed_ids, tuple) or not 1 <= len(allowed_ids) <= 12
            or len(set(allowed_ids)) != len(allowed_ids) or len(snapshot.listings) > len(allowed_ids)):
        raise ValueError("Некорректный снимок привязок")
    pattern = r"[1-9][0-9]{0,14}" if snapshot.platform == "FunPay" else r"[A-Za-z0-9_-]{1,128}"
    if any(not isinstance(identity, str) or not re.fullmatch(pattern, identity) for identity in allowed_ids):
        raise ValueError("Некорректный ID привязки")
    captured = _timestamp(snapshot.captured_at)
    if snapshot.captured_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("Время наблюдения находится в будущем")
    rows = [_row(snapshot.platform, row) for row in snapshot.listings]
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids) or set(ids) - set(allowed_ids):
        raise ValueError("Снимок содержит неподтверждённые ID")
    path = _database(project, create=True)
    updated = 0
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if version == 0 and not tables:
            db.execute("CREATE TABLE observations (platform TEXT NOT NULL, id TEXT NOT NULL, "
                       "captured_at TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(platform,id))")
            db.execute("PRAGMA user_version=1")
        elif version != 1 or tables != [("observations",)]:
            raise ValueError("Версия хранилища наблюдений не поддерживается")
        # Отсутствие ответа по запрошенному ID отменяет прежнее подтверждение.
        by_id = {row["id"]: row for row in rows}
        for identity in allowed_ids:
            row = by_id.get(identity)
            cursor = db.execute("INSERT INTO observations VALUES (?,?,?,?) ON CONFLICT(platform,id) DO UPDATE SET "
                                "captured_at=excluded.captured_at,payload=excluded.payload "
                                "WHERE excluded.captured_at > observations.captured_at",
                                (snapshot.platform, identity, captured, json.dumps(row, ensure_ascii=False)))
            updated += cursor.rowcount
        if db.execute("SELECT count(*) FROM observations WHERE platform=?", (snapshot.platform,)).fetchone()[0] > _LIMIT:
            raise ValueError("Хранилище наблюдений заполнено")
    return updated


def load_listing_observations(project: Path, keys: tuple[tuple[str, str], ...]) -> dict:
    if len(keys) > 100 or any(platform not in _PLATFORMS or not isinstance(identity, str)
                              for platform, identity in keys):
        raise ValueError("Некорректные ключи наблюдений")
    try:
        path = _database(project, create=False)
    except FileNotFoundError:
        return {}
    if not path.exists():
        return {}
    result = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Версия хранилища наблюдений не поддерживается")
        for platform, identity in set(keys):
            entry = db.execute("SELECT captured_at,payload FROM observations WHERE platform=? AND id=?",
                               (platform, identity)).fetchone()
            if entry is None:
                continue
            captured = datetime.fromisoformat(entry[0])
            if captured.tzinfo is None or len(entry[1]) > 16000:
                raise ValueError("Некорректная запись наблюдения")
            payload = json.loads(entry[1])
            if payload is None:
                result[(platform, identity)] = ListingSnapshot(platform, captured, False, ())
                continue
            row = _row(platform, payload)
            if row["id"] != identity:
                raise ValueError("ID наблюдения не совпадает")
            result[(platform, identity)] = ListingSnapshot(platform, captured, False, (row,))
    return result
