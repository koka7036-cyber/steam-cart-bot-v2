"""Подтверждённые денежные записи с проверкой фактической выдачи и историей."""
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3

from services.seller_workspace import _plain

_FIELDS = frozenset(("platform", "order_id", "product", "revenue", "cost", "commission",
                     "currency", "refunds", "expenses", "evidence"))
_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
_MONEY = re.compile(r"[0-9]{1,10}(?:\.[0-9]{1,4})?\Z", re.ASCII)
_BASE = ("platform", "order_id", "product", "revenue", "cost", "commission", "currency")


def _validate(data):
    if not isinstance(data, dict) or set(data) != _FIELDS:
        raise ValueError("Укажите все фактические суммы и основание подтверждения.")
    if data["platform"] not in ("FunPay", "Playerok") or data["currency"] not in ("RUB", "USD"):
        raise ValueError("Проверьте площадку и валюту.")
    for key in ("order_id", "evidence"):
        if not isinstance(data[key], str) or not _ID.fullmatch(data[key]):
            raise ValueError("Укажите безопасный идентификатор заказа и основания.")
    product = data["product"]
    if (not isinstance(product, str) or not product.strip() or len(product) > 128
            or any(not c.isprintable() for c in product)):
        raise ValueError("Проверьте название товара.")
    clean = dict(data, product=product.strip(), confirmed=True)
    for field in ("revenue", "cost", "commission", "refunds", "expenses"):
        value = data[field]
        if not isinstance(value, str) or not _MONEY.fullmatch(value):
            raise ValueError("Укажите все суммы обычными неотрицательными числами.")
        clean[field] = format(Decimal(value).normalize(), "f")
    if Decimal(clean["revenue"]) <= 0 or Decimal(clean["refunds"]) > Decimal(clean["revenue"]):
        raise ValueError("Проверьте выручку и сумму возврата.")
    return clean


def _open(root, *, write=False):
    path = Path(root) / "var" / "seller-financial-ledger.sqlite3"
    _plain(path.parent)
    _plain(path)
    if path.exists() and path.stat().st_nlink != 1:
        raise ValueError("Файл финансового журнала должен быть обычным локальным файлом.")
    if not write:
        return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5) if path.exists() else None
    db = sqlite3.connect(path, timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS sales (platform TEXT NOT NULL, order_id TEXT NOT NULL, "
               "payload TEXT NOT NULL, PRIMARY KEY(platform,order_id))")
    db.execute("CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, platform TEXT NOT NULL, "
               "order_id TEXT NOT NULL, payload TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT "
               "(strftime('%Y-%m-%dT%H:%M:%fZ','now')))")
    db.commit()
    return db


def read_confirmed_sales(root):
    db = _open(root)
    if db is None:
        return ()
    with closing(db):
        rows = db.execute("SELECT CASE WHEN length(payload)<=4096 THEN payload END FROM sales "
                          "ORDER BY platform,order_id LIMIT 10001").fetchall()
    if len(rows) > 10000:
        raise ValueError("Финансовый журнал превышает допустимый размер.")
    result = []
    for (payload,) in rows:
        if not isinstance(payload, str):
            raise ValueError("Повреждённая финансовая запись.")
        record = json.loads(payload)
        if not isinstance(record, dict) or record.pop("confirmed", None) is not True:
            raise ValueError("Финансовая запись не подтверждена.")
        result.append(_validate(record))
    return tuple(result)


def record_confirmed_sale(root, data, *, confirmed=False):
    """Записать вручную сверенные суммы. Цена каталога сама по себе не доказательство."""
    if confirmed is not True:
        raise ValueError("Подтвердите фактические суммы и основание.")
    record = _validate(data)
    from financial_preview import load_financial_records
    legacy = load_financial_records(Path(root) / "financial_records.json")
    matching = [r for r in legacy if r.get("platform") == record["platform"]
                and r.get("order_id") == record["order_id"] and r.get("confirmed") is True]
    if matching and (len(matching) != 1 or not _same_amounts(matching[0], record)):
        raise ValueError("Заказ уже учтён в другом журнале. Сначала сверьте записи вручную.")
    from services.financial_delivery_reconciliation import read_financial_delivery_reconciliation
    proof = read_financial_delivery_reconciliation(Path(root) / "trading_core.sqlite3", [record])
    if not proof or proof["сверено"] != 1:
        raise ValueError("Подтверждённая выдача с этим заказом и резервом не найдена.")
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    with SQLiteТорговоеХранилище(Path(root) / "trading_core.sqlite3",
                                 только_чтение=True, без_миграций=True) as store:
        order = store.получить_заказ(record["platform"], record["order_id"])
        reserve = store.получить_резерв_заказа(record["platform"], record["order_id"])
        if (order is None or reserve is None or order.товар_id != record["product"]
                or reserve.товар_id != record["product"]):
            raise ValueError("Товар не совпадает с подтверждённым заказом и резервом.")
    encoded = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    key = (record["platform"], record["order_id"])
    with closing(_open(root, write=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT payload FROM sales WHERE platform=? AND order_id=?", key).fetchone()
        if row:
            previous = json.loads(row[0])
            if previous == record:
                return record
            if (any(previous.get(field) != record[field] for field in _BASE)
                    or Decimal(record["refunds"]) < Decimal(previous["refunds"])
                    or Decimal(record["expenses"]) < Decimal(previous["expenses"])
                    or previous["evidence"] == record["evidence"]):
                raise ValueError("Основные суммы неизменяемы. Для корректировки укажите новое основание.")
            db.execute("UPDATE sales SET payload=? WHERE platform=? AND order_id=?", (encoded, *key))
        else:
            db.execute("INSERT INTO sales VALUES(?,?,?)", (*key, encoded))
        db.execute("INSERT INTO history(platform,order_id,payload) VALUES(?,?,?)", (*key, encoded))
    return record


def _same_amounts(left, right):
    try:
        return (left.get("product") == right["product"]
                and left.get("currency") == right["currency"]
                and all(Decimal(str(left.get(k))) == Decimal(right[k])
                        for k in ("revenue", "cost", "commission", "refunds", "expenses")))
    except (ValueError, ArithmeticError, KeyError):
        return False


def financial_records_with_ledger(root, legacy):
    """Не суммировать два журнала, если они содержат один и тот же заказ."""
    result = list(legacy)
    index = {}
    for row in result:
        if row.get("confirmed") is True:
            index.setdefault((row.get("platform"), row.get("order_id")), []).append(row)
    for record in read_confirmed_sales(root):
        matching = index.get((record["platform"], record["order_id"]), [])
        if matching:
            if len(matching) != 1 or not _same_amounts(matching[0], record):
                raise ValueError("Обнаружен конфликт финансовых журналов. Нужна ручная сверка.")
        else:
            result.append(record)
    return tuple(result)
