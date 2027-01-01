"""Локальные наблюдения привязанных лотов с отдельным временем для каждого ID."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
from services.listing_storage import listing_storage_path

from listing_snapshots import ListingSnapshot
from playerok_listing_status import STATUS_LABELS

_LIMIT = 10_000
_PLATFORMS = {"FunPay", "Playerok"}


def _database(project: Path, *, create: bool) -> Path:
    return listing_storage_path(project, "listing-observations.sqlite3", create=create)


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
    optional = {"localized"} | ({"playerok_status"} if platform == "Playerok" else set())
    if not required <= set(value) or set(value) - required - optional:
        raise ValueError("Неизвестные поля наблюдения")
    identity = _text(value["id"], 128)
    pattern = r"[1-9][0-9]{0,14}" if platform == "FunPay" else r"[A-Za-z0-9_-]{1,128}"
    if not re.fullmatch(pattern, identity):
        raise ValueError("ID или непроверенные поля наблюдения некорректны")
    price, currency, quantity = (value[k] for k in ("price", "currency", "quantity"))
    if platform != "FunPay" and any(v is not None for v in (price, currency, quantity)):
        raise ValueError("Поля наблюдения площадки не подтверждены")
    if price is not None or currency is not None:
        if (not isinstance(price, (str, Decimal))
                or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,4})?", str(price))
                or Decimal(price) <= 0 or not isinstance(currency, str) or currency not in {"RUB", "USD", "EUR"}):
            raise ValueError("Некорректная цена или валюта наблюдения")
        price = Decimal(price)
    if quantity is not None and (type(quantity) is not int or not 0 <= quantity <= 999999999):
        raise ValueError("Некорректное количество наблюдения")
    result = {"id": identity, "title": _text(value["title"], 256),
              "category": _text(value["category"], 256),
              "description": _text(value["description"], 2000, nullable=True, empty=True),
              "price": price, "currency": currency, "quantity": quantity}
    if "playerok_status" in value:
        status = value["playerok_status"]
        if not isinstance(status, str) or status not in STATUS_LABELS:
            raise ValueError("Неизвестный статус лота Playerok")
        result["playerok_status"] = status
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
            payload = {**row, "price": str(row["price"]) if row["price"] is not None else None} if row is not None else None
            previous = db.execute("SELECT captured_at,payload FROM observations WHERE platform=? AND id=?",
                                  (snapshot.platform, identity)).fetchone()
            if previous is not None and previous[0] == captured:
                # Часы Windows могут вернуть одинаковое время для разных ответов.
                # При конфликте ни один из ответов нельзя считать более свежим.
                if len(previous[1]) > 16000:
                    raise ValueError("Некорректная запись наблюдения")
                stored = json.loads(previous[1])
                if stored is not None and _row(snapshot.platform, stored) != row:
                    db.execute("UPDATE observations SET payload='null' WHERE platform=? AND id=?",
                               (snapshot.platform, identity))
                    updated += 1
                continue
            cursor = db.execute("INSERT INTO observations VALUES (?,?,?,?) ON CONFLICT(platform,id) DO UPDATE SET "
                                "captured_at=excluded.captured_at,payload=excluded.payload "
                                "WHERE excluded.captured_at > observations.captured_at",
                                (snapshot.platform, identity, captured, json.dumps(payload, ensure_ascii=False)))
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
