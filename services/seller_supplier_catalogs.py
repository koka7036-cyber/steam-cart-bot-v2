"""Долговечные полные снимки каталогов. Секреты и ответы API не сохраняются."""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sqlite3

from services.seller_workspace import _plain

SOURCES = ("gengine", "littlefox")
CATALOG_TTL_SECONDS = 900
_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)


def _validated(source, data):
    if source not in SOURCES or not isinstance(data, dict):
        raise ValueError("Неизвестный каталог поставщика.")
    if data.get("currency") not in ("RUB", "USD") or not isinstance(data.get("offers"), list):
        raise ValueError("Валюта или каталог не подтверждены.")
    if len(data["offers"]) > 10000 or type(data.get("count")) is not int or data["count"] != len(data["offers"]):
        raise ValueError("Каталог неполный или превышает допустимый размер.")
    offers, seen = [], set()
    for offer in data["offers"]:
        if not isinstance(offer, dict):
            raise ValueError("Некорректное предложение.")
        identity, name, price, stock = (offer.get(k) for k in ("id", "name", "price", "stock"))
        if (not isinstance(identity, str) or not _ID.fullmatch(identity) or identity in seen
                or not isinstance(name, str) or not name.strip() or len(name) > 500
                or any(not c.isprintable() for c in name)):
            raise ValueError("Некорректный или повторный товар.")
        if not isinstance(price, str) or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,8})?", price):
            raise ValueError("Цена предложения не подтверждена.")
        try:
            amount = Decimal(price)
        except InvalidOperation:
            raise ValueError("Цена предложения не подтверждена.") from None
        if not amount.is_finite() or amount <= 0 or amount > 10**9:
            raise ValueError("Цена предложения не подтверждена.")
        unlimited = offer.get("stock_unlimited", False) is True and source == "littlefox"
        if stock is not None and (type(stock) is not int or stock < 0 or stock > 10**9):
            raise ValueError("Остаток предложения не подтверждён.")
        seen.add(identity)
        row = {"id": identity, "name": name, "price": format(amount, "f"), "stock": stock,
               "stock_unlimited": unlimited}
        if source == "gengine":
            activation = offer.get("activation")
            if activation is not None and type(activation) is not bool:
                raise ValueError("Условия активации не подтверждены.")
            row["activation"] = activation
        offers.append(row)
    return {"count": len(offers), "currency": data["currency"], "offers": offers}


class SupplierCatalogStore:
    """Последний успешный снимок остаётся доступен при неудачном обновлении."""
    def __init__(self, root):
        self.path = Path(root) / "var" / "seller-supplier-catalog.sqlite3"

    def _open(self, *, write=False):
        _plain(self.path.parent)
        _plain(self.path)
        if self.path.exists() and self.path.stat().st_nlink != 1:
            raise ValueError("Файл каталога должен быть обычным локальным файлом.")
        if not write:
            return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=5) if self.path.exists() else None
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("CREATE TABLE IF NOT EXISTS catalogs (source TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                   "updated TEXT NOT NULL, verified INTEGER NOT NULL)")
        db.commit()
        return db

    def replace(self, source, data, *, now=None):
        clean = _validated(source, data)
        stamp = now or datetime.now(timezone.utc)
        if stamp.tzinfo is None:
            raise ValueError("Время снимка должно содержать часовой пояс.")
        with closing(self._open(write=True)) as db, db:
            db.execute("INSERT INTO catalogs VALUES(?,?,?,1) ON CONFLICT(source) DO UPDATE SET "
                       "payload=excluded.payload,updated=excluded.updated,verified=1",
                       (source, json.dumps(clean, ensure_ascii=False, separators=(",", ":")), stamp.astimezone(timezone.utc).isoformat()))
        return self.load(source)

    def mark_failed(self, source):
        if source not in SOURCES:
            raise ValueError("Неизвестный каталог поставщика.")
        db = self._open()
        if db is None:
            return
        db.close()
        with closing(self._open(write=True)) as db, db:
            db.execute("UPDATE catalogs SET verified=0 WHERE source=?", (source,))

    def load(self, source):
        if source not in SOURCES:
            raise ValueError("Неизвестный каталог поставщика.")
        db = self._open()
        if db is None:
            return None
        with closing(db):
            row = db.execute("SELECT payload,updated,verified FROM catalogs WHERE source=?", (source,)).fetchone()
        if not row:
            return None
        data = _validated(source, json.loads(row[0]))
        stamp = datetime.fromisoformat(row[1])
        if stamp.tzinfo is None:
            raise ValueError("Некорректное время снимка.")
        return dict(data, updated=stamp.isoformat(), verified=bool(row[2]))


def catalog_is_fresh(result, *, now=None):
    if not result or result.get("verified", True) is not True:
        return False
    try:
        stamp = datetime.fromisoformat(result["updated"])
        age = ((now or datetime.now(timezone.utc)) - stamp).total_seconds()
        return 0 <= age <= CATALOG_TTL_SECONDS
    except (KeyError, TypeError, ValueError):
        return False
