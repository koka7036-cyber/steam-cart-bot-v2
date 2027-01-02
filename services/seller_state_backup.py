"""Проверка локальных данных продавца перед резервированием и восстановлением."""
from contextlib import closing
from hashlib import sha256
import json
import math
import re
import sqlite3

SELLER_FILES = {
    "seller-studio.sqlite3": {
        "proposals": "id:TEXT digest:TEXT created:TEXT payload:TEXT state:TEXT product:TEXT",
        "listing_actions": "id:TEXT proposal:TEXT payload:TEXT state:TEXT receipt:TEXT expected_revision:INTEGER",
        "sandbox_listings": "platform:TEXT listing:TEXT payload:TEXT revision:INTEGER",
    },
    "seller-accounts.sqlite3": {
        "accounts": "id:TEXT platform:TEXT label:TEXT owner:TEXT checked:TEXT state:TEXT orders:TEXT",
        "account_polling": "id:TEXT",
    },
    "seller-observations.sqlite3": {
        "observations": "source:TEXT order_id:TEXT item_id:TEXT status:TEXT seen:REAL conflict:INTEGER",
        "cursors": "source:TEXT cursor:TEXT",
        "official_accounts": "account:TEXT owner:INTEGER",
        "order_owners": "source:TEXT order_id:TEXT owner:INTEGER account:TEXT",
        "official_gaps": "account:TEXT owner:INTEGER cursor:TEXT detected:REAL resolved:REAL",
        "playerok_accounts": "account:TEXT owner:TEXT",
        "playerok_owners": "order_id:TEXT owner:TEXT account:TEXT",
        "playerok_holds": "order_id:TEXT reason:TEXT seen:REAL",
    },
}

# Точные определения из хранилищ продавца. Одних имён столбцов недостаточно:
# потеря UNIQUE или PRIMARY KEY нарушает защиту от повторных операций.
_TABLE_SQL = {
    "proposals": "id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, product TEXT",
    "listing_actions": "id TEXT PRIMARY KEY, proposal TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, receipt TEXT, expected_revision INTEGER NOT NULL",
    "sandbox_listings": "platform TEXT NOT NULL, listing TEXT NOT NULL, payload TEXT NOT NULL, revision INTEGER NOT NULL, PRIMARY KEY(platform,listing)",
    "accounts": "id TEXT PRIMARY KEY, platform TEXT NOT NULL, label TEXT NOT NULL, owner TEXT, checked TEXT, state TEXT NOT NULL DEFAULT 'Не проверено', orders TEXT NOT NULL DEFAULT '[]', UNIQUE(platform,label), UNIQUE(platform,owner)",
    "account_polling": "id TEXT PRIMARY KEY",
    "observations": "source TEXT NOT NULL, order_id TEXT NOT NULL, item_id TEXT, status TEXT NOT NULL, seen REAL NOT NULL, conflict INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(source,order_id)",
    "cursors": "source TEXT PRIMARY KEY, cursor TEXT",
    "official_accounts": "account TEXT PRIMARY KEY, owner INTEGER NOT NULL",
    "order_owners": "source TEXT NOT NULL, order_id TEXT NOT NULL, owner INTEGER NOT NULL, account TEXT NOT NULL, PRIMARY KEY(source,order_id)",
    "official_gaps": "account TEXT PRIMARY KEY, owner INTEGER NOT NULL, cursor TEXT NOT NULL, detected REAL NOT NULL, resolved REAL",
    "playerok_accounts": "account TEXT PRIMARY KEY, owner TEXT NOT NULL",
    "playerok_owners": "order_id TEXT PRIMARY KEY, owner TEXT NOT NULL, account TEXT NOT NULL",
    "playerok_holds": "order_id TEXT PRIMARY KEY, reason TEXT NOT NULL, seen REAL NOT NULL",
}


def _schema_signature(db, tables):
    """Включает ограничения таблиц, автоматические и явные индексы."""
    raw_objects = db.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
    )
    objects = tuple((kind, name, table, re.sub(r"\s*([(),])\s*", r"\1", sql) if sql else None)
                    for kind, name, table, sql in raw_objects)
    details = []
    for table in sorted(tables):
        columns = tuple(db.execute(f'PRAGMA table_xinfo("{table}")'))
        indexes = []
        for _, name, unique, origin, partial in db.execute(f'PRAGMA index_list("{table}")'):
            quoted = name.replace('"', '""')
            indexes.append((name, unique, origin, partial, tuple(db.execute(f'PRAGMA index_xinfo("{quoted}")'))))
        details.append((table, columns, tuple(sorted(indexes))))
    return objects, tuple(details)


def _reference_schema(tables):
    with closing(sqlite3.connect(":memory:")) as reference:
        for table in sorted(tables):
            reference.execute(f'CREATE TABLE {table} ({_TABLE_SQL[table]})')
        return _schema_signature(reference, tables)


def validate_seller_state(name, data):
    """Запрещает дополнительные таблицы, триггеры и неподдерживаемые поля."""
    from runtime_backup import RuntimeBackupError, _validate_sqlite_bytes, _reject_duplicate_json_keys

    _validate_sqlite_bytes(data, required=True)
    schemas = SELLER_FILES[name]
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            db.execute("PRAGMA query_only = ON")
            if db.execute("PRAGMA user_version").fetchone()[0] != 0:
                raise ValueError()
            if _schema_signature(db, schemas) != _reference_schema(schemas):
                raise ValueError()
            for table, columns in schemas.items():
                expected = [tuple(column.split(":")) for column in columns.split()]
                actual = list(db.execute(f'PRAGMA table_xinfo("{table}")'))
                if [(row[1], row[2].upper()) for row in actual] != expected or any(row[6] for row in actual):
                    raise ValueError()
                for index, row in enumerate(db.execute(f'SELECT * FROM "{table}"'), 1):
                    if index > 100_000:
                        raise ValueError()
                    for (_, kind), value in zip(expected, row):
                        if value is None:
                            continue
                        if (kind == "TEXT" and (not isinstance(value, str) or len(value) > 65536)
                                or kind == "INTEGER" and type(value) is not int
                                or kind == "REAL" and (type(value) not in (int, float) or not math.isfinite(value))):
                            raise ValueError()
                    record = dict(zip((column[0] for column in expected), row))
                    if table == "proposals":
                        payload = record["payload"]
                        if (not re.fullmatch(r"[0-9a-f]{32}", record["id"] or "")
                                or not isinstance(payload, str)
                                or sha256(payload.encode()).hexdigest() != record["digest"]
                                or record["state"] not in ("pending", "paused", "applied")):
                            raise ValueError()
                        parsed = json.loads(payload, object_pairs_hook=_reject_duplicate_json_keys)
                        if not isinstance(parsed, dict) or set(parsed) != {
                            "input", "offer", "lot", "updated", "figures", "warnings"
                        }:
                            raise ValueError()
                    elif table == "accounts":
                        if (not re.fullmatch(r"[0-9a-f]{32}", record["id"] or "")
                                or record["platform"] not in ("FunPayOfficial", "Playerok", "FunPay")
                                or not isinstance(record["label"], str) or not 1 <= len(record["label"]) <= 80):
                            raise ValueError()
                        orders = json.loads(record["orders"], object_pairs_hook=_reject_duplicate_json_keys)
                        if (not isinstance(orders, list) or len(orders) > 24 or any(
                            not isinstance(item, dict) or set(item) != {"id", "status"}
                            or not isinstance(item["id"], str) or len(item["id"]) > 128
                            or not isinstance(item["status"], str) or len(item["status"]) > 40
                            for item in orders
                        )):
                            raise ValueError()
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, sqlite3.Error) as exc:
        raise RuntimeBackupError("Хранилище продавца повреждено или не поддерживается") from exc
