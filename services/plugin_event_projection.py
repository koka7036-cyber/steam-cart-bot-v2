"""Разрешённая проекция текущего снимка заказа для события расширения."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat

from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ
from services.trading_core import СостояниеЗаказа

_ACTIONS = frozenset({
    "marketplace_snapshot_created", "marketplace_snapshot_updated", "reservation_created",
    "reservation_released", "delivery_confirmed", "delivery_uncertain", "delivery_manual_review",
})
_PERMISSIONS = frozenset({"orders.read", "inventory.read", "catalog.read"})


def _identity(value, limit=256):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= limit
            and not any(ord(c) < 32 or 0x7f <= ord(c) <= 0x9f
                        or 0xd800 <= ord(c) <= 0xdfff or ord(c) in (0x2028, 0x2029) for c in value))


def project_plugin_event(path, audit_row, permissions):
    """Вернуть только разрешённые поля текущего снимка. Исторические значения не восстанавливаются."""
    if isinstance(permissions, (str, bytes)):
        raise ValueError("Некорректные права расширения")
    try:
        granted = frozenset(permissions) & _PERMISSIONS
    except TypeError:
        raise ValueError("Некорректные права расширения") from None
    if not granted:
        return {}
    if (not isinstance(audit_row, (tuple, list)) or len(audit_row) != 3):
        raise ValueError("Некорректная запись события")
    audit_id, action, created = audit_row
    if (type(audit_id) is not int or audit_id < 1 or not isinstance(action, str) or not isinstance(action, str) or action not in _ACTIONS
            or not _identity(created, 64)):
        raise ValueError("Некорректная запись события")
    try:
        path = Path(os.path.abspath(os.fspath(path)))
        if str(path).startswith(chr(92) * 2):
            raise ValueError("Сетевая база не поддерживается")
        original = None
        for part in reversed((path, *path.parents)):
            info = part.lstat()
            if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                    or (part != path and not stat.S_ISDIR(info.st_mode))
                    or (part == path and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
                raise ValueError("Недопустимый путь базы")
            if part == path:
                original = info
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            if db.execute("PRAGMA user_version").fetchone()[0] != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ValueError("Версия схемы не подтверждена")
            for table, columns in (
                ("audit_log", {"audit_id", "order_platform", "order_id", "action", "created_at"}),
                ("orders", {"platform", "order_id", "product_id", "quantity", "state"}),
                ("marketplace_order_snapshots", {"platform", "order_id", "product_id", "quantity", "state"}),
                ("inventory_units", {"product_id", "state"}),
            ):
                kind = db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
                actual = {r["name"] for r in db.execute("PRAGMA table_info(" + table + ")")}
                if kind is None or kind["type"] != "table" or not columns <= actual:
                    raise ValueError("Схема базы не подтверждена")
            row = db.execute("SELECT order_platform, order_id, action, created_at FROM audit_log "
                             "WHERE audit_id=?", (audit_id,)).fetchone()
            if row is None or row["action"] != action or row["created_at"] != created:
                raise ValueError("Событие не совпадает с журналом")
            platform, order_id = row["order_platform"], row["order_id"]
            if platform not in ("FunPay", "Playerok") or not _identity(order_id):
                raise ValueError("Связь события не подтверждена")
            table = "marketplace_order_snapshots" if action.startswith("marketplace_snapshot_") else "orders"
            rows = db.execute("SELECT platform, order_id, product_id, quantity, state FROM " + table +
                              " WHERE platform=? AND order_id=?", (platform, order_id)).fetchall()
            if len(rows) != 1:
                raise ValueError("Текущий заказ не подтверждён")
            current = rows[0]
            product, quantity, state = current["product_id"], current["quantity"], current["state"]
            if (current["platform"] != platform or current["order_id"] != order_id or not _identity(product, 128)
                    or type(quantity) is not int or not 1 <= quantity <= 1_000_000
                    or state not in {s.value for s in СостояниеЗаказа}):
                raise ValueError("Текущий заказ повреждён")
            result = {"snapshot": "current"}
            if "orders.read" in granted:
                result["order"] = {"platform": platform, "state": state, "quantity": quantity}
            if "catalog.read" in granted:
                result["catalog"] = {"product_id": product}
            if "inventory.read" in granted:
                available = db.execute("SELECT COUNT(*) FROM inventory_units "
                                       "WHERE product_id=? COLLATE BINARY AND state='available'", (product,)).fetchone()[0]
                if type(available) is not int or available < 0:
                    raise ValueError("Остаток не подтверждён")
                result["inventory"] = {"available": available}
            if not os.path.samestat(original, path.lstat()):
                raise ValueError("База изменилась во время чтения")
            return result
    except (OSError, sqlite3.Error, TypeError, OverflowError):
        raise ValueError("Проекция события недоступна") from None
