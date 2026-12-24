"""Безопасный просмотр плана выдачи из локальной базы без записи."""
from __future__ import annotations

from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
import sqlite3

from product_model import Product
from services.delivery_plan import СпособВыдачи, составить_план_выдачи
from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import (
    Заказ, Резерв, СнимокЗаказа, СостояниеЗаказа, СостояниеРезерва,
)


def _проверить_id(value: str) -> None:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > 256 or any(ord(c) < 32 or ord(c) == 127
                                       or 0xD800 <= ord(c) <= 0xDFFF for c in value)):
        raise ValueError("Идентификатор заказа или площадки задан некорректно")


def _заказ(row: sqlite3.Row) -> Заказ:
    try:
        return Заказ(row["platform"], row["order_id"], row["product_id"], row["quantity"],
                     СостояниеЗаказа(row["state"]), row["idempotency_key"])
    except (TypeError, ValueError):
        raise ValueError("Сохранённый заказ содержит неподтверждённые данные") from None


def прочитать_план_выдачи(
    путь: str | Path,
    площадка: str,
    заказ_id: str,
    товары: Iterable[Product],
    правила_steam: SteamSetProductRules | None = None,
) -> dict[str, str | bool | int] | None:
    """Прочитать согласованный план. Возвращает None, если базы или заказа нет.

    Ошибки содержат только безопасные сообщения. Складские ID, ключи и
    содержимое материалов не возвращаются. База не создаётся и не мигрируется.
    """
    _проверить_id(площадка)
    _проверить_id(заказ_id)
    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        if (path.is_symlink() or not path.is_file()
                or getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
            raise ValueError("Путь базы торгового ядра не является обычным файлом")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            if db.execute("PRAGMA user_version").fetchone()[0] != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ValueError("Версия базы торгового ядра не подтверждена")
            if (db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                    or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
                raise ValueError("Целостность базы торгового ядра не подтверждена")
            row = db.execute(
                "SELECT * FROM orders WHERE platform=? AND order_id=?", (площадка, заказ_id)
            ).fetchone()
            if row is None:
                return None
            order = _заказ(row)
            snapshots = db.execute(
                "SELECT * FROM marketplace_order_snapshots WHERE platform=? AND order_id=?",
                (площадка, заказ_id),
            ).fetchall()
            if len(snapshots) != 1:
                raise ValueError("Сохранённый снимок оплаты отсутствует или неоднозначен")
            snapshot = СнимокЗаказа(_заказ(snapshots[0]), snapshots[0]["revision"])
            reserves = db.execute(
                "SELECT * FROM reservations WHERE order_platform=? AND order_id=?",
                (площадка, заказ_id),
            ).fetchall()
            if len(reserves) != 1:
                raise ValueError("Активный резерв заказа отсутствует или неоднозначен")
            reserve = reserves[0]
            rows = db.execute(
                """SELECT ru.unit_id, ru.ordinal, iu.product_id, iu.state,
                          iu.reservation_id, iu.order_platform, iu.order_id
                   FROM reservation_units ru LEFT JOIN inventory_units iu ON iu.unit_id=ru.unit_id
                   WHERE ru.reservation_id=? ORDER BY ru.ordinal""", (reserve["reservation_id"],),
            ).fetchall()
            count = db.execute(
                "SELECT COUNT(*) FROM inventory_units WHERE reservation_id=?",
                (reserve["reservation_id"],),
            ).fetchone()[0]
            if (type(reserve["unit_count"]) is not int or reserve["unit_count"] < 1
                    or len(rows) != reserve["unit_count"] or count != len(rows)
                    or any(unit["ordinal"] != index or unit["product_id"] != order.товар_id
                           or unit["state"] != "reserved"
                           or unit["reservation_id"] != reserve["reservation_id"]
                           or unit["order_platform"] != площадка or unit["order_id"] != заказ_id
                           for index, unit in enumerate(rows))):
                raise ValueError("Фактический состав резерва не подтверждён")
            try:
                reservation = Резерв(
                    reserve["reservation_id"], f"{площадка}:{заказ_id}", reserve["product_id"],
                    tuple(unit["unit_id"] for unit in rows), СостояниеРезерва(reserve["state"]),
                )
            except (TypeError, ValueError):
                raise ValueError("Сохранённый резерв содержит неподтверждённые данные") from None
            if reserve["quantity"] != order.количество:
                raise ValueError("Количество резерва не совпадает с заказом")
    except (OSError, sqlite3.Error, TypeError, KeyError, IndexError):
        raise ValueError("Локальная база торгового ядра недоступна или повреждена") from None

    try:
        matches = [p for p in товары if isinstance(p, Product) and p.product_id == order.товар_id]
    except TypeError:
        raise ValueError("Каталог товаров недоступен") from None
    if len(matches) != 1:
        raise ValueError("Товар заказа отсутствует в каталоге или неоднозначен")
    product = matches[0]
    units = 1
    if product.delivery_method == СпособВыдачи.STEAM_TRADE.value:
        if not isinstance(правила_steam, SteamSetProductRules):
            raise ValueError("Для Steam нужны проверенные правила состава набора")
        units = len(правила_steam.классы(product.product_id))
    plan = составить_план_выдачи(product, order, reservation, snapshot, единиц_на_товар=units)
    return {
        "способ": plan.способ.value,
        "требует_оператора": plan.требует_оператора,
        "ревизия_снимка": plan.ревизия_снимка,
        "количество": plan.количество,
        "единиц_на_товар": plan.единиц_на_товар,
    }
