"""Сверка явных финансовых записей с подтверждёнными выдачами ядра без записи."""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import json
import os
import re
import sqlite3
import stat

from financial_analytics import _money
from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ

_LIMIT = 10_000
_UNIT_LIMIT = 100_000
_CURRENCY = re.compile(r"[A-Z]{3}\Z", re.ASCII)
_STATES = frozenset({"delivered", "completed", "refunded"})


def _identity(value):
    return (isinstance(value, str) and value == value.strip() and 0 < len(value) <= 256
            and all(c.isprintable() for c in value))


def _valid_amounts(row, state):
    currency = row.get("currency")
    if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
        return False
    if any(_money(row.get(key)) is None for key in ("revenue", "cost", "commission")):
        return False
    if "refunds" in row or "expenses" in row:
        if any(_money(row.get(key)) is None for key in ("refunds", "expenses")):
            return False
    if state == "refunded":
        refund = _money(row.get("refunds"))
        if refund is None or refund <= 0 or refund > _money(row.get("revenue")):
            return False
    return True


def reconcile_financial_deliveries(deliveries, records):
    """Сопоставить подтверждённые выдачи и явные записи без возврата ID или сумм.

    Выдача задаётся парой (platform, order_id) либо тройкой со статусом
    delivered/completed/refunded. Счётчик дублей отражает число идентичностей
    с несколькими подтверждёнными записями. Неполные записи и отсутствие
    идентификатора считаются независимо. Валюты разных заказов не суммируются.
    """
    if (not isinstance(deliveries, (tuple, list)) or not isinstance(records, (tuple, list))
            or len(deliveries) > _LIMIT or len(records) > _LIMIT):
        raise ValueError("Объём финансовой сверки превышает допустимый предел")
    confirmed = {}
    for item in deliveries:
        if not isinstance(item, (tuple, list)) or len(item) not in (2, 3):
            raise ValueError("Некорректная подтверждённая выдача")
        platform, order_id = item[:2]
        state = item[2] if len(item) == 3 else "delivered"
        if not _identity(platform) or not _identity(order_id) or not isinstance(state, str) or state not in _STATES:
            raise ValueError("Некорректная подтверждённая выдача")
        key = (platform, order_id)
        if key in confirmed:
            raise ValueError("Повторная идентичность выдачи")
        confirmed[key] = state
    linked = {}
    incomplete = unidentified = unconfirmed = 0
    currencies = set()
    for row in records:
        if not isinstance(row, dict):
            raise ValueError("Некорректная финансовая запись")
        if row.get("confirmed") is not True:
            unconfirmed += 1
            continue
        platform, order_id = row.get("platform"), row.get("order_id")
        key = (platform, order_id) if _identity(platform) and _identity(order_id) else None
        state = confirmed.get(key) if key else None
        valid = _valid_amounts(row, state)
        if not valid:
            incomplete += 1
        elif isinstance(row.get("currency"), str):
            currencies.add(row["currency"])
        if key is None:
            unidentified += 1
        else:
            linked.setdefault(key, []).append(valid)
    return {
        "выдач_подтверждено": len(confirmed),
        "сверено": sum(len(values) == 1 and values[0] for key, values in linked.items() if key in confirmed),
        "без_записи": sum(key not in linked for key in confirmed),
        "дубли": sum(len(values) > 1 for values in linked.values()),
        "без_подтвержденной_выдачи": sum(key not in confirmed for key in linked),
        "неполные_записи": incomplete,
        "без_идентификатора": unidentified,
        "неподтвержденные_записи": unconfirmed,
        "валюты_различаются": len(currencies) > 1,
    }


def _remote_database(path):
    """Проверить UNC и сетевой диск до обращения к файловой системе."""
    raw = os.fspath(path)
    if raw.startswith((chr(92) * 2, "//")):
        return True
    if os.name != "nt":
        return False
    drive, _ = os.path.splitdrive(raw)
    if len(drive) != 2 or drive[1] != ":":
        return True
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(drive + chr(92)) not in {2, 3, 6}
    except (AttributeError, OSError):
        return True


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторный ключ аудита")
        result[key] = value
    return result


def _plain_database(path):
    path = Path(os.path.abspath(os.fspath(path)))
    if _remote_database(path):
        raise ValueError("Сетевая база не поддерживается")
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                or (part != path and not stat.S_ISDIR(info.st_mode))
                or (part == path and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
            raise ValueError("Недопустимый путь базы торгового ядра")
    return path


def read_financial_delivery_reconciliation(path, records):
    """Прочитать подтверждённые выдачи из ядра в одной транзакции только для чтения.

    None означает отсутствие базы. Повреждение, неподдерживаемая схема или
    превышение лимита приводят к ValueError. Идентификаторы остаются внутри сервиса.
    """
    try:
        candidate = Path(os.path.abspath(os.fspath(Path(path).expanduser())))
        if _remote_database(candidate):
            raise ValueError("Сетевая база не поддерживается")
        if not candidate.exists() and not candidate.is_symlink():
            return None
        db_path = _plain_database(candidate)
        original = db_path.lstat()
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            budget = [5000]
            def progress():
                budget[0] -= 1
                return int(budget[0] <= 0)
            db.set_progress_handler(progress, 1000)
            db.execute("BEGIN")
            if db.execute("PRAGMA user_version").fetchone()[0] != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ValueError("Версия торговой базы не подтверждена")
            for table, columns in (
                ("delivery_attempts", {"delivery_id", "order_platform", "order_id", "reservation_id", "state"}),
                ("orders", {"platform", "order_id", "product_id", "quantity", "state"}),
                ("reservations", {"reservation_id", "order_platform", "order_id", "product_id", "quantity", "unit_count", "state"}),
                ("marketplace_order_snapshots", {"platform", "order_id", "product_id", "quantity", "state"}),
                ("audit_log", {"order_platform", "order_id", "action", "details_json"}),
                ("reservation_units", {"reservation_id", "unit_id", "ordinal"}),
                ("inventory_units", {"unit_id", "product_id", "state", "reservation_id", "order_platform", "order_id"}),
            ):
                kind = db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
                actual = {row[1] for row in db.execute("PRAGMA table_info(" + table + ")")}
                if kind != ("table",) or not columns <= actual:
                    raise ValueError("Схема торговой базы не подтверждена")
            rows = db.execute("""
                SELECT d.order_platform,d.order_id,d.reservation_id,d.delivery_id,
                       o.platform,o.order_id,o.product_id,o.quantity,o.state,
                       r.order_platform,r.order_id,r.product_id,r.quantity,r.unit_count,r.state,
                       s.product_id,s.quantity,s.state
                FROM delivery_attempts d
                LEFT JOIN orders o ON o.platform=d.order_platform AND o.order_id=d.order_id
                LEFT JOIN reservations r ON r.reservation_id=d.reservation_id
                LEFT JOIN marketplace_order_snapshots s ON s.platform=d.order_platform AND s.order_id=d.order_id
                WHERE d.state='delivered' LIMIT ?
            """, (_LIMIT + 1,)).fetchall()
            if len(rows) > _LIMIT:
                raise ValueError("Объём выдач превышает допустимый предел")
            deliveries = []
            reservations = {}
            total_units = 0
            for row in rows:
                (platform, order_id, reservation, delivery_id, op, oi, product, quantity, order_state,
                 rp, ri, rproduct, rquantity, units, rstate, sproduct, squantity, sstate) = row
                if not all(_identity(value) for value in (reservation, delivery_id)):
                    raise ValueError("Идентичность выдачи не подтверждена")
                audit = db.execute("""SELECT CASE WHEN length(details_json)<=4096 THEN details_json END
                    FROM audit_log WHERE order_platform=? AND order_id=?
                    AND action IN ('delivery_confirmed','delivery_reconciled_confirmed') LIMIT 2""",
                    (platform, order_id)).fetchall()
                if len(audit) != 1 or not isinstance(audit[0][0], str):
                    raise ValueError("Аудит выдачи не подтверждён")
                try:
                    details = json.loads(audit[0][0], object_pairs_hook=_unique)
                except (ValueError, RecursionError):
                    raise ValueError("Аудит выдачи повреждён") from None
                if (not isinstance(details, dict) or details.get("delivery_id") != delivery_id
                        or details.get("reservation_id") != reservation):
                    raise ValueError("Аудит не связан с выдачей и резервом")
                if (not _identity(platform) or not _identity(order_id) or (op, oi) != (platform, order_id)
                        or (rp, ri, rproduct, rquantity, rstate) != (platform, order_id, product, quantity, "consumed")
                        or type(quantity) is not int or quantity < 1 or type(units) is not int or units < 1
                        or not _identity(product) or order_state not in _STATES
                        or (sstate is not None and sstate not in {"paid", "processing", "reserved", "sending",
                                                               "delivered", "completed", "refunded"})
                        or (sstate is not None and (sproduct, squantity) != (product, quantity))):
                    raise ValueError("Связь выдачи, заказа и резерва не подтверждена")
                if reservation in reservations:
                    raise ValueError("Резерв связан с несколькими выдачами")
                total_units += units
                if total_units > _UNIT_LIMIT:
                    raise ValueError("Объём складских единиц превышает допустимый предел")
                reservations[reservation] = (platform, order_id, product, units)
                state = "refunded" if "refunded" in (order_state, sstate) else order_state
                deliveries.append((platform, order_id, state))
            seen_units = set()
            for reservation, (platform, order_id, product, units) in reservations.items():
                physical = db.execute("""SELECT ru.ordinal,ru.unit_id,i.unit_id,i.product_id,i.state,
                           i.reservation_id,i.order_platform,i.order_id
                    FROM reservation_units ru LEFT JOIN inventory_units i ON i.unit_id=ru.unit_id
                    WHERE ru.reservation_id=? ORDER BY ru.ordinal LIMIT ?""", (reservation, units + 1)).fetchall()
                if len(physical) != units:
                    raise ValueError("Состав физического резерва не подтверждён")
                for ordinal, (position, unit, actual, item, state, rid, rp, ri) in enumerate(physical):
                    if (position != ordinal or not _identity(unit) or unit != actual or unit in seen_units
                            or (item, state, rid, rp, ri) != (product, "consumed", reservation, platform, order_id)):
                        raise ValueError("Физическая единица не связана с выдачей")
                    seen_units.add(unit)
            physical_count = db.execute("""SELECT COUNT(*) FROM inventory_units i JOIN delivery_attempts d
                ON d.reservation_id=i.reservation_id WHERE d.state='delivered'""").fetchone()[0]
            if physical_count != total_units:
                raise ValueError("Обнаружены лишние единицы физического резерва")
            if not os.path.samestat(original, db_path.lstat()):
                raise ValueError("База изменилась во время чтения")
        return reconcile_financial_deliveries(deliveries, records)
    except (OSError, sqlite3.Error, TypeError, OverflowError):
        raise ValueError("Локальная база торгового ядра недоступна или повреждена") from None
