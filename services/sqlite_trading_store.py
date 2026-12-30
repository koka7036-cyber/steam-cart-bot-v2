"""Транзакционное хранилище общего торгового ядра на SQLite.

Хранилище является отдельным модулем ядра и не импортирует платформенные
ledger. Вызывающий код передаёт товары и единицы склада явно.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from collections.abc import Iterable, Iterator, Mapping
from collections.abc import Callable
from uuid import uuid4

from services.trading_core import (
    Выдача,
    Заказ,
    Резерв,
    СостояниеЗаказа,
    СостояниеРезерва,
    СостояниеВыдачи,
    СнимокЗаказа,
    ТорговоеСобытие,
)


ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ = 12
_ВЕРСИЯ_СХЕМЫ = ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ
_МАКСИМАЛЬНЫЙ_ТАЙМАУТ_СЕК = 300
_МАКСИМАЛЬНЫЙ_TTL_INBOX_СЕК = 3600
_МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ = 10_000
SQL_СОСТОЯНИЕ_АРЕНДЫ = (
    "CASE WHEN state != 'processing' THEN NULL "
    "WHEN typeof(lease_until) NOT IN ('integer','real') OR "
    "lease_until NOT BETWEEN -1.7976931348623157e308 AND 1.7976931348623157e308 THEN 'unknown_lease' "
    "WHEN lease_until<=? THEN 'expired' ELSE 'active' END"
)


def прочитать_счётчики_аренды(connection, source, now):
    """Посчитать проблемы аренды без чтения ключей и содержимого событий."""
    row = connection.execute(
        f"WITH leases AS (SELECT {SQL_СОСТОЯНИЕ_АРЕНДЫ} AS lease FROM marketplace_events WHERE source=?) "
        "SELECT COALESCE(SUM(lease='expired'),0), COALESCE(SUM(lease='unknown_lease'),0) FROM leases",
        (now, source),
    ).fetchone()
    return {"аренда_истекла": int(row[0]), "аренда_неизвестна": int(row[1])}
MANUAL_STOCK_SOURCE = "__steam_cart_manual_v1__"
ПРИЧИНЫ_ПРОВЕРКИ_СОБЫТИЯ = frozenset({
    "retry_exhausted", "invalid_event", "refund_unconfirmed", "payment_unconfirmed",
    "product_mapping_invalid", "stock_insufficient", "reservation_conflict",
    "identity_mismatch", "order_unconfirmed",
})
_ИДЕНТИФИКАТОР_АУДИТОРА = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
_ИСТОЧНИКИ_РУЧНОЙ_СВЕРКИ = frozenset({
    "steam_history",
    "asf_status",
    "marketplace_status",
    "supplier_status",
    "other_read_only",
})
_СОСТОЯНИЯ_РЕЗЕРВА = {
    "reserved": СостояниеРезерва.СОЗДАН,
    "released": СостояниеРезерва.ОСВОБОЖДЁН,
    "consumed": СостояниеРезерва.ИСПОЛЬЗОВАН,
    "manual_review": СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА,
}
_СОСТОЯНИЯ_ВЫДАЧИ = {
    "pending": СостояниеВыдачи.ОЖИДАЕТ,
    "sending": СостояниеВыдачи.ВЫПОЛНЯЕТСЯ,
    "delivered": СостояниеВыдачи.ВЫПОЛНЕНА,
    "unknown": СостояниеВыдачи.НЕИЗВЕСТНО,
    "failed": СостояниеВыдачи.ОШИБКА,
    "manual_review": СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА,
}


class ОшибкаТорговогоХранилища(RuntimeError):
    """Базовая ошибка безопасной работы с локальным торговым хранилищем."""


class КонфликтРезервирования(ОшибкаТорговогоХранилища):
    """Повторная команда расходится с уже сохранённой идентичностью."""


class НедостаточноЕдиниц(ОшибкаТорговогоХранилища):
    """В складе нет достаточного количества свободных единиц."""


@dataclass(frozen=True)
class ОтчётЦелостности:
    здорово: bool
    ошибки: tuple[str, ...]
    версия_схемы: int


@dataclass(frozen=True)
class ОтчётСверкиЕдиниц:
    новых: int
    свободных: int
    заблокированных: int
    применено: bool


@dataclass(frozen=True)
class МатериалПоставкиШифротекст:
    поставщик_id: str
    заказ_поставщика_id: str
    товар_id: str
    единица_id: str
    ключ_id: str
    nonce: bytes
    ciphertext: bytes


@dataclass(frozen=True)
class МетаданныеЗащищённойПоставки:
    товар_id: str
    количество: int
    ключ_id: str | None
    material_hmac: bytes | None


@dataclass(frozen=True)
class КонтекстРезерваМатериала:
    площадка: str
    заказ_id: str
    количество: int
    выдача_активна: bool


def _идентификатор(value: str, label: str, *, maximum: int = 256) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} должен быть строкой")
    normalized = value.strip()
    if (
        not normalized
        or len(normalized) > maximum
        or any(ord(char) < 32 or ord(char) == 127 for char in normalized)
    ):
        raise ValueError(f"{label} задан некорректно")
    return normalized


def _хеш_единиц(unit_ids: Iterable[str]) -> str:
    payload = json.dumps(sorted(unit_ids), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def проверить_карту_единиц(units: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    if not isinstance(units, Mapping) or not 1 <= len(units) <= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
        raise ValueError("Для сверки требуется карта от 1 до 10 000 единиц")
    pairs, seen = [], set()
    for unit, product in units.items():
        unit = _идентификатор(unit, "Идентификатор единицы")
        product = _идентификатор(product, "Идентификатор товара")
        if unit in seen:
            raise КонфликтРезервирования("В карте повторяется складская единица")
        seen.add(unit)
        pairs.append((unit, product))
    return tuple(pairs)


def сверить_строки_единиц(connection: sqlite3.Connection, pairs: tuple[tuple[str, str], ...]):
    """Классифицировать единицы в текущей транзакции без изменения состояний."""
    new, available, blocked = [], 0, 0
    for unit, product in pairs:
        row = connection.execute(
            "SELECT product_id, state, reservation_id, order_platform, order_id "
            "FROM inventory_units WHERE unit_id = ?", (unit,),
        ).fetchone()
        if row is None:
            new.append((unit, product))
        elif row["product_id"] != product:
            raise КонфликтРезервирования("Складская единица связана с другим товаром")
        elif row["state"] == "available":
            if any(row[key] is not None for key in ("reservation_id", "order_platform", "order_id")):
                raise КонфликтРезервирования("Свободная единица содержит связь с заказом")
            available += 1
        elif row["state"] in {"reserved", "consumed", "manual_review"}:
            blocked += 1
        else:
            raise КонфликтРезервирования("Состояние складской единицы не подтверждено")
    return new, available, blocked


class SQLiteТорговоеХранилище:
    """Персистентный склад и атомарный менеджер резервов.

    Экземпляр не включает миграцию существующих JSON-ledger и не подключается
    к торговым обработчикам автоматически. Путь к базе задаётся вызывающим кодом.
    """

    def __init__(
        self,
        путь: str | Path,
        *,
        timeout: float = 10.0,
        clock: Callable[[], float] = time.time,
        только_чтение: bool = False,
        без_миграций: bool = False,
    ) -> None:
        if type(только_чтение) is not bool or type(без_миграций) is not bool:
            raise ValueError("Режимы открытия должны быть логическими значениями")
        if (только_чтение or без_миграций) and str(путь) == ":memory:":
            raise ValueError("Для этого режима требуется существующая файловая база")
        self._только_чтение = только_чтение
        self._без_миграций = без_миграций
        self._идентичность_файла = None
        self._memory_uri = None
        self._memory_anchor = None
        if str(путь) == ":memory:":
            self.путь = Path(":memory:")
            self._memory_uri = f"file:steam-cart-{uuid4().hex}?mode=memory&cache=shared"
        elif без_миграций:
            self.путь = Path(путь).expanduser().absolute()
            self._идентичность_файла = self._проверить_обычный_файл(self.путь)
        else:
            self.путь = Path(путь).expanduser().resolve()
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
            or timeout > _МАКСИМАЛЬНЫЙ_ТАЙМАУТ_СЕК
        ):
            raise ValueError("Таймаут SQLite должен быть положительным и не превышать 300 секунд")
        self.timeout = float(timeout)
        if not callable(clock):
            raise ValueError("Часы SQLite должны быть вызываемыми")
        self._clock = clock
        self._schema_ready = False
        if self._memory_uri:
            self._memory_anchor = sqlite3.connect(self._memory_uri, uri=True, isolation_level=None)
        elif not self._только_чтение and not без_миграций:
            self.путь.parent.mkdir(parents=True, exist_ok=True)
        try:
            if self._только_чтение or без_миграций:
                self._schema_ready = True
                with self._транзакция() as connection:
                    if без_миграций:
                        self._проверить_схему(connection)
            else:
                self._применить_миграции()
        except Exception:
            self.закрыть()
            raise

    def закрыть(self) -> None:
        """Освободить память изолированного хранилища после сценария."""
        if self._memory_anchor is not None:
            self._memory_anchor.close()
            self._memory_anchor = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.закрыть()

    @staticmethod
    def _проверить_обычный_файл(path: Path) -> os.stat_result:
        """Не следовать ссылкам и точкам повторной обработки в пути существующей базы."""
        if str(path).startswith(("\\\\", "//")) or ".." in path.parts:
            raise ОшибкаТорговогоХранилища("Сетевой или неоднозначный путь торговой базы запрещён")
        try:
            for part in (*reversed(path.parents), path):
                info = part.lstat()
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                ):
                    raise ОшибкаТорговогоХранилища("Ссылки в пути торговой базы запрещены")
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ОшибкаТорговогоХранилища("Торговая база должна быть обычным файлом без ссылок")
            return info
        except OSError as exc:
            raise ОшибкаТорговогоХранилища("Существующая торговая база недоступна") from exc

    def _подключиться(self) -> sqlite3.Connection:
        if self._memory_uri and self._memory_anchor is None:
            raise ОшибкаТорговогоХранилища("Изолированное хранилище закрыто")
        if self._без_миграций:
            current = self._проверить_обычный_файл(self.путь)
            if not os.path.samestat(self._идентичность_файла, current):
                raise ОшибкаТорговогоХранилища("Торговая база была заменена")
        if self._только_чтение or self._без_миграций:
            target = self.путь.as_uri() + ("?mode=ro" if self._только_чтение else "?mode=rw")
        else:
            target = self._memory_uri or self.путь
        connection = sqlite3.connect(
            target,
            timeout=self.timeout,
            isolation_level=None,
            uri=bool(self._memory_uri or self._только_чтение or self._без_миграций),
        )
        if self._без_миграций:
            try:
                current = self._проверить_обычный_файл(self.путь)
                if not os.path.samestat(self._идентичность_файла, current):
                    raise ОшибкаТорговогоХранилища("Торговая база была заменена при открытии")
            except Exception:
                connection.close()
                raise
        if self._только_чтение:
            connection.execute("PRAGMA query_only = ON")
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {max(1, int(self.timeout * 1000))}")
        return connection

    @contextmanager
    def _транзакция(self, *, запись: bool = False) -> Iterator[sqlite3.Connection]:
        if запись and self._только_чтение:
            raise ОшибкаТорговогоХранилища("Хранилище открыто только для чтения")
        connection = self._подключиться()
        try:
            connection.execute("BEGIN IMMEDIATE" if запись else "BEGIN")
            if self._schema_ready:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version != _ВЕРСИЯ_СХЕМЫ:
                    raise ОшибкаТорговогоХранилища(
                        "Версия схемы изменилась после открытия хранилища; транзакция остановлена"
                    )
                if self._без_миграций:
                    self._проверить_структуру_существующей_базы(connection)
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _проверить_структуру_существующей_базы(connection: sqlite3.Connection) -> None:
        """Проверить поля перед работой с существующей базой без миграций."""
        expected = {
            "orders": "platform order_id product_id quantity state idempotency_key",
            "inventory_units": "unit_id product_id state reservation_id order_platform order_id",
            "reservations": "reservation_id order_platform order_id product_id quantity state unit_count",
            "reservation_units": "reservation_id unit_id ordinal",
            "audit_log": "audit_id order_platform order_id action details_json created_at",
            "delivery_attempts": "delivery_id order_platform order_id reservation_id idempotency_key state material_released external_provider external_reference steam_dispatch_claimed",
            "marketplace_events": "receipt_id source event_id event_type idempotency_key order_id state attempt_count claim_token lease_until available_at",
            "marketplace_order_snapshots": "platform order_id product_id quantity state idempotency_key revision",
            "supplier_inventory_imports": "supplier_id supplier_order_id product_id quantity units_sha256 created_at delivery_key_id delivery_hmac",
            "supplier_inventory_import_units": "supplier_id supplier_order_id unit_id",
            "supplier_delivery_materials": "unit_id ordinal key_id nonce ciphertext",
            "supplier_stock_receipts": "receipt_key product_id unit_count unit_ids_sha256 created_at",
        }
        for table, columns in expected.items():
            fields = tuple(connection.execute(f"PRAGMA table_info({table})"))
            actual = {row["name"] for row in fields}
            if actual != set(columns.split()):
                raise ОшибкаТорговогоХранилища("Структура существующей торговой базы не совпадает с версией")
            if table in {"marketplace_events", "audit_log"}:
                key = "receipt_id" if table == "marketplace_events" else "audit_id"
                if [(row["name"], row["pk"]) for row in fields if row["pk"]] != [(key, 1)]:
                    raise ОшибкаТорговогоХранилища("Первичный ключ торгового журнала не подтверждён")
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
            raise ОшибкаТорговогоХранилища("Триггеры и представления в торговой базе не поддерживаются")

    @staticmethod
    def _проверить_схему(connection: sqlite3.Connection) -> None:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        required_tables = {
            "orders",
            "inventory_units",
            "reservations",
            "reservation_units",
            "audit_log",
            "delivery_attempts",
            "marketplace_events",
            "marketplace_order_snapshots",
            "supplier_inventory_imports",
            "supplier_inventory_import_units",
            "supplier_delivery_materials",
            "supplier_stock_receipts",
        }
        if not required_tables.issubset(tables):
            raise ОшибкаТорговогоХранилища(
                "Схема торгового хранилища неполная; автоматическое исправление запрещено"
            )
        reservation_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(reservations)")
        }
        if "unit_count" not in reservation_columns:
            raise ОшибкаТорговогоХранилища(
                "Схема резерва не содержит числа физических единиц"
            )
        event_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(marketplace_events)")
        }
        if not {"attempt_count", "claim_token", "lease_until", "available_at"}.issubset(
            event_columns
        ):
            raise ОшибкаТорговогоХранилища(
                "Схема inbox не содержит обязательные поля попытки, fencing или расписания"
            )
        import_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(supplier_inventory_imports)")
        }
        if not {"delivery_key_id", "delivery_hmac"}.issubset(import_columns):
            raise ОшибкаТорговогоХранилища(
                "Журнал поставок не содержит метаданные защищённого материала"
            )
        delivery_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(delivery_attempts)")
        }
        if "material_released" not in delivery_columns:
            raise ОшибкаТорговогоХранилища(
                "Попытка выдачи не содержит одноразовый gate защищённого содержимого"
            )
        if not {"external_provider", "external_reference"}.issubset(delivery_columns):
            raise ОшибкаТорговогоХранилища(
                "Попытка выдачи не содержит внешнюю ссылку адаптера"
            )
        if "steam_dispatch_claimed" not in delivery_columns:
            raise ОшибкаТорговогоХранилища("Попытка выдачи не содержит защиты отправки Steam")

    def _применить_миграции(self) -> None:
        with self._транзакция(запись=True) as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > _ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаТорговогоХранилища(
                    "Версия базы новее поддерживаемой; запуск остановлен без изменений"
                )
            if version < 1:
                schema_statements = (
                    """CREATE TABLE orders (
                        platform TEXT NOT NULL,
                        order_id TEXT NOT NULL,
                        product_id TEXT NOT NULL,
                        quantity INTEGER NOT NULL CHECK (quantity > 0),
                        state TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL UNIQUE,
                        PRIMARY KEY (platform, order_id)
                    )""",
                    """CREATE TABLE inventory_units (
                        unit_id TEXT PRIMARY KEY,
                        product_id TEXT NOT NULL,
                        state TEXT NOT NULL CHECK (state IN ('available', 'reserved', 'consumed', 'manual_review')),
                        reservation_id TEXT,
                        order_platform TEXT,
                        order_id TEXT,
                        FOREIGN KEY (reservation_id) REFERENCES reservations(reservation_id),
                        FOREIGN KEY (order_platform, order_id)
                            REFERENCES orders (platform, order_id)
                    )""",
                    """CREATE INDEX inventory_available_by_product
                        ON inventory_units(product_id, state, unit_id)""",
                    """CREATE TABLE reservations (
                        reservation_id TEXT PRIMARY KEY,
                        order_platform TEXT NOT NULL,
                        order_id TEXT NOT NULL,
                        product_id TEXT NOT NULL,
                        quantity INTEGER NOT NULL CHECK (quantity > 0),
                        state TEXT NOT NULL CHECK (state IN ('reserved', 'released', 'consumed', 'manual_review')),
                        FOREIGN KEY (order_platform, order_id)
                            REFERENCES orders (platform, order_id),
                        UNIQUE (order_platform, order_id)
                    )""",
                    """CREATE TABLE reservation_units (
                        reservation_id TEXT NOT NULL REFERENCES reservations(reservation_id),
                        unit_id TEXT NOT NULL REFERENCES inventory_units(unit_id),
                        ordinal INTEGER NOT NULL,
                        PRIMARY KEY (reservation_id, ordinal)
                    )""",
                    """CREATE INDEX reservation_units_by_unit
                        ON reservation_units(unit_id, reservation_id)""",
                    """CREATE TABLE audit_log (
                        audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_platform TEXT NOT NULL,
                        order_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        details_json TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                    )""",
                    """CREATE INDEX audit_by_order
                        ON audit_log(order_platform, order_id, audit_id)""",
                )
                for statement in schema_statements:
                    connection.execute(statement)
                connection.execute("PRAGMA user_version = 1")
                version = 1
            if version < 2:
                required_v1_tables = {
                    "orders",
                    "inventory_units",
                    "reservations",
                    "reservation_units",
                    "audit_log",
                }
                existing_tables = {
                    row["name"]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if not required_v1_tables.issubset(existing_tables):
                    raise ОшибкаТорговогоХранилища(
                        "Схема торгового хранилища неполная; автоматическое исправление запрещено"
                    )
                connection.execute(
                    """CREATE TABLE delivery_attempts (
                        delivery_id TEXT PRIMARY KEY,
                        order_platform TEXT NOT NULL,
                        order_id TEXT NOT NULL,
                        reservation_id TEXT NOT NULL REFERENCES reservations(reservation_id),
                        idempotency_key TEXT NOT NULL UNIQUE,
                        state TEXT NOT NULL CHECK (state IN (
                            'pending', 'sending', 'delivered', 'unknown', 'failed', 'manual_review'
                        )),
                        FOREIGN KEY (order_platform, order_id)
                            REFERENCES orders(platform, order_id),
                        UNIQUE(order_platform, order_id)
                    )"""
                )
                connection.execute(
                    "CREATE INDEX delivery_attempts_by_state ON delivery_attempts(state, delivery_id)"
                )
                connection.execute("PRAGMA user_version = 2")
                version = 2
            if version < 3:
                tables = {
                    row["name"]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if "delivery_attempts" not in tables:
                    raise ОшибкаТорговогоХранилища(
                        "Схема торгового хранилища неполная; inbox не будет добавлен автоматически"
                    )
                connection.execute(
                    """CREATE TABLE marketplace_events (
                        receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        source TEXT NOT NULL,
                        event_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL,
                        order_id TEXT NOT NULL,
                        state TEXT NOT NULL CHECK (state IN (
                            'pending', 'processing', 'processed', 'manual_review'
                        )),
                        attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
                        UNIQUE(source, event_id),
                        UNIQUE(source, idempotency_key)
                    )"""
                )
                connection.execute(
                    "CREATE INDEX marketplace_events_pending ON marketplace_events(state, receipt_id)"
                )
                connection.execute("PRAGMA user_version = 3")
                version = 3
            if version < 4:
                tables = {
                    row["name"]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if "marketplace_events" not in tables or "marketplace_order_snapshots" in tables:
                    raise ОшибкаТорговогоХранилища(
                        "Схема не готова к миграции снимков заказа; автоматическое исправление запрещено"
                    )
                connection.execute(
                    """CREATE TABLE marketplace_order_snapshots (
                        platform TEXT NOT NULL,
                        order_id TEXT NOT NULL,
                        product_id TEXT NOT NULL,
                        quantity INTEGER NOT NULL CHECK (quantity > 0),
                        state TEXT NOT NULL CHECK (state IN (
                            'new', 'awaiting_payment', 'paid', 'processing', 'reserved',
                            'sending', 'delivered', 'completed', 'cancelled', 'refunded',
                            'manual_review', 'delivery_uncertain'
                        )),
                        idempotency_key TEXT NOT NULL UNIQUE,
                        revision INTEGER NOT NULL CHECK (revision > 0),
                        PRIMARY KEY (platform, order_id)
                    )"""
                )
                connection.execute(
                    "CREATE INDEX marketplace_order_snapshots_by_state "
                    "ON marketplace_order_snapshots(state, platform, order_id)"
                )
                connection.execute("PRAGMA user_version = 4")
                version = 4
            if version < 5:
                tables = {
                    row["name"]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if "marketplace_events" not in tables:
                    raise ОшибкаТорговогоХранилища(
                        "Схема не готова к миграции lease inbox; автоматическое исправление запрещено"
                    )
                connection.execute("ALTER TABLE marketplace_events ADD COLUMN claim_token TEXT")
                connection.execute("ALTER TABLE marketplace_events ADD COLUMN lease_until REAL")
                # v4 claims не имеют владельца или срока и потому небезопасны для ACK.
                legacy_claims = connection.execute(
                    "SELECT source, event_id FROM marketplace_events WHERE state = 'processing'"
                ).fetchall()
                connection.execute(
                    "UPDATE marketplace_events SET state = 'pending' WHERE state = 'processing'"
                )
                connection.execute(
                    "CREATE UNIQUE INDEX marketplace_events_claim_token_unique "
                    "ON marketplace_events(claim_token) WHERE claim_token IS NOT NULL"
                )
                for row in legacy_claims:
                    self._аудит(
                        connection,
                        row["source"],
                        row["event_id"],
                        "marketplace_event_requeued_during_lease_upgrade",
                        {},
                    )
                connection.execute("PRAGMA user_version = 5")
                version = 5
            if version < 6:
                events_table = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'marketplace_events'"
                ).fetchone()
                if events_table is None:
                    raise ОшибкаТорговогоХранилища(
                        "Схема не готова к миграции расписания повторов inbox"
                    )
                connection.execute(
                    "ALTER TABLE marketplace_events ADD COLUMN available_at REAL NOT NULL DEFAULT 0"
                )
                connection.execute(
                    "CREATE INDEX marketplace_events_scheduled_pending "
                    "ON marketplace_events(source, state, available_at, receipt_id)"
                )
                connection.execute("PRAGMA user_version = 6")
                version = 6
            if version < 7:
                required = {"inventory_units", "audit_log"}
                tables = {
                    row["name"]
                    for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                }
                if not required.issubset(tables):
                    raise ОшибкаТорговогоХранилища(
                        "Схема не готова к созданию журнала импорта поставок"
                    )
                connection.execute(
                    """CREATE TABLE supplier_inventory_imports (
                        supplier_id TEXT NOT NULL,
                        supplier_order_id TEXT NOT NULL,
                        product_id TEXT NOT NULL,
                        quantity INTEGER NOT NULL CHECK (quantity > 0),
                        units_sha256 TEXT NOT NULL CHECK (length(units_sha256) = 64),
                        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                        PRIMARY KEY (supplier_id, supplier_order_id)
                    )"""
                )
                connection.execute(
                    """CREATE TABLE supplier_inventory_import_units (
                        supplier_id TEXT NOT NULL,
                        supplier_order_id TEXT NOT NULL,
                        unit_id TEXT NOT NULL UNIQUE,
                        PRIMARY KEY (supplier_id, supplier_order_id, unit_id),
                        FOREIGN KEY (supplier_id, supplier_order_id)
                            REFERENCES supplier_inventory_imports(supplier_id, supplier_order_id),
                        FOREIGN KEY (unit_id) REFERENCES inventory_units(unit_id)
                    )"""
                )
                connection.execute("PRAGMA user_version = 7")
                version = 7
            if version < 8:
                tables = {
                    row["name"]
                    for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                }
                if not {"inventory_units", "audit_log", "delivery_attempts"}.issubset(tables):
                    raise ОшибкаТорговогоХранилища("Схема не готова к созданию журнала поставок")
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS supplier_inventory_imports (
                        supplier_id TEXT NOT NULL,
                        supplier_order_id TEXT NOT NULL,
                        product_id TEXT NOT NULL,
                        quantity INTEGER NOT NULL CHECK (quantity > 0),
                        units_sha256 TEXT NOT NULL CHECK (length(units_sha256) = 64),
                        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                        delivery_key_id TEXT,
                        delivery_hmac BLOB,
                        PRIMARY KEY (supplier_id, supplier_order_id)
                    )"""
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS supplier_inventory_import_units (
                        supplier_id TEXT NOT NULL,
                        supplier_order_id TEXT NOT NULL,
                        unit_id TEXT NOT NULL UNIQUE,
                        PRIMARY KEY (supplier_id, supplier_order_id, unit_id),
                        FOREIGN KEY (supplier_id, supplier_order_id)
                            REFERENCES supplier_inventory_imports(supplier_id, supplier_order_id),
                        FOREIGN KEY (unit_id) REFERENCES inventory_units(unit_id)
                    )"""
                )
                columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(supplier_inventory_imports)")
                }
                if not {"supplier_id", "supplier_order_id", "product_id", "quantity"}.issubset(columns):
                    raise ОшибкаТорговогоХранилища(
                        "Журнал поставок неполон; защищённая миграция остановлена"
                    )
                if "delivery_key_id" not in columns:
                    connection.execute(
                        "ALTER TABLE supplier_inventory_imports ADD COLUMN delivery_key_id TEXT"
                    )
                if "delivery_hmac" not in columns:
                    connection.execute(
                        "ALTER TABLE supplier_inventory_imports ADD COLUMN delivery_hmac BLOB"
                    )
                connection.execute(
                    """CREATE TABLE supplier_delivery_materials (
                        unit_id TEXT PRIMARY KEY,
                        ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
                        key_id TEXT NOT NULL,
                        nonce BLOB NOT NULL CHECK (length(nonce) = 12),
                        ciphertext BLOB NOT NULL CHECK (length(ciphertext) >= 16),
                        FOREIGN KEY (unit_id)
                            REFERENCES supplier_inventory_import_units(unit_id) ON DELETE CASCADE
                    )"""
                )
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS supplier_delivery_nonce_unique "
                    "ON supplier_delivery_materials(key_id, nonce)"
                )
                delivery_columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(delivery_attempts)")
                }
                if "material_released" not in delivery_columns:
                    connection.execute(
                        """ALTER TABLE delivery_attempts ADD COLUMN material_released INTEGER
                           NOT NULL DEFAULT 0 CHECK (material_released IN (0, 1))"""
                    )
                connection.execute("PRAGMA user_version = 8")
                version = 8
            if version < 9:
                required = {"inventory_units", "audit_log"}
                tables = {
                    row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                }
                if not required.issubset(tables):
                    raise ОшибкаТорговогоХранилища("Схема не готова к созданию журнала поступлений склада")
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS supplier_stock_receipts (
                        receipt_key TEXT PRIMARY KEY,
                        product_id TEXT NOT NULL,
                        unit_count INTEGER NOT NULL CHECK (unit_count > 0),
                        unit_ids_sha256 TEXT NOT NULL CHECK (length(unit_ids_sha256) = 64),
                        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                    )"""
                )
                connection.execute("PRAGMA user_version = 9")
                version = 9
            if version < 10:
                reservation_columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(reservations)")
                }
                if "unit_count" not in reservation_columns:
                    connection.execute(
                        """ALTER TABLE reservations ADD COLUMN unit_count INTEGER
                           NOT NULL DEFAULT 0 CHECK (unit_count >= 0)"""
                    )
                # Значение 0 было допустимым только как временный default при
                # добавлении столбца; реальные резервы всегда имеют quantity > 0.
                connection.execute(
                    "UPDATE reservations SET unit_count = quantity WHERE unit_count = 0"
                )
                connection.execute("PRAGMA user_version = 10")
                version = 10
            if version < 11:
                tables = {
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if "delivery_attempts" not in tables:
                    raise ОшибкаТорговогоХранилища(
                        "Схема не готова к добавлению внешних ссылок выдачи"
                    )
                delivery_columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(delivery_attempts)")
                }
                if "external_provider" not in delivery_columns:
                    connection.execute(
                        "ALTER TABLE delivery_attempts ADD COLUMN external_provider TEXT NOT NULL DEFAULT ''"
                    )
                if "external_reference" not in delivery_columns:
                    connection.execute(
                        "ALTER TABLE delivery_attempts ADD COLUMN external_reference TEXT NOT NULL DEFAULT ''"
                    )
                connection.execute(
                    """CREATE UNIQUE INDEX IF NOT EXISTS delivery_external_reference_unique
                       ON delivery_attempts(external_provider, external_reference)
                       WHERE external_provider <> '' AND external_reference <> ''"""
                )
                connection.execute("PRAGMA user_version = 11")
                version = 11
            if version < 12:
                columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(delivery_attempts)")
                }
                if not {"material_released", "external_provider", "external_reference"}.issubset(columns):
                    raise ОшибкаТорговогоХранилища("Схема не готова к защите отправки Steam")
                if "steam_dispatch_claimed" not in columns:
                    connection.execute(
                        """ALTER TABLE delivery_attempts ADD COLUMN steam_dispatch_claimed INTEGER
                           NOT NULL DEFAULT 0 CHECK (steam_dispatch_claimed IN (0, 1))"""
                    )
                # Старые попытки могли уже вызвать внешний транспорт.
                connection.execute("UPDATE delivery_attempts SET steam_dispatch_claimed = 1")
                connection.execute("PRAGMA user_version = 12")
                version = 12
            if version == _ВЕРСИЯ_СХЕМЫ:
                self._проверить_схему(connection)
        self._schema_ready = True

    @staticmethod
    def _аудит(
        connection: sqlite3.Connection,
        platform: str,
        order_id: str,
        action: str,
        details: dict[str, object],
    ) -> None:
        connection.execute(
            "INSERT INTO audit_log(order_platform, order_id, action, details_json) VALUES (?, ?, ?, ?)",
            (platform, order_id, action, json.dumps(details, ensure_ascii=False, sort_keys=True)),
        )

    def версия_схемы(self) -> int:
        with self._транзакция() as connection:
            return int(connection.execute("PRAGMA user_version").fetchone()[0])

    def добавить_единицы(self, товар_id: str, единицы: Iterable[str]) -> None:
        product_id = _идентификатор(товар_id, "Идентификатор товара")
        if isinstance(единицы, (str, bytes)):
            raise ValueError("Единицы склада должны быть отдельными идентификаторами")
        try:
            iterator = iter(единицы)
        except TypeError:
            raise ValueError("Единицы склада должны быть итерируемыми") from None
        collected_units: list[str] = []
        for unit in iterator:
            if len(collected_units) >= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
                raise ValueError("Превышен лимит 10 000 единиц на одну операцию")
            collected_units.append(_идентификатор(unit, "Идентификатор единицы"))
        unit_ids = tuple(collected_units)
        if not unit_ids:
            raise ValueError("Нужно передать хотя бы одну складскую единицу")
        if len(unit_ids) != len(set(unit_ids)):
            raise КонфликтРезервирования("В запросе повторяется идентификатор складской единицы")
        with self._транзакция(запись=True) as connection:
            try:
                connection.executemany(
                    "INSERT INTO inventory_units(unit_id, product_id, state) VALUES (?, ?, 'available')",
                    ((unit_id, product_id) for unit_id in unit_ids),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования(
                    "Складская единица уже зарегистрирована; вставка отменена целиком"
                ) from exc
            self._аудит(
                connection,
                "inventory",
                product_id,
                "inventory_units_added",
                {"quantity": len(unit_ids)},
            )

    def предпросмотреть_сверку_единиц(self, единицы_по_товарам: Mapping[str, str]):
        """Вернуть отчёт и точный список новых единиц из одной транзакции чтения."""
        pairs = проверить_карту_единиц(единицы_по_товарам)
        with self._транзакция(запись=False) as connection:
            new, available, blocked = сверить_строки_единиц(connection, pairs)
        return ОтчётСверкиЕдиниц(len(new), available, blocked, False), tuple(sorted(new))

    def сверить_единицы_товаров(
        self, единицы_по_товарам: Mapping[str, str], *, применить: bool = False,
        ожидаемые_новые: tuple | None = None,
    ) -> ОтчётСверкиЕдиниц:
        """Сверить явную карту unit ID → товар и при opt-in добавить отсутствующие единицы.

        Существующие состояния не меняются. Конфликт товара отменяет всю операцию.
        Предпросмотр не резервирует единицы и не гарантирует результат будущей записи.
        """
        if type(применить) is not bool:
            raise ValueError("Нужен явный режим сверки")
        pairs = проверить_карту_единиц(единицы_по_товарам)
        with self._транзакция(запись=применить) as connection:
            new, available, blocked = сверить_строки_единиц(connection, pairs)
            if ожидаемые_новые is not None and tuple(sorted(new)) != ожидаемые_новые:
                raise КонфликтРезервирования("Состав новых единиц изменился; повторите предпросмотр")
            if применить and new:
                connection.executemany(
                    "INSERT INTO inventory_units(unit_id, product_id, state) VALUES (?, ?, 'available')", new,
                )
                self._аудит(connection, "inventory", "stock-reconciliation", "inventory_units_reconciled",
                            {"quantity": len(new), "products": len({product for _, product in new})})
        return ОтчётСверкиЕдиниц(len(new), available, blocked, применить)

    def зачислить_поступление(
        self,
        ключ_поступления: str,
        товар_id: str,
        единицы: Iterable[str],
    ) -> bool:
        """Атомарно применить складское поступление с долговечной идемпотентностью.

        Возвращает True для нового поступления и False для точного повтора.
        В receipt сохраняется digest идентификаторов, а не их второй список.
        """
        receipt_key = _идентификатор(ключ_поступления, "Ключ поступления", maximum=256)
        product_id = _идентификатор(товар_id, "Идентификатор товара")
        if isinstance(единицы, (str, bytes)):
            raise ValueError("Единицы поступления должны быть отдельными идентификаторами")
        try:
            iterator = iter(единицы)
        except TypeError:
            raise ValueError("Единицы поступления должны быть итерируемыми") from None
        collected: list[str] = []
        for unit in iterator:
            if len(collected) >= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
                raise ValueError("Превышен лимит 10 000 единиц на одно поступление")
            collected.append(_идентификатор(unit, "Идентификатор складской единицы"))
        if not collected:
            raise ValueError("Нужно передать хотя бы одну единицу поступления")
        if len(collected) != len(set(collected)):
            raise КонфликтРезервирования(
                "В поступлении повторяется идентификатор складской единицы"
            )
        unit_ids = tuple(collected)
        canonical = json.dumps(
            sorted(unit_ids), ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")
        digest = hashlib.sha256(canonical).hexdigest()

        with self._транзакция(запись=True) as connection:
            previous = connection.execute(
                """SELECT product_id, unit_count, unit_ids_sha256
                   FROM supplier_stock_receipts WHERE receipt_key = ?""",
                (receipt_key,),
            ).fetchone()
            if previous is not None:
                if (
                    previous["product_id"] == product_id
                    and previous["unit_count"] == len(unit_ids)
                    and previous["unit_ids_sha256"] == digest
                ):
                    return False
                raise КонфликтРезервирования(
                    "Ключ поступления уже связан с другими складскими единицами"
                )

            connection.execute(
                """INSERT INTO supplier_stock_receipts
                   (receipt_key, product_id, unit_count, unit_ids_sha256)
                   VALUES (?, ?, ?, ?)""",
                (receipt_key, product_id, len(unit_ids), digest),
            )
            try:
                connection.executemany(
                    "INSERT INTO inventory_units(unit_id, product_id, state) "
                    "VALUES (?, ?, 'available')",
                    ((unit_id, product_id) for unit_id in unit_ids),
                )
            except sqlite3.IntegrityError:
                raise КонфликтРезервирования(
                    "Складская единица уже зарегистрирована; поступление отменено целиком"
                ) from None
            self._аудит(
                connection,
                "supplier",
                receipt_key,
                "supplier_stock_received",
                {"product_id": product_id, "quantity": len(unit_ids)},
            )
        return True


    def импортировать_поставку(
        self,
        поставщик_id: str,
        заказ_поставщика_id: str,
        товар_id: str,
        единицы: Iterable[str],
    ) -> bool:
        """Отклонить открытый импорт поставщика, который может содержать секреты."""
        raise ValueError(
            "Импорт цифровых данных поставщика разрешён только через зашифрованное хранилище"
        )

    def _импортировать_legacy_поставку(
        self,
        поставщик_id: str,
        заказ_поставщика_id: str,
        товар_id: str,
        единицы: Iterable[str],
    ) -> bool:
        """Вспомогательный путь только для тестирования миграции legacy-строк."""
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        product_id = _идентификатор(товар_id, "Идентификатор товара")
        if supplier_id.casefold() == MANUAL_STOCK_SOURCE.casefold():
            raise ValueError("Источник ручного импорта зарезервирован")
        if isinstance(единицы, (str, bytes)):
            raise ValueError("Единицы поставки должны быть отдельными идентификаторами")
        try:
            iterator = iter(единицы)
        except TypeError:
            raise ValueError("Единицы поставки должны быть итерируемыми") from None
        collected: list[str] = []
        for unit in iterator:
            if len(collected) >= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
                raise ValueError("Превышен лимит 10 000 единиц на одну поставку")
            collected.append(_идентификатор(unit, "Идентификатор единицы"))
        unit_ids = tuple(collected)
        if not unit_ids:
            raise ValueError("Поставка должна содержать хотя бы одну складскую единицу")
        if len(unit_ids) != len(set(unit_ids)):
            raise КонфликтРезервирования("В поставке повторяется идентификатор складской единицы")
        digest = _хеш_единиц(unit_ids)
        with self._транзакция(запись=True) as connection:
            existing = connection.execute(
                """SELECT product_id, quantity, units_sha256 FROM supplier_inventory_imports
                   WHERE supplier_id = ? AND supplier_order_id = ?""",
                (supplier_id, supplier_order_id),
            ).fetchone()
            if existing is not None:
                if (
                    existing["product_id"] == product_id
                    and existing["quantity"] == len(unit_ids)
                    and existing["units_sha256"] == digest
                ):
                    return False
                raise КонфликтРезервирования(
                    "Заказ поставщика уже связан с другой складской поставкой"
                )
            try:
                connection.executemany(
                    "INSERT INTO inventory_units(unit_id, product_id, state) VALUES (?, ?, 'available')",
                    ((unit_id, product_id) for unit_id in unit_ids),
                )
                connection.execute(
                    """INSERT INTO supplier_inventory_imports(
                           supplier_id, supplier_order_id, product_id, quantity, units_sha256
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (supplier_id, supplier_order_id, product_id, len(unit_ids), digest),
                )
                connection.executemany(
                    """INSERT INTO supplier_inventory_import_units(
                           supplier_id, supplier_order_id, unit_id
                       ) VALUES (?, ?, ?)""",
                    ((supplier_id, supplier_order_id, unit_id) for unit_id in unit_ids),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования(
                    "Складская единица уже зарегистрирована; поставка не импортирована"
                ) from exc
            self._аудит(
                connection,
                supplier_id,
                supplier_order_id,
                "supplier_delivery_imported",
                {"product_id": product_id, "quantity": len(unit_ids)},
            )
            return True

    def импортировать_зашифрованную_поставку(
        self, поставщик_id, заказ_поставщика_id, товар_id, ключ_id, material_hmac,
        шифрованные_единицы, *, _проверить_уникальность=None,
    ) -> bool:
        """Публичный путь поставщика не может использовать зарезервированный источник."""
        if isinstance(поставщик_id, str) and поставщик_id.strip().casefold() == MANUAL_STOCK_SOURCE.casefold():
            raise ValueError("Источник ручного импорта зарезервирован")
        return self._импортировать_зашифрованную_поставку(
            поставщик_id, заказ_поставщика_id, товар_id, ключ_id, material_hmac,
            шифрованные_единицы, проверить_уникальность=_проверить_уникальность,
        )

    def _импортировать_зашифрованную_поставку(
        self, поставщик_id, заказ_поставщика_id, товар_id, ключ_id, material_hmac,
        шифрованные_единицы, *, manual=False, проверить_уникальность=None,
    ) -> bool:
        """Атомарно добавить непрозрачные ID и AES-GCM данные партии."""
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        product_id = _идентификатор(товар_id, "Идентификатор товара")
        safe_key_id = _идентификатор(ключ_id, "Версия ключа", maximum=128)
        if (supplier_id.casefold() == MANUAL_STOCK_SOURCE.casefold()) != (manual is True):
            raise ValueError("Источник импорта задан некорректно")
        if not isinstance(material_hmac, bytes) or len(material_hmac) != 32:
            raise ValueError("HMAC защищённой поставки должен содержать 32 байта")
        if isinstance(шифрованные_единицы, (str, bytes)):
            raise ValueError("Шифрованные единицы должны быть отдельными записями")
        try:
            iterator = iter(шифрованные_единицы)
        except TypeError:
            raise ValueError("Шифрованные единицы должны быть итерируемыми") from None
        records: list[tuple[str, bytes, bytes]] = []
        total_bytes = 0
        for item in iterator:
            if len(records) >= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
                raise ValueError("Превышен лимит 10 000 единиц на одну поставку")
            if not isinstance(item, tuple) or len(item) != 3:
                raise ValueError("Шифрованная единица имеет неверную форму")
            unit_id, nonce, ciphertext = item
            safe_unit_id = _идентификатор(unit_id, "Непрозрачный ID складской единицы")
            if not isinstance(nonce, bytes) or len(nonce) != 12:
                raise ValueError("Nonce AES-GCM должен содержать 12 байт")
            if not isinstance(ciphertext, bytes) or not 16 <= len(ciphertext) <= 2 * 1024 * 1024:
                raise ValueError("Шифротекст AES-GCM имеет недопустимый размер")
            total_bytes += len(ciphertext)
            if total_bytes > 2 * 1024 * 1024:
                raise ValueError("Защищённая поставка превышает лимит 2 МиБ")
            records.append((safe_unit_id, nonce, ciphertext))
        if not records:
            raise ValueError("Защищённая поставка должна содержать хотя бы одну единицу")
        unit_ids = tuple(row[0] for row in records)
        if len(unit_ids) != len(set(unit_ids)):
            raise КонфликтРезервирования("В поставке повторяется непрозрачный ID единицы")
        unit_digest = _хеш_единиц(unit_ids)

        with self._транзакция(запись=True) as connection:
            existing = connection.execute(
                """SELECT product_id, quantity, delivery_key_id, delivery_hmac
                   FROM supplier_inventory_imports
                   WHERE supplier_id = ? AND supplier_order_id = ?""",
                (supplier_id, supplier_order_id),
            ).fetchone()
            if existing is not None:
                if manual and not connection.execute(
                    "SELECT 1 FROM audit_log WHERE order_platform = ? AND order_id = ? "
                    "AND action = 'manual_stock_imported' LIMIT 1", (supplier_id, supplier_order_id),
                ).fetchone():
                    raise КонфликтРезервирования("Источник партии не подтверждён")
                if (
                    existing["product_id"] == product_id
                    and existing["quantity"] == len(records)
                    and existing["delivery_key_id"] == safe_key_id
                    and existing["delivery_hmac"] is not None
                    and hmac.compare_digest(bytes(existing["delivery_hmac"]), material_hmac)
                ):
                    return False
                raise КонфликтРезервирования(
                    "Заказ поставщика уже связан с другой складской поставкой"
                )
            # Проверка и вставка сериализованы одной транзакцией BEGIN IMMEDIATE.
            if проверить_уникальность is not None:
                проверить_уникальность(connection, manual is True)
            elif manual or connection.execute(
                "SELECT 1 FROM supplier_inventory_imports WHERE supplier_id = ? LIMIT 1",
                (MANUAL_STOCK_SOURCE,),
            ).fetchone():
                raise КонфликтРезервирования("Нужна проверка уникальности ручного склада")
            try:
                connection.executemany(
                    "INSERT INTO inventory_units(unit_id, product_id, state) VALUES (?, ?, 'available')",
                    ((unit_id, product_id) for unit_id in unit_ids),
                )
                connection.execute(
                    """INSERT INTO supplier_inventory_imports(
                           supplier_id, supplier_order_id, product_id, quantity, units_sha256,
                           delivery_key_id, delivery_hmac
                       ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        supplier_id, supplier_order_id, product_id, len(records), unit_digest,
                        safe_key_id, material_hmac,
                    ),
                )
                connection.executemany(
                    """INSERT INTO supplier_inventory_import_units(
                           supplier_id, supplier_order_id, unit_id
                       ) VALUES (?, ?, ?)""",
                    ((supplier_id, supplier_order_id, unit_id) for unit_id in unit_ids),
                )
                connection.executemany(
                    """INSERT INTO supplier_delivery_materials(
                           unit_id, ordinal, key_id, nonce, ciphertext
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (
                        (unit_id, ordinal, safe_key_id, nonce, ciphertext)
                        for ordinal, (unit_id, nonce, ciphertext) in enumerate(records)
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования(
                    "Защищённая поставка пересекается с существующей единицей; транзакция отменена"
                ) from exc
            self._аудит(
                connection,
                supplier_id,
                supplier_order_id,
                "manual_stock_imported" if manual else "supplier_delivery_material_imported",
                {"product_id": product_id, "quantity": len(records)},
            )
            return True

    def _это_ручная_партия(self, batch_id):
        with self._транзакция() as connection:
            return connection.execute(
                "SELECT 1 FROM audit_log WHERE order_platform = ? AND order_id = ? "
                "AND action = 'manual_stock_imported' LIMIT 1", (MANUAL_STOCK_SOURCE, batch_id),
            ).fetchone() is not None

    def получить_метаданные_защищённой_поставки(
        self, поставщик_id: str, заказ_поставщика_id: str,
    ) -> МетаданныеЗащищённойПоставки | None:
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        with self._транзакция() as connection:
            row = connection.execute(
                """SELECT product_id, quantity, delivery_key_id, delivery_hmac
                   FROM supplier_inventory_imports
                   WHERE supplier_id = ? AND supplier_order_id = ?""",
                (supplier_id, supplier_order_id),
            ).fetchone()
        if row is None:
            return None
        return МетаданныеЗащищённойПоставки(
            row["product_id"], row["quantity"], row["delivery_key_id"],
            bytes(row["delivery_hmac"]) if row["delivery_hmac"] is not None else None,
        )

    def версии_ключей_защищённых_поставок(self) -> tuple[str, ...]:
        """Вернуть только ID версий, на которые ссылаются receipt или ciphertext."""
        with self._транзакция() as connection:
            rows = connection.execute(
                """SELECT key_id AS key_id FROM supplier_delivery_materials
                   UNION
                   SELECT delivery_key_id AS key_id FROM supplier_inventory_imports
                   WHERE delivery_key_id IS NOT NULL
                   ORDER BY key_id""",
            ).fetchall()
        return tuple(row["key_id"] for row in rows)

    def защищённые_поставки_для_проверки(self) -> tuple[tuple[str, str], ...]:
        """Вернуть внутренние ссылки партий для read-only проверки ciphertext."""
        with self._транзакция() as connection:
            rows = connection.execute(
                """SELECT supplier_id, supplier_order_id FROM supplier_inventory_imports
                   WHERE delivery_key_id IS NOT NULL AND delivery_hmac IS NOT NULL
                   ORDER BY supplier_id, supplier_order_id""",
            ).fetchall()
        return tuple((row["supplier_id"], row["supplier_order_id"]) for row in rows)

    def количество_незашифрованных_поставок(self) -> int:
        """Посчитать legacy receipts без раскрытия их идентификаторов."""
        with self._транзакция() as connection:
            row = connection.execute(
                """SELECT COUNT(*) AS count FROM supplier_inventory_imports
                   WHERE delivery_key_id IS NULL OR delivery_hmac IS NULL""",
            ).fetchone()
        return int(row["count"])

    def записать_аудит_доступа_к_материалу(
        self, резерв_id: str, actor: str, *, разрешён: bool,
    ) -> None:
        safe_reserve_id = _идентификатор(резерв_id, "Идентификатор резерва")
        if not isinstance(actor, str) or not _ИДЕНТИФИКАТОР_АУДИТОРА.fullmatch(actor):
            raise ValueError("Субъект чтения должен быть безопасным ID адаптера")
        safe_actor = actor
        action = "supplier_delivery_access_allowed" if разрешён else "supplier_delivery_access_denied"
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                "SELECT order_platform, order_id, quantity FROM reservations WHERE reservation_id = ?",
                (safe_reserve_id,),
            ).fetchone()
            if row is None:
                raise ОшибкаТорговогоХранилища("Резерв для аудита защищённой поставки не найден")
            self._аудит(
                connection, row["order_platform"], row["order_id"], action,
                {"actor": safe_actor, "quantity": row["quantity"]},
            )

    def завершить_одноразовое_раскрытие_материала(
        self, резерв_id: str, actor: str,
    ) -> bool:
        """Разрешить одному caller вернуть материал для данного delivery intent."""
        safe_reserve_id = _идентификатор(резерв_id, "Идентификатор резерва")
        if not isinstance(actor, str) or not _ИДЕНТИФИКАТОР_АУДИТОРА.fullmatch(actor):
            raise ValueError("Субъект чтения должен быть безопасным ID адаптера")
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                """SELECT r.order_platform, r.order_id, r.quantity
                   FROM reservations r
                   JOIN orders o ON o.platform = r.order_platform AND o.order_id = r.order_id
                   JOIN delivery_attempts d ON d.reservation_id = r.reservation_id
                   WHERE r.reservation_id = ? AND r.state = 'reserved'
                     AND o.state = 'reserved' AND d.state = 'sending'
                     AND d.material_released = 0""",
                (safe_reserve_id,),
            ).fetchone()
            if row is None:
                return False
            update = connection.execute(
                """UPDATE delivery_attempts SET material_released = 1
                   WHERE reservation_id = ? AND state = 'sending' AND material_released = 0""",
                (safe_reserve_id,),
            )
            if update.rowcount != 1:
                return False
            self._аудит(
                connection, row["order_platform"], row["order_id"],
                "supplier_delivery_access_allowed",
                {"actor": actor, "quantity": row["quantity"]},
            )
            return True

    def получить_зашифрованный_материал_для_выдачи(
        self, резерв_id: str,
    ) -> tuple[МатериалПоставкиШифротекст, ...]:
        safe_reserve_id = _идентификатор(резерв_id, "Идентификатор резерва")
        with self._транзакция() as connection:
            reserve = connection.execute(
                """SELECT r.order_platform, r.order_id, r.quantity, r.unit_count
                   FROM reservations r
                   JOIN orders o ON o.platform = r.order_platform AND o.order_id = r.order_id
                   JOIN delivery_attempts d ON d.reservation_id = r.reservation_id
                   WHERE r.reservation_id = ? AND r.state = 'reserved'
                     AND o.state = 'reserved' AND d.state = 'sending'
                     AND d.material_released = 0""",
                (safe_reserve_id,),
            ).fetchone()
            if reserve is None:
                raise ОшибкаТорговогоХранилища(
                    "Защищённое содержимое доступно только для активной попытки выдачи"
                )
            rows = connection.execute(
                """SELECT receipt.supplier_id, receipt.supplier_order_id, receipt.product_id,
                          units.unit_id, material.key_id, material.nonce, material.ciphertext,
                          units.ordinal
                   FROM reservation_units units
                   JOIN inventory_units inventory ON inventory.unit_id = units.unit_id
                   JOIN supplier_inventory_import_units link ON link.unit_id = units.unit_id
                   JOIN supplier_inventory_imports receipt
                     ON receipt.supplier_id = link.supplier_id
                    AND receipt.supplier_order_id = link.supplier_order_id
                   JOIN supplier_delivery_materials material ON material.unit_id = units.unit_id
                   JOIN delivery_attempts attempt ON attempt.reservation_id = units.reservation_id
                   WHERE units.reservation_id = ? AND inventory.state = 'reserved'
                     AND attempt.state = 'sending' AND attempt.material_released = 0
                   ORDER BY units.ordinal""",
                (safe_reserve_id,),
            ).fetchall()
        if len(rows) != reserve["unit_count"]:
            raise ОшибкаТорговогоХранилища(
                "Состав или целостность защищённого материала выдачи не подтверждены"
            )
        return tuple(
            МатериалПоставкиШифротекст(
                row["supplier_id"], row["supplier_order_id"], row["product_id"],
                row["unit_id"], row["key_id"], bytes(row["nonce"]), bytes(row["ciphertext"]),
            )
            for row in rows
        )

    def контекст_резерва_материала(self, резерв_id: str) -> КонтекстРезерваМатериала | None:
        safe_reserve_id = _идентификатор(резерв_id, "Идентификатор резерва")
        with self._транзакция() as connection:
            row = connection.execute(
                """SELECT r.order_platform, r.order_id, r.quantity,
                          CASE WHEN r.state = 'reserved' AND o.state = 'reserved'
                                    AND d.state = 'sending' AND d.material_released = 0
                               THEN 1 ELSE 0 END AS active
                   FROM reservations r
                   JOIN orders o ON o.platform = r.order_platform AND o.order_id = r.order_id
                   LEFT JOIN delivery_attempts d ON d.reservation_id = r.reservation_id
                   WHERE r.reservation_id = ?""",
                (safe_reserve_id,),
            ).fetchone()
        if row is None:
            return None
        return КонтекстРезерваМатериала(
            row["order_platform"], row["order_id"], row["quantity"], bool(row["active"]),
        )

    def получить_зашифрованные_единицы_поставки(
        self, поставщик_id: str, заказ_поставщика_id: str,
    ) -> tuple[МатериалПоставкиШифротекст, ...]:
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        with self._транзакция() as connection:
            rows = connection.execute(
                """SELECT receipt.supplier_id, receipt.supplier_order_id, receipt.product_id,
                          material.unit_id, material.key_id, material.nonce, material.ciphertext
                   FROM supplier_inventory_imports receipt
                   JOIN supplier_inventory_import_units link
                     ON link.supplier_id = receipt.supplier_id
                    AND link.supplier_order_id = receipt.supplier_order_id
                   JOIN supplier_delivery_materials material ON material.unit_id = link.unit_id
                   WHERE receipt.supplier_id = ? AND receipt.supplier_order_id = ?
                   ORDER BY material.ordinal""",
                (supplier_id, supplier_order_id),
            ).fetchall()
            receipt = connection.execute(
                """SELECT quantity FROM supplier_inventory_imports
                   WHERE supplier_id = ? AND supplier_order_id = ?""",
                (supplier_id, supplier_order_id),
            ).fetchone()
        if receipt is None:
            return ()
        if len(rows) != receipt["quantity"]:
            raise ОшибкаТорговогоХранилища("Состав защищённой поставки не прошёл проверку целостности")
        return tuple(
            МатериалПоставкиШифротекст(
                row["supplier_id"], row["supplier_order_id"], row["product_id"],
                row["unit_id"], row["key_id"], bytes(row["nonce"]), bytes(row["ciphertext"]),
            )
            for row in rows
        )

    def ротировать_ключ_поставки(
        self,
        поставщик_id: str,
        заказ_поставщика_id: str,
        старый_ключ_id: str,
        новый_ключ_id: str,
        новый_hmac: bytes,
        шифрованные_единицы: Iterable[tuple[str, bytes, bytes]],
    ) -> None:
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        old_key_id = _идентификатор(старый_ключ_id, "Старая версия ключа", maximum=128)
        new_key_id = _идентификатор(новый_ключ_id, "Новая версия ключа", maximum=128)
        if old_key_id == new_key_id or not isinstance(новый_hmac, bytes) or len(новый_hmac) != 32:
            raise ValueError("Ротация требует новую версию ключа и HMAC длиной 32 байта")
        records = tuple(шифрованные_единицы)
        if not records or any(
            not isinstance(row, tuple) or len(row) != 3
            or not isinstance(row[0], str) or not isinstance(row[1], bytes) or len(row[1]) != 12
            or not isinstance(row[2], bytes) or len(row[2]) < 16
            for row in records
        ):
            raise ValueError("Данные ротации защищённой поставки имеют неверный формат")
        with self._транзакция(запись=True) as connection:
            receipt = connection.execute(
                """SELECT product_id, quantity, delivery_key_id FROM supplier_inventory_imports
                   WHERE supplier_id = ? AND supplier_order_id = ?""",
                (supplier_id, supplier_order_id),
            ).fetchone()
            if receipt is None or receipt["delivery_key_id"] != old_key_id:
                raise КонфликтРезервирования("Версия ключа поставки изменилась; ротация остановлена")
            old_units = connection.execute(
                """SELECT material.unit_id FROM supplier_delivery_materials material
                   JOIN supplier_inventory_import_units link ON link.unit_id = material.unit_id
                   WHERE link.supplier_id = ? AND link.supplier_order_id = ?
                   ORDER BY material.unit_id""",
                (supplier_id, supplier_order_id),
            ).fetchall()
            new_unit_ids = sorted(_идентификатор(row[0], "Непрозрачный ID единицы") for row in records)
            if (
                len(records) != receipt["quantity"]
                or [row["unit_id"] for row in old_units] != new_unit_ids
            ):
                raise КонфликтРезервирования("Состав партии изменился во время ротации ключа")
            connection.executemany(
                """UPDATE supplier_delivery_materials
                   SET key_id = ?, nonce = ?, ciphertext = ? WHERE unit_id = ?""",
                ((new_key_id, nonce, ciphertext, unit_id) for unit_id, nonce, ciphertext in records),
            )
            connection.execute(
                """UPDATE supplier_inventory_imports SET delivery_key_id = ?, delivery_hmac = ?
                   WHERE supplier_id = ? AND supplier_order_id = ?""",
                (new_key_id, новый_hmac, supplier_id, supplier_order_id),
            )
            self._аудит(
                connection, supplier_id, supplier_order_id, "supplier_delivery_key_rotated",
                {"quantity": receipt["quantity"], "from_key_id": old_key_id, "to_key_id": new_key_id},
            )

    def свободные_единицы(self, товар_id: str) -> tuple[str, ...]:
        product_id = _идентификатор(товар_id, "Идентификатор товара")
        with self._транзакция() as connection:
            rows = connection.execute(
                "SELECT unit_id FROM inventory_units WHERE product_id = ? AND state = 'available' ORDER BY unit_id",
                (product_id,),
            ).fetchall()
        return tuple(row["unit_id"] for row in rows)

    def получить_заказ(self, площадка: str, заказ_id: str) -> Заказ | None:
        safe_platform = _идентификатор(площадка, "Площадка")
        safe_order_id = _идентификатор(заказ_id, "Идентификатор заказа")
        with self._транзакция() as connection:
            row = connection.execute(
                "SELECT * FROM orders WHERE platform = ? AND order_id = ?",
                (safe_platform, safe_order_id),
            ).fetchone()
            if row is None:
                return None
            try:
                state = СостояниеЗаказа(row["state"])
            except ValueError as exc:
                raise ОшибкаТорговогоХранилища("Сохранено неизвестное состояние заказа") from exc
            return Заказ(
                row["platform"],
                row["order_id"],
                row["product_id"],
                row["quantity"],
                state,
                row["idempotency_key"],
            )

    def получить_снимок_заказа(self, площадка: str, заказ_id: str) -> СнимокЗаказа | None:
        """Возвращает внешний снимок; operational orders и склад не затрагиваются."""
        safe_platform = _идентификатор(площадка, "Площадка")
        safe_order_id = _идентификатор(заказ_id, "Идентификатор заказа")
        with self._транзакция() as connection:
            row = connection.execute(
                "SELECT * FROM marketplace_order_snapshots WHERE platform = ? AND order_id = ?",
                (safe_platform, safe_order_id),
            ).fetchone()
        if row is None:
            return None
        try:
            order = Заказ(
                row["platform"], row["order_id"], row["product_id"], row["quantity"],
                СостояниеЗаказа(row["state"]), row["idempotency_key"],
            )
            return СнимокЗаказа(order, row["revision"])
        except (ValueError, TypeError) as exc:
            raise ОшибкаТорговогоХранилища("Сохранён некорректный снимок заказа") from exc

    def сохранить_снимок_заказа(
        self, заказ: Заказ, *, ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие | None = None,
    ) -> bool:
        """CAS-сохраняет внешний снимок; опционально fencing-guarded текущим claim."""
        if not isinstance(заказ, Заказ):
            raise ValueError("Требуется нормализованный заказ")
        for value, label, maximum in (
            (заказ.площадка, "Площадка заказа", 256),
            (заказ.идентификатор, "Идентификатор заказа", 256),
            (заказ.товар_id, "Идентификатор товара", 256),
            (заказ.ключ_идемпотентности, "Ключ идемпотентности", 512),
        ):
            _идентификатор(value, label, maximum=maximum)
        if ожидаемая_ревизия is not None and (
            isinstance(ожидаемая_ревизия, bool)
            or not isinstance(ожидаемая_ревизия, int)
            or ожидаемая_ревизия < 1
        ):
            raise ValueError("Ожидаемая ревизия должна быть положительным целым числом или None")
        if требуемый_claim is not None and (
            not isinstance(требуемый_claim, ТорговоеСобытие)
            or not требуемый_claim.claim_token
            or требуемый_claim.источник != заказ.площадка
            or требуемый_claim.заказ_id != заказ.идентификатор
        ):
            raise ValueError("Claim должен принадлежать снимку заказа и содержать fencing token")

        transitions = {
            СостояниеЗаказа.НОВЫЙ: {
                СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, СостояниеЗаказа.ОПЛАЧЕН,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ: {
                СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ОПЛАЧЕН: {
                СостояниеЗаказа.В_ОБРАБОТКЕ, СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
                СостояниеЗаказа.ВЫДАН, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.В_ОБРАБОТКЕ: {
                СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, СостояниеЗаказа.ВЫДАЁТСЯ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.РЕЗЕРВ_СОЗДАН: {
                СостояниеЗаказа.ВЫДАЁТСЯ, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ВЫДАЁТСЯ: {
                СостояниеЗаказа.ВЫДАН, СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ВЫДАН: {
                СостояниеЗаказа.ЗАВЕРШЁН, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
        }
        with self._транзакция(запись=True) as connection:
            if требуемый_claim is not None:
                now = self._текущее_время()
                claim = connection.execute(
                    """SELECT state, claim_token, lease_until FROM marketplace_events
                       WHERE source = ? AND event_id = ?""",
                    (требуемый_claim.источник, требуемый_claim.идентификатор),
                ).fetchone()
                if (
                    claim is None
                    or claim["state"] != "processing"
                    or claim["claim_token"] != требуемый_claim.claim_token
                    or claim["lease_until"] is None
                    or claim["lease_until"] <= now
                ):
                    return False
            row = connection.execute(
                "SELECT * FROM marketplace_order_snapshots WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if row is None:
                if ожидаемая_ревизия is not None:
                    return False
                connection.execute(
                    """INSERT INTO marketplace_order_snapshots
                       (platform, order_id, product_id, quantity, state, idempotency_key, revision)
                       VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (заказ.площадка, заказ.идентификатор, заказ.товар_id, заказ.количество,
                     заказ.состояние.value, заказ.ключ_идемпотентности),
                )
                self._аудит(connection, заказ.площадка, заказ.идентификатор,
                            "marketplace_snapshot_created", {"state": заказ.состояние.value, "revision": 1})
                return True
            if (row["product_id"], row["quantity"], row["idempotency_key"]) != (
                заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности,
            ):
                raise КонфликтРезервирования("Конфликт идентичности заказа")
            previous = СостояниеЗаказа(row["state"])
            if ожидаемая_ревизия is None:
                return previous == заказ.состояние
            if row["revision"] != ожидаемая_ревизия:
                return previous == заказ.состояние
            if previous == заказ.состояние:
                return True
            if заказ.состояние in {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА, СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА}:
                pass
            elif previous in {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА, СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА}:
                raise КонфликтРезервирования("Снимок заблокирован для ручной проверки")
            if previous in {СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ}:
                if previous is СостояниеЗаказа.ОТМЕНЁН and заказ.состояние is СостояниеЗаказа.ВОЗВРАТ:
                    pass
                else:
                    raise КонфликтРезервирования("Терминальный снимок заказа не может быть перезаписан")
            elif заказ.состояние in {СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ}:
                pass
            elif заказ.состояние not in transitions.get(previous, set()):
                return False
            new_revision = row["revision"] + 1
            connection.execute(
                """UPDATE marketplace_order_snapshots SET state = ?, revision = ?
                   WHERE platform = ? AND order_id = ? AND revision = ?""",
                (заказ.состояние.value, new_revision, заказ.площадка, заказ.идентификатор,
                 ожидаемая_ревизия),
            )
            self._аудит(connection, заказ.площадка, заказ.идентификатор,
                        "marketplace_snapshot_updated", {"from": previous.value,
                        "to": заказ.состояние.value, "revision": new_revision})
            return True

    def зарезервировать(self, заказ: Заказ, резерв_id: str, количество_единиц: int) -> Резерв:
        if not isinstance(заказ, Заказ):
            raise ValueError("Требуется нормализованный заказ")
        _идентификатор(заказ.площадка, "Площадка заказа")
        _идентификатор(заказ.идентификатор, "Идентификатор заказа")
        _идентификатор(заказ.товар_id, "Идентификатор товара")
        _идентификатор(заказ.ключ_идемпотентности, "Ключ идемпотентности", maximum=512)
        reservation_id = _идентификатор(резерв_id, "Идентификатор резерва")
        if (
            not isinstance(количество_единиц, int)
            or isinstance(количество_единиц, bool)
            or количество_единиц < 1
        ):
            raise ValueError("Количество единиц резерва должно быть положительным целым числом")
        if количество_единиц != заказ.количество:
            raise ValueError("Количество резерва должно совпадать с количеством заказа")
        if заказ.состояние.value not in {"paid", "processing"}:
            raise КонфликтРезервирования("Резервирование разрешено только после оплаты заказа")

        with self._транзакция(запись=True) as connection:
            return self._зарезервировать_в_транзакции(
                connection, заказ, reservation_id, количество_единиц,
            )

    def создать_оплаченный_снимок_и_резервировать(
        self,
        заказ: Заказ,
        резерв_id: str,
        *,
        ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие,
        точные_единицы: tuple[str, ...] | None = None,
    ) -> Резерв | None:
        """Атомарно сохранить подтверждённую оплату и зарезервировать общий склад.

        Возвращает ``None`` при устаревшей ревизии или потерянном claim. Повтор
        уже выполненной операции с тем же заказом возвращает её существующий резерв.
        """
        if not isinstance(заказ, Заказ) or заказ.состояние is not СостояниеЗаказа.ОПЛАЧЕН:
            raise ValueError("Для операции требуется заказ в подтверждённом состоянии оплаты")
        for value, label, maximum in (
            (заказ.площадка, "Площадка заказа", 256),
            (заказ.идентификатор, "Идентификатор заказа", 256),
            (заказ.товар_id, "Идентификатор товара", 256),
            (заказ.ключ_идемпотентности, "Ключ идемпотентности", 512),
            (резерв_id, "Идентификатор резерва", 256),
        ):
            _идентификатор(value, label, maximum=maximum)
        if ожидаемая_ревизия is not None and (
            isinstance(ожидаемая_ревизия, bool)
            or not isinstance(ожидаемая_ревизия, int)
            or ожидаемая_ревизия < 1
        ):
            raise ValueError("Ожидаемая ревизия должна быть положительным целым числом или None")
        if (
            not isinstance(требуемый_claim, ТорговоеСобытие)
            or not требуемый_claim.claim_token
            or требуемый_claim.источник != заказ.площадка
            or требуемый_claim.заказ_id != заказ.идентификатор
        ):
            raise ValueError("Claim должен принадлежать оплаченному заказу и содержать fencing token")
        if заказ.количество > _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
            raise ValueError("Количество заказа превышает ограничение склада")
        if точные_единицы is not None:
            if (not isinstance(точные_единицы, tuple)
                    or not заказ.количество <= len(точные_единицы) <= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ
                    or len(точные_единицы) % заказ.количество
                    or len(set(точные_единицы)) != len(точные_единицы)):
                raise ValueError("Некорректный состав точного резерва")
            for unit in точные_единицы:
                _идентификатор(unit, "Идентификатор складской единицы")
        unit_count = len(точные_единицы) if точные_единицы is not None else заказ.количество

        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            claim = connection.execute(
                """SELECT state, claim_token, lease_until FROM marketplace_events
                   WHERE source = ? AND event_id = ?""",
                (требуемый_claim.источник, требуемый_claim.идентификатор),
            ).fetchone()
            if (
                claim is None
                or claim["state"] != "processing"
                or claim["claim_token"] != требуемый_claim.claim_token
                or claim["lease_until"] is None
                or claim["lease_until"] <= now
            ):
                return None

            snapshot = connection.execute(
                "SELECT * FROM marketplace_order_snapshots WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if snapshot is None:
                if ожидаемая_ревизия is not None:
                    return None
            else:
                if (snapshot["product_id"], snapshot["quantity"], snapshot["idempotency_key"]) != (
                    заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности,
                ):
                    raise КонфликтРезервирования("Конфликт идентичности оплаченного снимка")
                if snapshot["revision"] != ожидаемая_ревизия:
                    return None
                if snapshot["state"] not in {"new", "awaiting_payment", "paid"}:
                    raise КонфликтРезервирования(
                        "Оплата не может создавать резерв после более позднего состояния заказа"
                    )

            saved_order = connection.execute(
                "SELECT * FROM orders WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            saved_reservation = connection.execute(
                "SELECT * FROM reservations WHERE order_platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if saved_order is not None or saved_reservation is not None:
                if saved_order is None or saved_reservation is None or (
                    saved_order["product_id"] != заказ.товар_id
                    or saved_order["quantity"] != заказ.количество
                    or saved_order["idempotency_key"] != заказ.ключ_идемпотентности
                    or saved_reservation["product_id"] != заказ.товар_id
                    or saved_reservation["quantity"] != заказ.количество
                    or saved_reservation["unit_count"] != unit_count
                    or saved_reservation["state"] == "released"
                ):
                    raise КонфликтРезервирования(
                        "Оплаченный повтор заказа расходится с операционным резервом"
                    )
                reservation = self._собрать_резерв(connection, saved_reservation["reservation_id"])
                if точные_единицы is not None and reservation.единицы != точные_единицы:
                    raise КонфликтРезервирования("Состав повторного точного резерва изменился")
            else:
                reservation = self._зарезервировать_в_транзакции(
                    connection, заказ, _идентификатор(резерв_id, "Идентификатор резерва"),
                    заказ.количество, точные_единицы=точные_единицы,
                )
            if snapshot is None:
                connection.execute(
                    """INSERT INTO marketplace_order_snapshots
                       (platform, order_id, product_id, quantity, state, idempotency_key, revision)
                       VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (заказ.площадка, заказ.идентификатор, заказ.товар_id, заказ.количество,
                     заказ.состояние.value, заказ.ключ_идемпотентности),
                )
                self._аудит(connection, заказ.площадка, заказ.идентификатор,
                            "marketplace_snapshot_created", {"state": заказ.состояние.value, "revision": 1})
            elif snapshot["state"] != заказ.состояние.value:
                revision = snapshot["revision"] + 1
                connection.execute(
                    """UPDATE marketplace_order_snapshots SET state = ?, revision = ?
                       WHERE platform = ? AND order_id = ? AND revision = ?""",
                    (заказ.состояние.value, revision, заказ.площадка, заказ.идентификатор,
                     ожидаемая_ревизия),
                )
                self._аудит(connection, заказ.площадка, заказ.идентификатор,
                            "marketplace_snapshot_updated", {"from": snapshot["state"],
                            "to": заказ.состояние.value, "revision": revision})
            return reservation

    def подтвердить_локальный_steam_резерв_playerok(
        self, заказ: Заказ, событие: ТорговоеСобытие, единицы: tuple[str, ...], резерв_id: str,
        *, ожидаемая_ревизия: int | None,
    ) -> Резерв:
        """Зафиксировать проверенный оператором план вместе с событием и снимком.

        Вызывающая сторона обязана повторно проверить оплату, состав и отпечаток
        под межпроцессной блокировкой данных. События в обработке не перехватываются.
        """
        from services.steam_asset_identity import разобрать_идентификатор_единицы

        if (not isinstance(заказ, Заказ) or заказ.площадка != "Playerok"
                or заказ.состояние is not СостояниеЗаказа.ОПЛАЧЕН
                or заказ.ключ_идемпотентности != f"Playerok:{заказ.идентификатор}"
                or not isinstance(событие, ТорговоеСобытие) or событие.источник != "Playerok"
                or событие.заказ_id != заказ.идентификатор or событие.тип != "item_paid:paid"
                or событие.claim_token or not isinstance(единицы, tuple)
                or not заказ.количество <= len(единицы) <= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ
                or len(единицы) % заказ.количество or len(set(единицы)) != len(единицы)):
            raise ValueError("Некорректный план локального резерва Playerok")
        if len({разобрать_идентификатор_единицы(unit).steamid64 for unit in единицы}) != 1:
            raise ValueError("Карты должны принадлежать одному владельцу Steam")
        резерв_id = _идентификатор(резерв_id, "Идентификатор резерва")
        with self._транзакция(запись=True) as connection:
            events = connection.execute(
                """SELECT event_id, event_type, idempotency_key, state FROM marketplace_events
                   WHERE source='Playerok' AND order_id=? ORDER BY receipt_id DESC LIMIT 101""",
                (заказ.идентификатор,),
            ).fetchall()
            terminal = {"sent", "confirmed", "rolled_back", "problem", "problem_resolved"}
            if (not events or len(events) > 100 or events[0]["event_id"] != событие.идентификатор
                    or events[0]["event_type"] != "item_paid:paid"
                    or events[0]["idempotency_key"] != событие.ключ_идемпотентности
                    or events[0]["state"] not in {"pending", "manual_review", "processed"}
                    or sum(row["event_type"] == "item_paid:paid" for row in events) != 1
                    or any(row["event_type"].split(":")[-1] in terminal for row in events)):
                raise КонфликтРезервирования("Событие оплаты изменилось или находится в обработке")
            if events[0]["state"] == "manual_review":
                audit = connection.execute(
                    """SELECT details_json FROM audit_log WHERE order_platform='Playerok'
                       AND order_id=? AND action='marketplace_event_manual_review'
                       ORDER BY audit_id DESC LIMIT 1""", (событие.идентификатор,),
                ).fetchone()
                details = json.loads(audit[0]) if audit is not None else None
                if not isinstance(details, dict) or details.get("reason") != "payment_unconfirmed":
                    raise КонфликтРезервирования("Причина ручной проверки требует отдельного разбора")
            snapshot = connection.execute(
                "SELECT * FROM marketplace_order_snapshots WHERE platform='Playerok' AND order_id=?",
                (заказ.идентификатор,),
            ).fetchone()
            if (snapshot["revision"] if snapshot is not None else None) != ожидаемая_ревизия:
                raise КонфликтРезервирования("Ревизия снимка заказа изменилась")
            if snapshot is not None and (
                (snapshot["product_id"], snapshot["quantity"], snapshot["idempotency_key"])
                != (заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности)
                or snapshot["state"] not in {"new", "awaiting_payment", "paid"}
            ):
                raise КонфликтРезервирования("Снимок заказа изменился")
            existing = connection.execute(
                "SELECT * FROM reservations WHERE order_platform='Playerok' AND order_id=?",
                (заказ.идентификатор,),
            ).fetchone()
            if existing is not None:
                saved = connection.execute(
                    "SELECT * FROM orders WHERE platform='Playerok' AND order_id=?", (заказ.идентификатор,),
                ).fetchone()
                reservation = self._собрать_резерв(connection, existing["reservation_id"])
                valid = connection.execute(
                    """SELECT COUNT(*) FROM inventory_units WHERE reservation_id=?
                       AND order_platform='Playerok' AND order_id=? AND product_id=? AND state='reserved'""",
                    (existing["reservation_id"], заказ.идентификатор, заказ.товар_id),
                ).fetchone()[0]
                if (saved is None or saved["product_id"] != заказ.товар_id
                        or saved["quantity"] != заказ.количество
                        or saved["idempotency_key"] != заказ.ключ_идемпотентности
                        or saved["state"] != "reserved" or existing["state"] != "reserved"
                        or existing["quantity"] != заказ.количество or existing["product_id"] != заказ.товар_id
                        or reservation.единицы != единицы or valid != len(единицы)):
                    raise КонфликтРезервирования("Сохранённый резерв не совпадает с планом")
            else:
                if events[0]["state"] == "processed":
                    raise КонфликтРезервирования("Обработанное событие не имеет подтверждённого резерва")
                reservation = self._зарезервировать_в_транзакции(
                    connection, заказ, резерв_id, заказ.количество, точные_единицы=единицы,
                )
            if snapshot is None:
                connection.execute(
                    """INSERT INTO marketplace_order_snapshots
                       (platform, order_id, product_id, quantity, state, idempotency_key, revision)
                       VALUES ('Playerok', ?, ?, ?, 'paid', ?, 1)""",
                    (заказ.идентификатор, заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности),
                )
                self._аудит(connection, "Playerok", заказ.идентификатор, "marketplace_snapshot_created",
                            {"state": "paid", "revision": 1})
            elif snapshot["state"] != "paid":
                revision = snapshot["revision"] + 1
                connection.execute(
                    """UPDATE marketplace_order_snapshots SET state='paid', revision=?
                       WHERE platform='Playerok' AND order_id=?""", (revision, заказ.идентификатор),
                )
                self._аудит(connection, "Playerok", заказ.идентификатор, "marketplace_snapshot_updated",
                            {"from": snapshot["state"], "to": "paid", "revision": revision})
            if events[0]["state"] != "processed":
                connection.execute(
                    """UPDATE marketplace_events SET state='processed', claim_token=NULL, lease_until=NULL
                       WHERE source='Playerok' AND event_id=?""", (событие.идентификатор,),
                )
                self._аудит(connection, "Playerok", событие.идентификатор, "marketplace_event_processed",
                            {"state": "processed", "reason": "operator_steam_reservation"})
            return reservation

    def _зарезервировать_в_транзакции(
        self,
        connection: sqlite3.Connection,
        заказ: Заказ,
        reservation_id: str,
        количество_единиц: int,
        *,
        точные_единицы: tuple[str, ...] | None = None,
    ) -> Резерв:
        existing = connection.execute(
            """SELECT r.reservation_id, r.product_id, r.quantity, r.unit_count, r.state
               FROM reservations r
               WHERE r.order_platform = ? AND r.order_id = ?""",
            (заказ.площадка, заказ.идентификатор),
        ).fetchone()
        if existing is not None:
            if (
                existing["product_id"] != заказ.товар_id
                or existing["quantity"] != количество_единиц
                or existing["unit_count"] != количество_единиц
                or existing["state"] != "reserved"
            ):
                raise КонфликтРезервирования(
                    "Повторный заказ не совпадает с действующим резервом или резерв уже закрыт"
                )
            saved_order = connection.execute(
                "SELECT idempotency_key FROM orders WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if saved_order is None or saved_order["idempotency_key"] != заказ.ключ_идемпотентности:
                raise КонфликтРезервирования("Ключ идемпотентности заказа изменился")
            return self._собрать_резерв(connection, existing["reservation_id"])

        try:
            connection.execute(
                """INSERT INTO orders(platform, order_id, product_id, quantity, state, idempotency_key)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    заказ.площадка, заказ.идентификатор, заказ.товар_id,
                    заказ.количество, заказ.состояние.value, заказ.ключ_идемпотентности,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise КонфликтРезервирования("Заказ или ключ идемпотентности уже используется") from exc

        if точные_единицы is None:
            units = connection.execute(
                """SELECT unit_id FROM inventory_units
                   WHERE product_id = ? AND state = 'available'
                   ORDER BY unit_id LIMIT ?""",
                (заказ.товар_id, количество_единиц),
            ).fetchall()
            if len(units) < количество_единиц:
                raise НедостаточноЕдиниц("Недостаточно свободных единиц для резерва")
            unit_ids = tuple(row["unit_id"] for row in units)
        else:
            unit_ids = точные_единицы
            for unit_id in unit_ids:
                row = connection.execute(
                    "SELECT product_id, state FROM inventory_units WHERE unit_id = ?", (unit_id,),
                ).fetchone()
                if row is None or row["product_id"] != заказ.товар_id or row["state"] != "available":
                    raise НедостаточноЕдиниц("Точная единица недоступна на складе")
        try:
            connection.execute(
                """INSERT INTO reservations(
                       reservation_id, order_platform, order_id, product_id,
                       quantity, state, unit_count
                   ) VALUES (?, ?, ?, ?, ?, 'reserved', ?)""",
                (
                    reservation_id, заказ.площадка, заказ.идентификатор,
                    заказ.товар_id, количество_единиц, len(unit_ids),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise КонфликтРезервирования("Идентификатор резерва уже использован") from exc
        connection.executemany(
            """UPDATE inventory_units SET state = 'reserved', reservation_id = ?,
                   order_platform = ?, order_id = ?
               WHERE unit_id = ? AND state = 'available'""",
            ((reservation_id, заказ.площадка, заказ.идентификатор, unit_id) for unit_id in unit_ids),
        )
        connection.execute(
            "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
            (СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value, заказ.площадка, заказ.идентификатор),
        )
        connection.executemany(
            "INSERT INTO reservation_units(reservation_id, unit_id, ordinal) VALUES (?, ?, ?)",
            ((reservation_id, unit_id, index) for index, unit_id in enumerate(unit_ids)),
        )
        self._аудит(
            connection, заказ.площадка, заказ.идентификатор,
            "reservation_created", {"product_id": заказ.товар_id, "quantity": количество_единиц},
        )
        return self._собрать_резерв(connection, reservation_id)

    def зарезервировать_точные_единицы(
        self,
        заказ: Заказ,
        резерв_id: str,
        unit_ids: Iterable[str],
        *,
        ожидаемый_товар_единиц: str | None = None,
    ) -> Резерв:
        """Атомарно закрепить конкретные складские ID для составного заказа."""
        if not isinstance(заказ, Заказ):
            raise ValueError("Требуется нормализованный заказ")
        _идентификатор(заказ.площадка, "Площадка заказа")
        _идентификатор(заказ.идентификатор, "Идентификатор заказа")
        _идентификатор(заказ.товар_id, "Идентификатор товара")
        if ожидаемый_товар_единиц is not None and ожидаемый_товар_единиц != заказ.товар_id:
            raise ValueError("Ожидаемый товар единиц должен совпадать с товаром заказа")
        _идентификатор(заказ.ключ_идемпотентности, "Ключ идемпотентности", maximum=512)
        reservation_id = _идентификатор(резерв_id, "Идентификатор резерва")
        if isinstance(unit_ids, (str, bytes)):
            raise ValueError("Точные единицы резерва должны быть списком идентификаторов")
        try:
            iterator = iter(unit_ids)
        except TypeError:
            raise ValueError("Точные единицы резерва должны быть итерируемыми") from None
        collected: list[str] = []
        for unit_id in iterator:
            if len(collected) >= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ:
                raise ValueError("Превышен лимит 10 000 единиц на один точный резерв")
            collected.append(_идентификатор(unit_id, "Идентификатор складской единицы"))
        if not collected:
            raise ValueError("Нужно передать хотя бы одну точную складскую единицу")
        unit_ids_tuple = tuple(collected)
        if len(unit_ids_tuple) != len(set(unit_ids_tuple)):
            raise КонфликтРезервирования("В точном резерве повторяется идентификатор единицы")
        if заказ.состояние.value not in {"paid", "processing"}:
            raise КонфликтРезервирования("Резервирование разрешено только после оплаты заказа")

        with self._транзакция(запись=True) as connection:
            existing = connection.execute(
                """SELECT reservation_id, product_id, quantity, unit_count, state
                   FROM reservations WHERE order_platform = ? AND order_id = ?""",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if existing is not None:
                if (
                    existing["product_id"] != заказ.товар_id
                    or existing["quantity"] != заказ.количество
                    or existing["state"] != "reserved"
                ):
                    raise КонфликтРезервирования(
                        "Повторный заказ не совпадает с действующим резервом или резерв уже закрыт"
                    )
                saved_order = connection.execute(
                    "SELECT idempotency_key FROM orders WHERE platform = ? AND order_id = ?",
                    (заказ.площадка, заказ.идентификатор),
                ).fetchone()
                if saved_order is None or saved_order["idempotency_key"] != заказ.ключ_идемпотентности:
                    raise КонфликтРезервирования("Ключ идемпотентности заказа изменился")
                saved_reservation = self._собрать_резерв(connection, existing["reservation_id"])
                if saved_reservation.единицы != unit_ids_tuple:
                    raise КонфликтРезервирования(
                        "Повторный точный резерв содержит другой список складских единиц"
                    )
                valid_count = connection.execute(
                    """SELECT COUNT(*) FROM reservation_units ru
                       JOIN inventory_units iu ON iu.unit_id = ru.unit_id
                       WHERE ru.reservation_id = ? AND (? IS NULL OR iu.product_id = ?)
                         AND iu.state = 'reserved' AND iu.reservation_id = ?
                         AND iu.order_platform = ? AND iu.order_id = ?""",
                    (existing["reservation_id"], ожидаемый_товар_единиц, ожидаемый_товар_единиц, existing["reservation_id"],
                     заказ.площадка, заказ.идентификатор),
                ).fetchone()[0]
                if valid_count != len(unit_ids_tuple):
                    raise КонфликтРезервирования("Сохранённый резерв не соответствует товару или заказу")
                return saved_reservation

            try:
                connection.execute(
                    """INSERT INTO orders(platform, order_id, product_id, quantity, state, idempotency_key)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        заказ.площадка, заказ.идентификатор, заказ.товар_id,
                        заказ.количество, заказ.состояние.value, заказ.ключ_идемпотентности,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования("Заказ или ключ идемпотентности уже используется") from exc

            for unit_id in unit_ids_tuple:
                row = connection.execute(
                    "SELECT state, product_id FROM inventory_units WHERE unit_id = ?", (unit_id,)
                ).fetchone()
                if (row is None or row["state"] != "available"
                    or (ожидаемый_товар_единиц is not None and row["product_id"] != ожидаемый_товар_единиц)):
                    raise НедостаточноЕдиниц(
                        "Одна или несколько точных единиц недоступны для товара заказа"
                    )

            try:
                connection.execute(
                    """INSERT INTO reservations(
                           reservation_id, order_platform, order_id, product_id,
                           quantity, state, unit_count
                       ) VALUES (?, ?, ?, ?, ?, 'reserved', ?)""",
                    (
                        reservation_id, заказ.площадка, заказ.идентификатор,
                        заказ.товар_id, заказ.количество, len(unit_ids_tuple),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования("Идентификатор резерва уже использован") from exc

            for unit_id in unit_ids_tuple:
                cursor = connection.execute(
                    """UPDATE inventory_units SET state = 'reserved', reservation_id = ?,
                           order_platform = ?, order_id = ?
                       WHERE unit_id = ? AND state = 'available' AND (? IS NULL OR product_id = ?)""",
                    (reservation_id, заказ.площадка, заказ.идентификатор, unit_id,
                     ожидаемый_товар_единиц, ожидаемый_товар_единиц),
                )
                if cursor.rowcount != 1:
                    raise НедостаточноЕдиниц(
                        "Одна или несколько точных складских единиц недоступны для резерва"
                    )
            connection.execute(
                "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
                (СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value, заказ.площадка, заказ.идентификатор),
            )
            connection.executemany(
                "INSERT INTO reservation_units(reservation_id, unit_id, ordinal) VALUES (?, ?, ?)",
                ((reservation_id, unit_id, index) for index, unit_id in enumerate(unit_ids_tuple)),
            )
            self._аудит(
                connection,
                заказ.площадка,
                заказ.идентификатор,
                "reservation_created",
                {
                    "product_id": заказ.товар_id,
                    "quantity": заказ.количество,
                    "unit_count": len(unit_ids_tuple),
                },
            )
            return self._собрать_резерв(connection, reservation_id)

    def создать(self, заказ: Заказ, количество_единиц: int) -> Резерв:
        """Метод протокола менеджера резервов с безопасным случайным ID."""
        return self.зарезервировать(заказ, uuid4().hex, количество_единиц)

    @staticmethod
    def _собрать_резерв(connection: sqlite3.Connection, резерв_id: str) -> Резерв:
        row = connection.execute(
            "SELECT * FROM reservations WHERE reservation_id = ?", (резерв_id,)
        ).fetchone()
        if row is None:
            raise ОшибкаТорговогоХранилища("Резерв не найден")
        units = connection.execute(
            "SELECT unit_id FROM reservation_units WHERE reservation_id = ? ORDER BY ordinal",
            (резерв_id,),
        ).fetchall()
        return Резерв(
            row["reservation_id"],
            f"{row['order_platform']}:{row['order_id']}",
            row["product_id"],
            tuple(unit["unit_id"] for unit in units),
            _СОСТОЯНИЯ_РЕЗЕРВА[row["state"]],
        )

    def получить_резерв(self, резерв_id: str) -> Резерв | None:
        safe_id = _идентификатор(резерв_id, "Идентификатор резерва")
        with self._транзакция() as connection:
            row = connection.execute(
                "SELECT reservation_id FROM reservations WHERE reservation_id = ?", (safe_id,)
            ).fetchone()
            if row is None:
                return None
            return self._собрать_резерв(connection, safe_id)

    def получить(self, резерв_id: str) -> Резерв | None:
        """Метод чтения из протокола менеджера резервов."""
        return self.получить_резерв(резерв_id)

    def получить_резерв_заказа(self, площадка: str, заказ_id: str) -> Резерв | None:
        safe_platform = _идентификатор(площадка, "Площадка")
        safe_order_id = _идентификатор(заказ_id, "Идентификатор заказа")
        with self._транзакция() as connection:
            row = connection.execute(
                """SELECT reservation_id FROM reservations
                   WHERE order_platform = ? AND order_id = ?""",
                (safe_platform, safe_order_id),
            ).fetchone()
            if row is None:
                return None
            return self._собрать_резерв(connection, row["reservation_id"])

    @staticmethod
    def _собрать_событие(row: sqlite3.Row) -> ТорговоеСобытие:
        return ТорговоеСобытие(
            row["source"],
            row["event_id"],
            row["event_type"],
            row["idempotency_key"],
            row["order_id"],
            row["claim_token"] or "",
            int(row["attempt_count"]),
        )

    def _текущее_время(self) -> float:
        value = self._clock()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Часы SQLite должны возвращать конечное числовое время")
        return float(value)

    @staticmethod
    def _проверить_ttl(lease_seconds: float) -> float:
        if (
            isinstance(lease_seconds, bool)
            or not isinstance(lease_seconds, (int, float))
            or not math.isfinite(lease_seconds)
            or lease_seconds <= 0
            or lease_seconds > _МАКСИМАЛЬНЫЙ_TTL_INBOX_СЕК
        ):
            raise ValueError("Срок аренды inbox должен быть от 0 до 3600 секунд")
        return float(lease_seconds)

    def принять_событие(self, событие: ТорговоеСобытие) -> bool:
        """Долговечно принять нормализованное событие; точный повтор — no-op."""
        if not isinstance(событие, ТорговоеСобытие):
            raise ValueError("Требуется нормализованное торговое событие")
        source = _идентификатор(событие.источник, "Источник события")
        event_id = _идентификатор(событие.идентификатор, "Идентификатор события")
        event_type = _идентификатор(событие.тип, "Тип события")
        idempotency_key = _идентификатор(
            событие.ключ_идемпотентности, "Ключ события", maximum=512
        )
        order_id = (
            _идентификатор(событие.заказ_id, "Идентификатор заказа")
            if событие.заказ_id
            else ""
        )
        with self._транзакция(запись=True) as connection:
            existing = connection.execute(
                "SELECT * FROM marketplace_events WHERE source = ? AND event_id = ?",
                (source, event_id),
            ).fetchone()
            if existing is not None:
                expected = (event_type, idempotency_key, order_id)
                saved = (
                    existing["event_type"],
                    existing["idempotency_key"],
                    existing["order_id"],
                )
                if saved != expected:
                    raise КонфликтРезервирования(
                        "Повтор события с тем же источником и ID имеет другие данные"
                    )
                return False
            try:
                connection.execute(
                    """INSERT INTO marketplace_events(
                           source, event_id, event_type, idempotency_key, order_id, state
                       ) VALUES (?, ?, ?, ?, ?, 'pending')""",
                    (source, event_id, event_type, idempotency_key, order_id),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования(
                    "Ключ идемпотентности события уже связан с другим событием"
                ) from exc
            self._аудит(
                connection,
                source,
                event_id,
                "marketplace_event_received",
                {"event_type": event_type, "order_id": order_id},
            )
            return True

    def забрать_события(
        self,
        limit: int = 10,
        *,
        источник: str | None = None,
        lease_seconds: float = 60,
    ) -> tuple[ТорговоеСобытие, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Размер пачки событий должен быть от 1 до 1000")
        ttl = self._проверить_ttl(lease_seconds)
        safe_source = _идентификатор(источник, "Источник события") if источник is not None else None
        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            if safe_source is None:
                rows = connection.execute(
                    """SELECT receipt_id FROM marketplace_events
                       WHERE state = 'pending' AND available_at <= ?
                       ORDER BY receipt_id LIMIT ?""",
                    (now, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT receipt_id FROM marketplace_events
                       WHERE state = 'pending' AND source = ? AND available_at <= ?
                       ORDER BY receipt_id LIMIT ?""",
                    (safe_source, now, limit),
                ).fetchall()
            if not rows:
                return ()
            for row in rows:
                connection.execute(
                    """UPDATE marketplace_events
                       SET state = 'processing', attempt_count = attempt_count + 1,
                           claim_token = ?, lease_until = ?
                       WHERE receipt_id = ? AND state = 'pending'""",
                    (uuid4().hex, now + ttl, row["receipt_id"]),
                )
            receipt_ids = tuple(row["receipt_id"] for row in rows)
            placeholders = ",".join("?" for _ in receipt_ids)
            claimed = connection.execute(
                f"""SELECT * FROM marketplace_events
                    WHERE receipt_id IN ({placeholders}) ORDER BY receipt_id""",
                receipt_ids,
            ).fetchall()
            return tuple(self._собрать_событие(row) for row in claimed)

    def повторить_сверку_оплаты_playerok(self, событие: ТорговоеСобытие) -> bool:
        """Явно вернуть на сверку только оплату без созданного заказа или резерва."""
        if (not isinstance(событие, ТорговоеСобытие) or событие.источник != "Playerok"
                or событие.тип != "item_paid:paid" or not событие.заказ_id
                or событие.claim_token):
            raise ValueError("Нужно исходное событие оплаты Playerok")
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                "SELECT * FROM marketplace_events WHERE source='Playerok' AND event_id=?",
                (событие.идентификатор,),
            ).fetchone()
            if (row is None or row["state"] != "manual_review" or row["event_type"] != событие.тип
                    or row["order_id"] != событие.заказ_id
                    or row["idempotency_key"] != событие.ключ_идемпотентности):
                return False
            previous = connection.execute(
                "SELECT details_json FROM audit_log WHERE order_platform='Playerok' AND order_id=? "
                "AND action='marketplace_event_manual_review' ORDER BY rowid DESC LIMIT 1",
                (событие.идентификатор,),
            ).fetchone()
            if previous is None or json.loads(previous[0]).get("reason") != "payment_unconfirmed":
                return False
            if connection.execute("SELECT 1 FROM orders WHERE platform='Playerok' AND order_id=?",
                                  (событие.заказ_id,)).fetchone():
                return False
            connection.execute("UPDATE marketplace_events SET state='pending', available_at=0 "
                               "WHERE source='Playerok' AND event_id=?", (событие.идентификатор,))
            self._аудит(connection, "Playerok", событие.идентификатор,
                        "marketplace_event_requeued_after_review", {"state": "pending"})
            return True

    def повторить_локальную_сверку_оплаты(self, источник: str, receipt_id: int) -> bool:
        """Явный повтор неуспешной оплаты без существующего заказа и резерва."""
        types = {"FunPay": "order_paid", "Playerok": "item_paid:paid"}
        if (источник not in types or type(receipt_id) is not int
                or not 1 <= receipt_id <= 2**63 - 1):
            raise ValueError("Некорректная запись очереди")
        with self._транзакция(запись=True) as db:
            row = db.execute("SELECT event_id,order_id,event_type,state FROM marketplace_events "
                             "WHERE source=? AND receipt_id=?", (источник, receipt_id)).fetchone()
            if not row or row["state"] != "manual_review" or row["event_type"] != types[источник]:
                return False
            audit = db.execute("SELECT details_json FROM audit_log WHERE order_platform=? AND order_id=? "
                               "AND action='marketplace_event_manual_review' ORDER BY audit_id DESC LIMIT 1",
                               (источник, row["event_id"])).fetchone()
            if not audit or json.loads(audit[0]).get("reason") not in {
                "payment_unconfirmed", "stock_insufficient", "product_mapping_invalid",
            }:
                return False
            if db.execute("SELECT 1 FROM orders WHERE platform=? AND order_id=?",
                          (источник, row["order_id"])).fetchone():
                return False
            db.execute("UPDATE marketplace_events SET state='pending',attempt_count=0,available_at=0,"
                       "claim_token=NULL,lease_until=NULL WHERE source=? AND receipt_id=?",
                       (источник, receipt_id))
            self._аудит(db, источник, row["event_id"], "marketplace_event_requeued_after_review",
                        {"state": "pending"})
            return True

    def повторить_сверку_возврата(self, источник: str, receipt_id: int) -> bool:
        """Вернуть неподтверждённый возврат на сверку без изменения заказа или резерва."""
        refund_types = {"FunPay": "order_refunded", "Playerok": "deal_rolled_back:rolled_back"}
        if (type(источник) is not str or источник not in refund_types or type(receipt_id) is not int
                or not 1 <= receipt_id <= 2**63 - 1):
            raise ValueError("Нужны площадка и номер записи возврата")
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                "SELECT event_id, event_type, state FROM marketplace_events WHERE source=? AND receipt_id=?",
                (источник, receipt_id),
            ).fetchone()
            if row is None or row["state"] != "manual_review" or row["event_type"] != refund_types[источник]:
                return False
            previous = connection.execute(
                "SELECT action, details_json FROM audit_log WHERE order_platform=? AND order_id=? "
                "ORDER BY audit_id DESC LIMIT 1", (источник, row["event_id"]),
            ).fetchone()
            if previous is None or previous["action"] != "marketplace_event_manual_review":
                return False
            try:
                details = json.loads(previous["details_json"])
            except (TypeError, ValueError):
                return False
            if not isinstance(details, dict) or details.get("reason") != "refund_unconfirmed":
                return False
            changed = connection.execute(
                """UPDATE marketplace_events SET state='pending', attempt_count=0, available_at=0,
                   claim_token=NULL, lease_until=NULL
                   WHERE source=? AND receipt_id=? AND state='manual_review' AND event_type=?""",
                (источник, receipt_id, refund_types[источник]),
            )
            if changed.rowcount != 1:
                raise ОшибкаТорговогоХранилища("Не удалось однозначно изменить запись возврата")
            self._аудит(connection, источник, row["event_id"], "marketplace_event_requeued_after_review",
                        {"state": "pending", "reason": "refund_unconfirmed", "receipt_id": receipt_id})
            return True

    def сводка_очереди(self, источник: str, *, включить_аренды: bool = False) -> dict[str, int]:
        """Вернуть агрегатные счётчики inbox без чтения содержимого событий."""
        safe_source = _идентификатор(источник, "Источник события")
        with self._транзакция() as connection:
            now = self._текущее_время()
            row = connection.execute(
                """SELECT
                       COALESCE(SUM(CASE WHEN state = 'pending' AND available_at <= ? THEN 1 ELSE 0 END), 0) AS ready,
                       COALESCE(SUM(CASE WHEN state = 'pending' AND available_at > ? THEN 1 ELSE 0 END), 0) AS delayed,
                       COALESCE(SUM(CASE WHEN state = 'processing' THEN 1 ELSE 0 END), 0) AS processing,
                       COALESCE(SUM(CASE WHEN state = 'manual_review' THEN 1 ELSE 0 END), 0) AS manual_review,
                       COALESCE(SUM(CASE WHEN state = 'processed' THEN 1 ELSE 0 END), 0) AS done
                   FROM marketplace_events WHERE source = ?""",
                (now, now, safe_source),
            ).fetchone()
            leases = прочитать_счётчики_аренды(connection, safe_source, now) if включить_аренды else {}
        return {
            "готово": int(row["ready"]),
            "отложено": int(row["delayed"]),
            "обрабатывается": int(row["processing"]),
            "ручная_проверка": int(row["manual_review"]),
            "завершено": int(row["done"]),
            **leases,
        }

    def продлить_аренду(
        self,
        источник: str,
        event_id: str,
        claim_token: str,
        *,
        lease_seconds: float = 60,
    ) -> bool:
        source = _идентификатор(источник, "Источник события")
        safe_event_id = _идентификатор(event_id, "Идентификатор события")
        safe_token = _идентификатор(claim_token, "Токен claim", maximum=128)
        ttl = self._проверить_ttl(lease_seconds)
        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            cursor = connection.execute(
                """UPDATE marketplace_events SET lease_until = ?
                   WHERE source = ? AND event_id = ? AND state = 'processing'
                     AND claim_token = ? AND lease_until > ?""",
                (now + ttl, source, safe_event_id, safe_token, now),
            )
            return cursor.rowcount == 1

    def завершить_событие(self, источник: str, event_id: str, *, claim_token: str) -> bool:
        return self._перевести_событие(
            источник, event_id, claim_token, "processed", "marketplace_event_processed"
        )

    def отправить_событие_на_проверку(
        self, источник: str, event_id: str, *, claim_token: str, причина: str | None = None,
    ) -> bool:
        if причина is not None and (not isinstance(причина, str) or причина not in ПРИЧИНЫ_ПРОВЕРКИ_СОБЫТИЯ):
            raise ValueError("Некорректная причина проверки события")
        return self._перевести_событие(
            источник, event_id, claim_token, "manual_review", "marketplace_event_manual_review",
            причина=причина,
        )

    def отложить_событие(
        self,
        источник: str,
        event_id: str,
        *,
        claim_token: str,
        delay_seconds: float = 0,
    ) -> bool:
        source = _идентификатор(источник, "Источник события")
        safe_event_id = _идентификатор(event_id, "Идентификатор события")
        safe_token = _идентификатор(claim_token, "Токен claim", maximum=128)
        delay = self._проверить_retry_delay(delay_seconds)
        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            row = connection.execute(
                "SELECT state, claim_token, lease_until FROM marketplace_events WHERE source = ? AND event_id = ?",
                (source, safe_event_id),
            ).fetchone()
            if row is None:
                raise ОшибкаТорговогоХранилища("Событие inbox не найдено")
            if row["state"] == "pending":
                return False
            if row["state"] != "processing":
                raise КонфликтРезервирования(
                    "Отложить можно только событие, находящееся в обработке"
                )
            if row["claim_token"] != safe_token or row["lease_until"] is None or row["lease_until"] <= now:
                return False
            connection.execute(
                """UPDATE marketplace_events
                   SET state = 'pending', claim_token = NULL, lease_until = NULL, available_at = ?
                   WHERE source = ? AND event_id = ? AND state = 'processing'
                     AND claim_token = ? AND lease_until > ?""",
                (now + delay, source, safe_event_id, safe_token, now),
            )
            self._аудит(
                connection,
                source,
                safe_event_id,
                "marketplace_event_deferred",
                {"state": "pending", "available_at": now + delay, "delay_seconds": delay},
            )
            return True

    @staticmethod
    def _проверить_retry_delay(delay_seconds: float) -> float:
        if (
            isinstance(delay_seconds, bool)
            or not isinstance(delay_seconds, (int, float))
            or not math.isfinite(delay_seconds)
            or delay_seconds < 0
            or delay_seconds > 86_400
        ):
            raise ValueError("Задержка повтора должна быть от 0 до 86400 секунд")
        return float(delay_seconds)

    def _перевести_событие(
        self,
        источник: str,
        event_id: str,
        claim_token: str,
        target_state: str,
        action: str,
        *,
        причина: str | None = None,
    ) -> bool:
        source = _идентификатор(источник, "Источник события")
        safe_event_id = _идентификатор(event_id, "Идентификатор события")
        safe_token = _идентификатор(claim_token, "Токен claim", maximum=128)
        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            row = connection.execute(
                "SELECT state, claim_token, lease_until FROM marketplace_events WHERE source = ? AND event_id = ?",
                (source, safe_event_id),
            ).fetchone()
            if row is None:
                raise ОшибкаТорговогоХранилища("Событие inbox не найдено")
            if row["state"] == target_state:
                return False
            if row["state"] != "processing":
                if row["state"] == "pending":
                    return False
                raise КонфликтРезервирования(
                    "Событие можно завершить только из состояния обработки"
                )
            if row["claim_token"] != safe_token or row["lease_until"] is None or row["lease_until"] <= now:
                return False
            connection.execute(
                """UPDATE marketplace_events SET state = ?, claim_token = NULL, lease_until = NULL
                   WHERE source = ? AND event_id = ? AND state = 'processing'
                     AND claim_token = ? AND lease_until > ?""",
                (target_state, source, safe_event_id, safe_token, now),
            )
            self._аудит(
                connection,
                source,
                safe_event_id,
                action,
                {"state": target_state, **({"reason": причина} if причина else {})},
            )
            return True

    def восстановить_прерванные_события(self, *, источник: str | None = None) -> int:
        """Переочередить истёкшие claims; действующая аренда остаётся у владельца."""
        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            source_clause = " AND source = ?" if источник is not None else ""
            parameters = (
                (now, _идентификатор(источник, "Источник события"))
                if источник is not None else (now,)
            )
            rows = connection.execute(
                f"""SELECT source, event_id FROM marketplace_events
                   WHERE state = 'processing' AND lease_until <= ?{source_clause}""",
                parameters,
            ).fetchall()
            connection.execute(
                f"""UPDATE marketplace_events SET state = 'pending', claim_token = NULL, lease_until = NULL
                   WHERE state = 'processing' AND lease_until <= ?{source_clause}""",
                parameters,
            )
            for row in rows:
                self._аудит(
                    connection,
                    row["source"],
                    row["event_id"],
                    "marketplace_event_requeued_after_restart",
                    {},
                )
            return len(rows)

    def начать_выдачу(
        self,
        заказ: Заказ,
        резерв_id: str,
        ключ_идемпотентности: str,
        *,
        ожидаемый_снимок: СнимокЗаказа | None = None,
    ) -> tuple[Выдача, bool]:
        """Создать durable intent; bool разрешает только первый вызов адаптера.

        При переданном снимке проверить его ревизию и оплату в той же транзакции.
        """
        if not isinstance(заказ, Заказ):
            raise ValueError("Требуется нормализованный заказ")
        safe_key = _идентификатор(ключ_идемпотентности, "Ключ выдачи", maximum=512)
        safe_reserve_id = _идентификатор(резерв_id, "Идентификатор резерва")
        if ожидаемый_снимок is not None and (
            not isinstance(ожидаемый_снимок, СнимокЗаказа)
            or ожидаемый_снимок.заказ != Заказ(
                заказ.площадка, заказ.идентификатор, заказ.товар_id, заказ.количество,
                СостояниеЗаказа.ОПЛАЧЕН, заказ.ключ_идемпотентности,
            )
        ):
            raise ValueError("Ожидаемый снимок должен подтверждать оплату этого заказа")
        with self._транзакция(запись=True) as connection:
            existing = connection.execute(
                """SELECT * FROM delivery_attempts
                   WHERE order_platform = ? AND order_id = ?""",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if existing is not None:
                if (
                    existing["reservation_id"] != safe_reserve_id
                    or existing["idempotency_key"] != safe_key
                ):
                    raise КонфликтРезервирования("Повтор выдачи не совпадает с сохранённой попыткой")
                return self._собрать_выдачу(existing), False

            if ожидаемый_снимок is not None:
                snapshot = connection.execute(
                    """SELECT product_id, quantity, state, idempotency_key, revision
                       FROM marketplace_order_snapshots WHERE platform = ? AND order_id = ?""",
                    (заказ.площадка, заказ.идентификатор),
                ).fetchone()
                if snapshot is None or (
                    snapshot["product_id"], snapshot["quantity"], snapshot["state"],
                    snapshot["idempotency_key"], snapshot["revision"],
                ) != (
                    заказ.товар_id, заказ.количество, СостояниеЗаказа.ОПЛАЧЕН.value,
                    заказ.ключ_идемпотентности, ожидаемый_снимок.ревизия,
                ):
                    raise КонфликтРезервирования("Подтверждённый снимок заказа изменился")

            saved_order = connection.execute(
                """SELECT product_id, quantity, state, idempotency_key FROM orders
                   WHERE platform = ? AND order_id = ?""",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            reserve = connection.execute(
                """SELECT product_id, quantity, state FROM reservations
                   WHERE reservation_id = ? AND order_platform = ? AND order_id = ?""",
                (safe_reserve_id, заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if (
                saved_order is None
                or reserve is None
                or saved_order["state"] != СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value
                or reserve["state"] != "reserved"
                or saved_order["product_id"] != заказ.товар_id
                or saved_order["quantity"] != заказ.количество
                or (ожидаемый_снимок is not None
                    and saved_order["idempotency_key"] != заказ.ключ_идемпотентности)
                or reserve["product_id"] != заказ.товар_id
                or reserve["quantity"] != заказ.количество
            ):
                raise КонфликтРезервирования("Выдача разрешена только по точному активному резерву")

            delivery = Выдача(
                uuid4().hex,
                f"{заказ.площадка}:{заказ.идентификатор}",
                safe_reserve_id,
                safe_key,
                СостояниеВыдачи.ВЫПОЛНЯЕТСЯ,
            )
            try:
                connection.execute(
                    """INSERT INTO delivery_attempts(
                           delivery_id, order_platform, order_id, reservation_id, idempotency_key, state
                       ) VALUES (?, ?, ?, ?, ?, 'sending')""",
                    (
                        delivery.идентификатор,
                        заказ.площадка,
                        заказ.идентификатор,
                        safe_reserve_id,
                        safe_key,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования("Выдача для заказа уже зарегистрирована") from exc
            self._аудит(
                connection,
                заказ.площадка,
                заказ.идентификатор,
                "delivery_started",
                {"delivery_id": delivery.идентификатор, "reservation_id": safe_reserve_id},
            )
            return delivery, True

    @staticmethod
    def _собрать_выдачу(row: sqlite3.Row) -> Выдача:
        return Выдача(
            row["delivery_id"],
            f"{row['order_platform']}:{row['order_id']}",
            row["reservation_id"],
            row["idempotency_key"],
            _СОСТОЯНИЯ_ВЫДАЧИ[row["state"]],
            row["external_provider"],
            row["external_reference"],
        )

    def получить_выдачу(self, delivery_id: str) -> Выдача | None:
        safe_id = _идентификатор(delivery_id, "Идентификатор выдачи")
        with self._транзакция() as connection:
            row = connection.execute(
                "SELECT * FROM delivery_attempts WHERE delivery_id = ?", (safe_id,)
            ).fetchone()
            return self._собрать_выдачу(row) if row is not None else None

    def заявить_отправку_steam(self, попытка: Выдача) -> bool:
        """Однократно разрешить отправку по активной попытке до вызова транспорта.

        После сбоя результат считается неизвестным. Повторное разрешение не выдаётся.
        """
        if type(попытка) is not Выдача or попытка.состояние is not СостояниеВыдачи.ВЫПОЛНЯЕТСЯ:
            return False
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                """SELECT d.*, r.state AS reserve_state, o.state AS order_state
                   FROM delivery_attempts d
                   JOIN reservations r ON r.reservation_id = d.reservation_id
                     AND r.order_platform = d.order_platform AND r.order_id = d.order_id
                   JOIN orders o ON o.platform = d.order_platform AND o.order_id = d.order_id
                   WHERE d.delivery_id = ?""", (попытка.идентификатор,),
            ).fetchone()
            if (row is None or self._собрать_выдачу(row) != попытка
                    or row["state"] != "sending" or row["reserve_state"] != "reserved"
                    or row["order_state"] != "reserved" or row["steam_dispatch_claimed"]
                    or row["external_provider"] or row["external_reference"]):
                return False
            changed = connection.execute(
                """UPDATE delivery_attempts SET steam_dispatch_claimed = 1
                   WHERE delivery_id = ? AND state = 'sending' AND steam_dispatch_claimed = 0""",
                (попытка.идентификатор,),
            )
            if changed.rowcount != 1:
                return False
            self._аудит(connection, row["order_platform"], row["order_id"],
                         "steam_dispatch_claimed", {"delivery_id": попытка.идентификатор})
            return True

    def привязать_внешнюю_ссылку(
        self, delivery_id: str, provider: str, reference: str,
    ) -> bool:
        """Однократно сохраняет внешний ID; повтор точной пары безопасен."""
        safe_id = _идентификатор(delivery_id, "Идентификатор выдачи")
        safe_provider = _идентификатор(provider, "Идентификатор внешнего провайдера", maximum=64)
        safe_reference = _идентификатор(reference, "Внешняя ссылка выдачи", maximum=256)
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                "SELECT * FROM delivery_attempts WHERE delivery_id = ?", (safe_id,)
            ).fetchone()
            if row is None:
                raise ОшибкаТорговогоХранилища("Попытка выдачи не найдена")
            saved_provider = row["external_provider"]
            saved_reference = row["external_reference"]
            if saved_provider or saved_reference:
                if (saved_provider, saved_reference) == (safe_provider, safe_reference):
                    return False
                raise КонфликтРезервирования("Внешнюю ссылку выдачи нельзя заменить")
            if row["state"] not in {"sending", "unknown"}:
                raise КонфликтРезервирования(
                    "Внешнюю ссылку можно привязать только к незавершённой выдаче"
                )
            try:
                connection.execute(
                    """UPDATE delivery_attempts
                       SET external_provider = ?, external_reference = ?
                       WHERE delivery_id = ? AND external_provider = '' AND external_reference = ''""",
                    (safe_provider, safe_reference, safe_id),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования(
                    "Внешняя ссылка уже принадлежит другой попытке выдачи"
                ) from exc
            self._аудит(
                connection, row["order_platform"], row["order_id"],
                "delivery_external_reference_attached",
                {"delivery_id": safe_id},
            )
            return True

    def получить_выдачу_по_внешней_ссылке(
        self, provider: str, reference: str,
    ) -> Выдача | None:
        safe_provider = _идентификатор(provider, "Идентификатор внешнего провайдера", maximum=64)
        safe_reference = _идентификатор(reference, "Внешняя ссылка выдачи", maximum=256)
        with self._транзакция() as connection:
            row = connection.execute(
                """SELECT * FROM delivery_attempts
                   WHERE external_provider = ? AND external_reference = ?""",
                (safe_provider, safe_reference),
            ).fetchone()
            return self._собрать_выдачу(row) if row is not None else None

    def получить_выдачу_заказа(self, площадка: str, заказ_id: str) -> Выдача | None:
        safe_platform = _идентификатор(площадка, "Площадка")
        safe_order_id = _идентификатор(заказ_id, "Идентификатор заказа")
        with self._транзакция() as connection:
            row = connection.execute(
                """SELECT * FROM delivery_attempts
                   WHERE order_platform = ? AND order_id = ?""",
                (safe_platform, safe_order_id),
            ).fetchone()
            return self._собрать_выдачу(row) if row is not None else None

    def _применить_исход_выдачи(
        self,
        connection: sqlite3.Connection,
        row: sqlite3.Row,
        результат: Выдача,
        исходное_состояние: СостояниеВыдачи,
        данные_сверки: dict[str, object] | None = None,
    ) -> bool:
        saved = self._собрать_выдачу(row)
        if (
            saved.заказ_id != результат.заказ_id
            or saved.резерв_id != результат.резерв_id
            or saved.ключ_идемпотентности != результат.ключ_идемпотентности
        ):
            raise КонфликтРезервирования("Результат выдачи не совпадает с сохранённым intent")
        if saved.состояние == результат.состояние:
            return False
        if saved.состояние is not исходное_состояние:
            raise КонфликтРезервирования("Терминальный результат выдачи нельзя переопределить")

        if исходное_состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ:
            исходное_состояние_заказа = СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
            исходное_состояние_резерва = "reserved"
        else:
            исходное_состояние_заказа = СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
            исходное_состояние_резерва = "manual_review"

        if результат.состояние is СостояниеВыдачи.ВЫПОЛНЕНА:
            order_state = СостояниеЗаказа.ВЫДАН
            reservation_state = "consumed"
            unit_state = "consumed"
            action = (
                "delivery_confirmed" if исходное_состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
                else "delivery_reconciled_confirmed"
            )
        elif результат.состояние is СостояниеВыдачи.НЕИЗВЕСТНО:
            order_state = СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
            reservation_state = "manual_review"
            unit_state = "manual_review"
            action = "delivery_uncertain"
        else:
            order_state = СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
            reservation_state = "manual_review"
            unit_state = "manual_review"
            action = (
                "delivery_manual_review" if исходное_состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
                else "delivery_reconciled_failed"
            )

        reserve_info = connection.execute(
            "SELECT unit_count, state FROM reservations WHERE reservation_id = ?",
            (saved.резерв_id,),
        ).fetchone()
        if reserve_info is None or reserve_info["state"] != исходное_состояние_резерва:
            raise КонфликтРезервирования("Резерв выдачи изменился перед фиксацией результата")

        updated_delivery = connection.execute(
            "UPDATE delivery_attempts SET state = ? WHERE delivery_id = ? AND state = ?",
            (результат.состояние.value, результат.идентификатор, исходное_состояние.value),
        )
        updated_order = connection.execute(
            """UPDATE orders SET state = ? WHERE platform = ? AND order_id = ? AND state = ?""",
            (order_state.value, row["order_platform"], row["order_id"], исходное_состояние_заказа.value),
        )
        updated_reserve = connection.execute(
            "UPDATE reservations SET state = ? WHERE reservation_id = ? AND state = ?",
            (reservation_state, saved.резерв_id, исходное_состояние_резерва),
        )
        updated_units = connection.execute(
            "UPDATE inventory_units SET state = ? WHERE reservation_id = ? AND state = ?",
            (unit_state, saved.резерв_id, исходное_состояние_резерва),
        )
        if (
            updated_delivery.rowcount != 1
            or updated_order.rowcount != 1
            or updated_reserve.rowcount != 1
            or updated_units.rowcount != reserve_info["unit_count"]
        ):
            raise ОшибкаТорговогоХранилища("Состояние заказа или физического резерва расходится с выдачей")
        audit_details: dict[str, object] = {
            "delivery_id": saved.идентификатор,
            "reservation_id": saved.резерв_id,
        }
        if данные_сверки is not None:
            audit_details.update(данные_сверки)
        self._аудит(
            connection,
            row["order_platform"],
            row["order_id"],
            action,
            audit_details,
        )
        return True

    def зафиксировать_результат_выдачи(self, результат: Выдача) -> bool:
        if not isinstance(результат, Выдача) or результат.состояние not in {
            СостояниеВыдачи.ВЫПОЛНЕНА,
            СостояниеВыдачи.НЕИЗВЕСТНО,
            СостояниеВыдачи.ОШИБКА,
            СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА,
        }:
            raise ValueError("Результат выдачи должен быть терминальным и проверенным")
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                "SELECT * FROM delivery_attempts WHERE delivery_id = ?",
                (результат.идентификатор,),
            ).fetchone()
            if row is None:
                raise ОшибкаТорговогоХранилища("Попытка выдачи не найдена")
            return self._применить_исход_выдачи(
                connection, row, результат, СостояниеВыдачи.ВЫПОЛНЯЕТСЯ,
            )

    def сверить_внешнюю_выдачу(
        self,
        delivery_id: str,
        provider: str,
        reference: str,
        result: СостояниеВыдачи,
        *,
        operator_id: int,
        evidence_source: str,
    ) -> bool:
        if not isinstance(result, СостояниеВыдачи) or result not in {
            СостояниеВыдачи.ВЫПОЛНЕНА,
            СостояниеВыдачи.ОШИБКА,
        }:
            raise ValueError("Результат ручной сверки должен подтверждать успех или отказ")
        safe_id = _идентификатор(delivery_id, "Идентификатор выдачи")
        safe_provider = _идентификатор(provider, "Идентификатор внешнего провайдера", maximum=64)
        safe_reference = _идентификатор(reference, "Внешняя ссылка выдачи", maximum=256)
        if (
            isinstance(operator_id, bool)
            or not isinstance(operator_id, int)
            or not 0 < operator_id < (1 << 63)
        ):
            raise ValueError("ID оператора ручной сверки задан некорректно")
        safe_evidence_source = _идентификатор(
            evidence_source, "Категория источника ручной сверки", maximum=64,
        )
        if safe_evidence_source not in _ИСТОЧНИКИ_РУЧНОЙ_СВЕРКИ:
            raise ValueError("Категория источника ручной сверки не поддерживается")
        with self._транзакция(запись=True) as connection:
            row = connection.execute(
                "SELECT * FROM delivery_attempts WHERE delivery_id = ?", (safe_id,)
            ).fetchone()
            if row is None:
                raise ОшибкаТорговогоХранилища("Попытка выдачи не найдена")
            saved = self._собрать_выдачу(row)
            if (saved.внешний_провайдер, saved.внешняя_ссылка) != (safe_provider, safe_reference):
                raise КонфликтРезервирования("Внешняя ссылка не совпадает с сохранённой выдачей")
            reconciliation = Выдача(
                saved.идентификатор,
                saved.заказ_id,
                saved.резерв_id,
                saved.ключ_идемпотентности,
                result,
                saved.внешний_провайдер,
                saved.внешняя_ссылка,
            )
            return self._применить_исход_выдачи(
                connection,
                row,
                reconciliation,
                СостояниеВыдачи.НЕИЗВЕСТНО,
                {
                    "operator_id": operator_id,
                    "evidence_source": safe_evidence_source,
                },
            )
    def восстановить_прерванные_выдачи(self) -> int:
        """Закрыть interrupted intent как unknown, не повторяя внешний вызов."""
        with self._транзакция(запись=True) as connection:
            rows = connection.execute(
                "SELECT * FROM delivery_attempts WHERE state = 'sending' ORDER BY delivery_id"
            ).fetchall()
            for row in rows:
                platform, order_id = row["order_platform"], row["order_id"]
                delivery_id, reserve_id = row["delivery_id"], row["reservation_id"]
                reserve = connection.execute(
                    "SELECT quantity, unit_count, state FROM reservations WHERE reservation_id = ?",
                    (reserve_id,),
                ).fetchone()
                order = connection.execute(
                    "SELECT state FROM orders WHERE platform = ? AND order_id = ?",
                    (platform, order_id),
                ).fetchone()
                if (
                    reserve is None
                    or reserve["state"] != "reserved"
                    or order is None
                    or order["state"] != СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value
                ):
                    raise ОшибкаТорговогоХранилища(
                        "Нельзя безопасно восстановить выдачу с несогласованным заказом или резервом"
                    )
                updated_delivery = connection.execute(
                    "UPDATE delivery_attempts SET state = 'unknown' WHERE delivery_id = ? AND state = 'sending'",
                    (delivery_id,),
                )
                updated_order = connection.execute(
                    "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
                    (СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value, platform, order_id),
                )
                updated_reserve = connection.execute(
                    "UPDATE reservations SET state = 'manual_review' WHERE reservation_id = ? AND state = 'reserved'",
                    (reserve_id,),
                )
                updated_units = connection.execute(
                    "UPDATE inventory_units SET state = 'manual_review' WHERE reservation_id = ? AND state = 'reserved'",
                    (reserve_id,),
                )
                if (
                    updated_delivery.rowcount != 1
                    or updated_order.rowcount != 1
                    or updated_reserve.rowcount != 1
                    or updated_units.rowcount != reserve["unit_count"]
                ):
                    raise ОшибкаТорговогоХранилища(
                        "Состояние заказа или складского резерва расходится при восстановлении выдачи"
                    )
                self._аудит(
                    connection,
                    platform,
                    order_id,
                    "delivery_recovered_as_unknown",
                    {"delivery_id": delivery_id, "reservation_id": reserve_id},
                )
            return len(rows)

    def _освободить_резерв_в_транзакции(
        self,
        connection: sqlite3.Connection,
        safe_id: str,
        подтверждённое_состояние: СостояниеЗаказа,
    ) -> Резерв:
        reserve = connection.execute(
            "SELECT * FROM reservations WHERE reservation_id = ?", (safe_id,)
        ).fetchone()
        if reserve is None:
            raise ОшибкаТорговогоХранилища("Резерв не найден")
        if reserve["state"] == "released":
            saved_order = connection.execute(
                "SELECT state FROM orders WHERE platform = ? AND order_id = ?",
                (reserve["order_platform"], reserve["order_id"]),
            ).fetchone()
            if saved_order is None or saved_order["state"] != подтверждённое_состояние.value:
                raise КонфликтРезервирования("Повторное подтверждение освобождения не совпадает")
            return self._собрать_резерв(connection, safe_id)
        if reserve["state"] != "reserved":
            raise КонфликтРезервирования("Освобождать можно только активный резерв")
        delivery = connection.execute(
            "SELECT state FROM delivery_attempts WHERE reservation_id = ?",
            (safe_id,),
        ).fetchone()
        if delivery is not None:
            raise КонфликтРезервирования(
                "Резерв с зарегистрированной выдачей нельзя освободить без сверки результата"
            )
        connection.execute(
            "UPDATE reservations SET state = 'released' WHERE reservation_id = ? AND state = 'reserved'",
            (safe_id,),
        )
        connection.execute(
            "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
            (
                подтверждённое_состояние.value,
                reserve["order_platform"],
                reserve["order_id"],
            ),
        )
        released_units = connection.execute(
            """UPDATE inventory_units SET state = 'available', reservation_id = NULL,
                   order_platform = NULL, order_id = NULL
               WHERE reservation_id = ? AND state = 'reserved'""",
            (safe_id,),
        ).rowcount
        if released_units != reserve["unit_count"]:
            raise ОшибкаТорговогоХранилища(
                "Количество освобождённых складских единиц не совпадает с резервом"
            )
        self._аудит(
            connection,
            reserve["order_platform"],
            reserve["order_id"],
            "reservation_released",
            {
                "reservation_id": safe_id,
                "quantity": reserve["quantity"],
                "confirmed_order_state": подтверждённое_состояние.value,
            },
        )
        return self._собрать_резерв(connection, safe_id)

    def освободить_резерв(
        self,
        резерв_id: str,
        *,
        подтверждённое_состояние: СостояниеЗаказа | None = None,
    ) -> Резерв:
        if подтверждённое_состояние not in {СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ}:
            raise КонфликтРезервирования(
                "Освобождение требует подтверждённого статуса отмены или возврата"
            )
        safe_id = _идентификатор(резерв_id, "Идентификатор резерва")
        with self._транзакция(запись=True) as connection:
            return self._освободить_резерв_в_транзакции(
                connection, safe_id, подтверждённое_состояние,
            )

    def сохранить_возврат_и_освободить_резерв(
        self,
        заказ: Заказ,
        *,
        ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие,
    ) -> bool:
        """Атомарно сохранить подтверждённый возврат и освободить безопасный резерв.

        Отказывает, если claim устарел, CAS не совпал или для заказа уже
        зарегистрирована попытка выдачи. При отсутствии операционного резерва
        сохраняет только внешний снимок возврата.
        """
        if not isinstance(заказ, Заказ) or заказ.состояние is not СостояниеЗаказа.ВОЗВРАТ:
            raise ValueError("Для операции требуется заказ в подтверждённом состоянии возврата")
        for value, label, maximum in (
            (заказ.площадка, "Площадка заказа", 256),
            (заказ.идентификатор, "Идентификатор заказа", 256),
            (заказ.товар_id, "Идентификатор товара", 256),
            (заказ.ключ_идемпотентности, "Ключ идемпотентности", 512),
        ):
            _идентификатор(value, label, maximum=maximum)
        if ожидаемая_ревизия is not None and (
            isinstance(ожидаемая_ревизия, bool)
            or not isinstance(ожидаемая_ревизия, int)
            or ожидаемая_ревизия < 1
        ):
            raise ValueError("Ожидаемая ревизия должна быть положительным целым числом или None")
        if (
            not isinstance(требуемый_claim, ТорговоеСобытие)
            or not требуемый_claim.claim_token
            or требуемый_claim.источник != заказ.площадка
            or требуемый_claim.заказ_id != заказ.идентификатор
        ):
            raise ValueError("Claim должен принадлежать возвращённому заказу и содержать fencing token")

        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            claim = connection.execute(
                """SELECT state, claim_token, lease_until FROM marketplace_events
                   WHERE source = ? AND event_id = ?""",
                (требуемый_claim.источник, требуемый_claim.идентификатор),
            ).fetchone()
            if (
                claim is None
                or claim["state"] != "processing"
                or claim["claim_token"] != требуемый_claim.claim_token
                or claim["lease_until"] is None
                or claim["lease_until"] <= now
            ):
                return False

            snapshot = connection.execute(
                "SELECT * FROM marketplace_order_snapshots WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if snapshot is None:
                if ожидаемая_ревизия is not None:
                    return False
            else:
                if (snapshot["product_id"], snapshot["quantity"], snapshot["idempotency_key"]) != (
                    заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности,
                ):
                    raise КонфликтРезервирования("Конфликт идентичности возвращённого снимка")
                if snapshot["revision"] != ожидаемая_ревизия:
                    return False

            saved_order = connection.execute(
                "SELECT * FROM orders WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            saved_reservation = connection.execute(
                "SELECT * FROM reservations WHERE order_platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if (saved_order is None) != (saved_reservation is None):
                raise КонфликтРезервирования("Операционный заказ и резерв не совпадают при возврате")
            if saved_order is not None:
                if (
                    saved_order["product_id"] != заказ.товар_id
                    or saved_order["quantity"] != заказ.количество
                    or saved_order["idempotency_key"] != заказ.ключ_идемпотентности
                    or saved_reservation["product_id"] != заказ.товар_id
                    or saved_reservation["quantity"] != заказ.количество
                    or (saved_reservation["unit_count"] != заказ.количество and not (
                        заказ.площадка == "Playerok"
                        and заказ.количество <= saved_reservation["unit_count"] <= _МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ
                        and saved_reservation["unit_count"] % заказ.количество == 0
                    ))
                ):
                    raise КонфликтРезервирования("Операционный резерв не совпадает с возвращённым заказом")
                if saved_reservation["state"] == "released":
                    if saved_order["state"] != заказ.состояние.value:
                        raise КонфликтРезервирования("Повторный возврат не совпадает с резервом")
                else:
                    if saved_reservation["state"] != "reserved":
                        raise КонфликтРезервирования("Возврат с использованным резервом требует сверки")
                    if saved_order["state"] != СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value:
                        raise КонфликтРезервирования(
                            "Заказ вне активного состояния резерва требует ручной сверки"
                        )
                    delivery = connection.execute(
                        "SELECT 1 FROM delivery_attempts WHERE reservation_id = ?",
                        (saved_reservation["reservation_id"],),
                    ).fetchone()
                    if delivery is not None:
                        raise КонфликтРезервирования(
                            "Возврат после регистрации выдачи требует ручной сверки"
                        )
                    self._освободить_резерв_в_транзакции(
                        connection,
                        saved_reservation["reservation_id"],
                        СостояниеЗаказа.ВОЗВРАТ,
                    )

            if snapshot is None:
                connection.execute(
                    """INSERT INTO marketplace_order_snapshots
                       (platform, order_id, product_id, quantity, state, idempotency_key, revision)
                       VALUES (?, ?, ?, ?, ?, ?, 1)""",
                    (заказ.площадка, заказ.идентификатор, заказ.товар_id, заказ.количество,
                     заказ.состояние.value, заказ.ключ_идемпотентности),
                )
                revision = 1
                action = "marketplace_snapshot_created"
            elif snapshot["state"] != заказ.состояние.value:
                revision = snapshot["revision"] + 1
                connection.execute(
                    """UPDATE marketplace_order_snapshots SET state = ?, revision = ?
                       WHERE platform = ? AND order_id = ? AND revision = ?""",
                    (заказ.состояние.value, revision, заказ.площадка, заказ.идентификатор,
                     ожидаемая_ревизия),
                )
                action = "marketplace_snapshot_updated"
            else:
                revision = snapshot["revision"]
                action = None
            if action is not None:
                payload = {"state": заказ.состояние.value, "revision": revision}
                if action == "marketplace_snapshot_updated":
                    payload["from"] = snapshot["state"]
                self._аудит(connection, заказ.площадка, заказ.идентификатор, action, payload)
            return True

    def аудит_заказа(self, площадка: str, заказ_id: str) -> tuple[str, ...]:
        safe_platform = _идентификатор(площадка, "Площадка")
        safe_order_id = _идентификатор(заказ_id, "Идентификатор заказа")
        with self._транзакция() as connection:
            rows = connection.execute(
                """SELECT action FROM audit_log WHERE order_platform = ? AND order_id = ?
                   ORDER BY audit_id""",
                (safe_platform, safe_order_id),
            ).fetchall()
        return tuple(row["action"] for row in rows)

    def проверить_целостность(self) -> ОтчётЦелостности:
        errors: list[str] = []
        try:
            with self._транзакция() as connection:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version != _ВЕРСИЯ_СХЕМЫ:
                    errors.append("неподдерживаемая версия схемы")
                for row in connection.execute("PRAGMA integrity_check").fetchall():
                    if row[0] != "ok":
                        errors.append("ошибка физической целостности SQLite")
                if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    errors.append("нарушена ссылка внешнего ключа")
                errors.extend(проверить_связи_торгового_ядра(connection))
        except sqlite3.DatabaseError:
            errors.append("база недоступна или повреждена")
            version = -1
        return ОтчётЦелостности(not errors, tuple(errors), version)


def проверить_связи_торгового_ядра(connection: sqlite3.Connection) -> list[str]:
    """Проверить связи данных текущей схемы в соединении с sqlite3.Row."""
    errors: list[str] = []
    if connection.execute(
        """SELECT 1 FROM reservations r
           LEFT JOIN reservation_units ru ON ru.reservation_id = r.reservation_id
           GROUP BY r.reservation_id
           HAVING COUNT(ru.unit_id) != r.unit_count LIMIT 1"""
    ).fetchone() is not None:
        errors.append("количество единиц не совпадает с резервом")
    if connection.execute(
        """SELECT 1 FROM inventory_units u
           LEFT JOIN reservations r ON r.reservation_id = u.reservation_id
           LEFT JOIN reservation_units ru
               ON ru.reservation_id = u.reservation_id AND ru.unit_id = u.unit_id
           WHERE u.state IN ('reserved', 'manual_review', 'consumed') AND (
               r.reservation_id IS NULL
               OR r.order_platform != u.order_platform OR r.order_id != u.order_id
               OR ru.unit_id IS NULL
               OR (u.state = 'reserved' AND r.state != 'reserved')
               OR (u.state = 'manual_review' AND r.state != 'manual_review')
               OR (u.state = 'consumed' AND r.state != 'consumed')
           ) LIMIT 1"""
    ).fetchone() is not None:
        errors.append("обособленная единица резерва или выдачи")
    if connection.execute(
        """SELECT 1 FROM inventory_units
           WHERE state = 'available' AND (
               reservation_id IS NOT NULL OR order_platform IS NOT NULL OR order_id IS NOT NULL
           ) LIMIT 1"""
    ).fetchone() is not None:
        errors.append("свободная единица связана с резервом")
    if connection.execute(
        """SELECT 1 FROM delivery_attempts d
           JOIN orders o ON o.platform = d.order_platform AND o.order_id = d.order_id
           JOIN reservations r ON r.reservation_id = d.reservation_id
           WHERE
               (d.state = 'sending' AND (
                   o.state != 'reserved' OR r.state != 'reserved'
               ))
               OR (d.state = 'delivered' AND (
                   o.state != 'delivered' OR r.state != 'consumed'
               ))
               OR (d.state = 'unknown' AND (
                   o.state != 'delivery_uncertain' OR r.state != 'manual_review'
               ))
               OR (d.state IN ('failed', 'manual_review') AND (
                   o.state != 'manual_review' OR r.state != 'manual_review'
               )) LIMIT 1"""
    ).fetchone() is not None:
        errors.append("состояние выдачи расходится с заказом или резервом")
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'supplier_stock_receipts'"
    ).fetchone() is None:
        errors.append("отсутствует таблица квитанций поступлений")
    imports = connection.execute(
        """SELECT supplier_id, supplier_order_id, product_id, quantity, units_sha256
           FROM supplier_inventory_imports ORDER BY supplier_id, supplier_order_id"""
    ).fetchall()
    for receipt in imports:
        units = connection.execute(
            """SELECT link.unit_id, inventory.product_id
               FROM supplier_inventory_import_units link
               LEFT JOIN inventory_units inventory ON inventory.unit_id = link.unit_id
               WHERE link.supplier_id = ? AND link.supplier_order_id = ?
               ORDER BY link.unit_id""",
            (receipt["supplier_id"], receipt["supplier_order_id"]),
        ).fetchall()
        unit_ids = [row["unit_id"] for row in units]
        if (
            len(unit_ids) != receipt["quantity"]
            or any(row["product_id"] != receipt["product_id"] for row in units)
            or _хеш_единиц(unit_ids) != receipt["units_sha256"]
        ):
            errors.append("состав поставки расходится с общим складом")
            break
    if connection.execute(
        """SELECT 1 FROM supplier_inventory_imports receipt
           WHERE (receipt.delivery_key_id IS NULL) != (receipt.delivery_hmac IS NULL)
              OR (receipt.delivery_key_id IS NOT NULL AND (
                  length(receipt.delivery_hmac) != 32
                  OR (SELECT COUNT(*) FROM supplier_inventory_import_units link
                      JOIN supplier_delivery_materials material
                        ON material.unit_id = link.unit_id
                      WHERE link.supplier_id = receipt.supplier_id
                        AND link.supplier_order_id = receipt.supplier_order_id
                        AND material.key_id = receipt.delivery_key_id) != receipt.quantity
                  OR (SELECT COUNT(DISTINCT material.ordinal)
                      FROM supplier_inventory_import_units link
                      JOIN supplier_delivery_materials material
                        ON material.unit_id = link.unit_id
                      WHERE link.supplier_id = receipt.supplier_id
                        AND link.supplier_order_id = receipt.supplier_order_id) != receipt.quantity
                  OR (SELECT MIN(material.ordinal)
                      FROM supplier_inventory_import_units link
                      JOIN supplier_delivery_materials material
                        ON material.unit_id = link.unit_id
                      WHERE link.supplier_id = receipt.supplier_id
                        AND link.supplier_order_id = receipt.supplier_order_id) != 0
                  OR (SELECT MAX(material.ordinal)
                      FROM supplier_inventory_import_units link
                      JOIN supplier_delivery_materials material
                        ON material.unit_id = link.unit_id
                      WHERE link.supplier_id = receipt.supplier_id
                        AND link.supplier_order_id = receipt.supplier_order_id) != receipt.quantity - 1
              ))
              OR (receipt.delivery_key_id IS NULL AND EXISTS(
                  SELECT 1 FROM supplier_inventory_import_units link
                  JOIN supplier_delivery_materials material ON material.unit_id = link.unit_id
                  WHERE link.supplier_id = receipt.supplier_id
                    AND link.supplier_order_id = receipt.supplier_order_id
              )) LIMIT 1"""
    ).fetchone() is not None:
        errors.append("защищённое содержимое поставки неполно или привязано неверно")
    if connection.execute(
        """SELECT 1 FROM supplier_inventory_import_units link
           JOIN supplier_inventory_imports receipt
             ON receipt.supplier_id = link.supplier_id
            AND receipt.supplier_order_id = link.supplier_order_id
           LEFT JOIN supplier_delivery_materials material ON material.unit_id = link.unit_id
           WHERE receipt.delivery_key_id IS NOT NULL AND material.unit_id IS NULL
           LIMIT 1"""
    ).fetchone() is not None:
        errors.append("у защищённой единицы отсутствует зашифрованное содержимое")
    return errors


def проверить_миграцию_снимка_ядра(source: sqlite3.Connection) -> None:
    """Проверить старый снимок штатной миграцией только в памяти."""
    version = int(source.execute("PRAGMA user_version").fetchone()[0])
    if not 1 <= version < ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
        raise ОшибкаТорговогоХранилища("Версия снимка ядра не поддерживается")
    проверить_объекты_снимка_ядра(source)
    with SQLiteТорговоеХранилище(":memory:") as store:
        source.backup(store._memory_anchor)
        store._schema_ready = False
        store._применить_миграции()
        if not store.проверить_целостность().здорово:
            raise ОшибкаТорговогоХранилища("Связи снимка ядра нарушены после миграции")


def проверить_объекты_снимка_ядра(source: sqlite3.Connection) -> None:
    """Не разрешать исполняемые объекты чужой схемы в восстановленном ядре."""
    if any(row[2] in ("virtual", "shadow", "view") for row in source.execute("PRAGMA table_list")):
        raise ОшибкаТорговогоХранилища("Снимок ядра содержит неподдерживаемые объекты")
    if source.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger' LIMIT 1").fetchone():
        raise ОшибкаТорговогоХранилища("Снимок ядра содержит неподдерживаемые объекты")
