"""Проверка явных ссылок FunPay на резерв в снимке без изменения данных."""
from contextlib import closing
import re
import sqlite3

from services.steam_asset_identity import сформировать_идентификатор_единицы


def проверить_ссылки_playerok(ledger: dict, core_data: bytes) -> None:
    """Сверить идентичность заказов ядра с журналом без вывода количества из sets."""
    orders = ledger.get("orders")
    if not isinstance(orders, dict):
        raise ValueError("Некорректный журнал Playerok")
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(core_data)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        query = "SELECT order_id FROM orders WHERE platform='Playerok'"
        if "marketplace_order_snapshots" in tables:
            query += " UNION SELECT order_id FROM marketplace_order_snapshots WHERE platform='Playerok'"
        for (order_id,) in db.execute(query):
            record = orders.get(order_id)
            if (not isinstance(order_id, str) or not order_id or not isinstance(record, dict)
                    or record.get("deal_id") != order_id):
                raise ValueError("Заказ Playerok не связан с журналом")


def проверить_ссылки_funpay(ledger: dict, core_data: bytes | None) -> None:
    """Старые записи без ссылки допустимы. Явная ссылка должна подтверждаться ядром."""
    orders = ledger.get("orders") if isinstance(ledger.get("orders"), dict) else ledger
    linked = [(key, record) for key, record in orders.items()
              if isinstance(record, dict) and record.get("core_reservation_id") is not None]
    if not linked:
        return
    if core_data is None:
        raise ValueError("Отсутствует ядро для ссылок FunPay")
    seen = set()
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(core_data)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        for key, record in linked:
            link = record["core_reservation_id"]
            number = record.get("funpay_order_number")
            if (not isinstance(link, str) or not link or link != link.strip() or len(link) > 256
                    or link in seen or not isinstance(number, str)
                    or re.fullmatch(r"[A-Za-z0-9]{4,24}", number, re.ASCII) is None):
                raise ValueError("Некорректная ссылка FunPay")
            number = number.upper()
            if key != f"fp-order-{number}" or record.get("key") != key:
                raise ValueError("Некорректный ключ заказа FunPay")
            seen.add(link)
            row = db.execute(
                """SELECT r.order_platform,r.order_id,r.product_id,r.state,
                          o.product_id,o.quantity,o.idempotency_key
                   FROM reservations r JOIN orders o
                     ON o.platform=r.order_platform AND o.order_id=r.order_id
                   WHERE r.reservation_id=?""", (link,)
            ).fetchone()
            count = record.get("sets_total")
            if (row is None or row[0] != "FunPay" or row[1] != number or row[2] != row[4]
                    or type(count) is not int or count < 1 or row[5] != count
                    or row[6] != f"FunPay:{number}"):
                raise ValueError("Ссылка FunPay не совпадает с заказом ядра")
            legacy = record.get("reservation")
            if legacy is None and record.get("status") != "reserved":
                continue
            assets = legacy.get("asset_ids") if isinstance(legacy, dict) else None
            if ((record.get("status") == "reserved" and row[3] != "reserved")
                    or not isinstance(assets, list) or len(assets) != count * 5):
                raise ValueError("Резерв FunPay не подтверждён")
            expected = []
            for asset in assets:
                if isinstance(asset, bool) or not isinstance(asset, (str, int)):
                    raise ValueError("Некорректный актив FunPay")
                raw = str(asset)
                if not raw.isascii() or not raw.isdigit() or len(raw) > 32 or raw.startswith("0"):
                    raise ValueError("Некорректный актив FunPay")
                expected.append(сформировать_идентификатор_единицы(legacy.get("steamid64"), raw))
            actual = [r[0] for r in db.execute(
                "SELECT unit_id FROM reservation_units WHERE reservation_id=? ORDER BY ordinal", (link,)
            )]
            if len(set(expected)) != len(expected) or actual != expected:
                raise ValueError("Состав резерва FunPay не совпадает с ядром")
