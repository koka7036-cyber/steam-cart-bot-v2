"""Проверка черновиков по локально предоставленным снимкам объявлений."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from decimal_limits import is_within_monetary_range
from listing_preview import _normalized, _text
from playerok_listing_status import STATUS_GUIDANCE, STATUS_LABELS

_PLATFORMS = {"FunPay", "Playerok"}
_MAX_AGE = timedelta(hours=24)


@dataclass(frozen=True)
class ListingSnapshot:
    platform: str
    captured_at: datetime
    complete: bool
    listings: tuple[dict, ...]


def parse_listing_snapshots(document: object) -> tuple[ListingSnapshot, ...]:
    if not isinstance(document, dict) or set(document) != {"version", "platforms"} or type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("Формат снимков объявлений не поддерживается")
    platforms = document["platforms"]
    if not isinstance(platforms, list) or len(platforms) > 2:
        raise ValueError("Некорректный список площадок")
    result, seen = [], set()
    for entry in platforms:
        if not isinstance(entry, dict) or set(entry) != {"platform", "captured_at", "complete", "listings"}:
            raise ValueError("Некорректный снимок площадки")
        platform = entry["platform"]
        if not isinstance(platform, str) or platform not in _PLATFORMS or platform in seen or type(entry["complete"]) is not bool:
            raise ValueError("Некорректная площадка или полнота снимка")
        try:
            captured = datetime.fromisoformat(_text(entry["captured_at"], 64).replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("Некорректное время снимка") from None
        if captured.tzinfo is None or captured.utcoffset() is None:
            raise ValueError("Время снимка должно содержать часовой пояс")
        rows = entry["listings"]
        if not isinstance(rows, list) or len(rows) > 10000:
            raise ValueError("Некорректный список объявлений")
        ids, normalized = set(), []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"id", "title", "category", "description", "price", "currency", "quantity"}:
                raise ValueError("Некорректное объявление")
            item = {key: _text(row[key], limit) for key, limit in (
                ("id", 256), ("title", 256), ("category", 256), ("currency", 3))}
            item["description"] = "" if row["description"] == "" else _text(row["description"], 2000)
            if item["id"] != row["id"] or any(ord(c) < 32 or ord(c) == 127 for c in item["id"]):
                raise ValueError("Некорректный ID объявления")
            try:
                price = Decimal(_text(row["price"], 80))
            except (InvalidOperation, ValueError):
                raise ValueError("Некорректная цена снимка") from None
            if (not is_within_monetary_range(price) or price < 0 or not re.fullmatch(r"[A-Z]{3}", item["currency"])
                    or type(row["quantity"]) is not int or row["quantity"] < 0 or item["id"] in ids):
                raise ValueError("Некорректная цена, количество или повторный ID")
            ids.add(item["id"])
            normalized.append({**item, "price": price, "quantity": row["quantity"]})
        result.append(ListingSnapshot(platform, captured.astimezone(timezone.utc), entry["complete"], tuple(normalized)))
        seen.add(platform)
    return tuple(result)


def load_listing_snapshots(path: str | Path) -> tuple[ListingSnapshot, ...] | None:
    path = Path(path)
    if not path.exists():
        return None
    expected = path.lstat()
    if not stat.S_ISREG(expected.st_mode) or stat.S_ISLNK(expected.st_mode) or getattr(expected, "st_file_attributes", 0) & 0x400:
        raise ValueError("Недопустимый путь снимков")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Повторный ключ снимка")
            result[key] = value
        return result
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (expected.st_dev, expected.st_ino):
            raise ValueError("Файл снимков изменился во время открытия")
        raw = stream.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Снимки превышают допустимый размер")
    return parse_listing_snapshots(json.loads(raw.decode("utf-8"), object_pairs_hook=unique))


def reconcile_listing_preview(preview: dict, snapshots: tuple[ListingSnapshot, ...] | None, *, now=None, observations=None) -> dict:
    """Сопоставить только точный ID. Совпадение названия обозначает возможный дубль."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or (snapshots is not None and any(not isinstance(s, ListingSnapshot) for s in snapshots)):
        raise ValueError("Некорректный источник снимков")
    by_platform = {s.platform: s for s in snapshots or ()}
    if len(by_platform) != len(snapshots or ()):
        raise ValueError("Повторная площадка в снимках")
    rows = []
    for source in preview["rows"]:
        row = dict(source)
        snapshot = by_platform.get(row["platform"])
        unconfirmed = False
        observed = (observations or {}).get((row["platform"], row.get("binding")))
        if observed is not None:
            if (not isinstance(observed, ListingSnapshot) or observed.platform != row["platform"]
                    or observed.complete or len(observed.listings) > 1
                    or (observed.listings and observed.listings[0]["id"] != row.get("binding"))):
                raise ValueError("Некорректное наблюдение привязки")
            if snapshot is None or observed.captured_at >= snapshot.captured_at:
                snapshot = observed
                unconfirmed = not observed.listings
        check = {"state": "нет снимка", "captured_at": None, "differences": [], "candidates": [], "unverified": []}
        row["snapshot_check"] = check
        if snapshot:
            check["captured_at"] = snapshot.captured_at.isoformat()
            age = now - snapshot.captured_at
            if age < timedelta(0) or age > _MAX_AGE:
                check["state"] = "снимок устарел или время не подтверждено"
            elif not row["title"]:
                check["state"] = "нет локального товара"
            elif unconfirmed:
                check["state"] = "лот не подтверждён при последней сверке"
            elif row["binding"]:
                found = next((item for item in snapshot.listings if item["id"] == row["binding"]), None)
                if found is None:
                    check["state"] = "лот отсутствует в полном снимке" if snapshot.complete else "снимок неполный"
                else:
                    status = found.get("playerok_status")
                    if row["platform"] == "Playerok" and isinstance(status, str) and status in STATUS_LABELS:
                        check["playerok_status"] = STATUS_LABELS[status]
                        if status in STATUS_GUIDANCE:
                            check["playerok_attention"] = STATUS_GUIDANCE[status]
                    localized = found.get("localized")
                    comparison = found
                    if isinstance(localized, dict):
                        comparison = {**found, **localized.get(row.get("language", "ru"), {})}
                    fields = {"title": row["title"], "category": row["category"], "description": row["description"],
                              "price": Decimal(row["price"]), "currency": row["currency"], "quantity": row["lots"]}
                    check["unverified"] = [key for key in fields if comparison.get(key) is None]
                    check["differences"] = [key for key, value in fields.items()
                                            if comparison.get(key) is not None and comparison[key] != value]
                    check["state"] = ("есть отличия" if check["differences"] else
                                      "частичное совпадение" if check["unverified"] else "совпадает со снимком")
                    if check.get("playerok_attention"):
                        check["state"] += " · статус требует внимания"
                    if not snapshot.complete:
                        check["state"] += " · снимок неполный"
            else:
                matches = [item["id"] for item in snapshot.listings if _normalized(item["title"]) == _normalized(row["title"])]
                check["candidates"] = matches[:10]
                check["state"] = ("возможный дубликат" if matches else
                                  "снимок неполный" if not snapshot.complete else "совпадений в снимке нет")
        rows.append(row)
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {**preview, "rows": rows, "revision": sha256(encoded).hexdigest(),
            "notice": "Сверка использует предоставленные локальные снимки. Их происхождение и актуальность требуют проверки."}
