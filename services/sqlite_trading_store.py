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
from pathlib import Path
import re
import sqlite3
import time
from collections.abc import Iterable, Iterator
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


_ВЕРСИЯ_СХЕМЫ = 10
_МАКСИМАЛЬНЫЙ_ТАЙМАУТ_СЕК = 300
_МАКСИМАЛЬНЫЙ_TTL_INBOX_СЕК = 3600
_МАКСИМУМ_ЕДИНИЦ_ЗА_РАЗ = 10_000
_ИДЕНТИФИКАТОР_АУДИТОРА = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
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
    ) -> None:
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
        self.путь.parent.mkdir(parents=True, exist_ok=True)
        self._применить_миграции()

    def _подключиться(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.путь,
            timeout=self.timeout,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {max(1, int(self.timeout * 1000))}")
        return connection

    @contextmanager
    def _транзакция(self, *, запись: bool = False) -> Iterator[sqlite3.Connection]:
        connection = self._подключиться()
        try:
            connection.execute("BEGIN IMMEDIATE" if запись else "BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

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
            if version == _ВЕРСИЯ_СХЕМЫ:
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
        """Атомарно добавить доставленный пакет; точный повтор возвращает False."""
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        product_id = _идентификатор(товар_id, "Идентификатор товара")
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
        self,
        поставщик_id: str,
        заказ_поставщика_id: str,
        товар_id: str,
        ключ_id: str,
        material_hmac: bytes,
        шифрованные_единицы: Iterable[tuple[str, bytes, bytes]],
    ) -> bool:
        """Атомарно добавить непрозрачные ID и AES-GCM данные партии."""
        supplier_id = _идентификатор(поставщик_id, "Идентификатор поставщика", maximum=128)
        supplier_order_id = _идентификатор(
            заказ_поставщика_id, "Идентификатор заказа поставщика", maximum=128,
        )
        product_id = _идентификатор(товар_id, "Идентификатор товара")
        safe_key_id = _идентификатор(ключ_id, "Версия ключа", maximum=128)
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
                "supplier_delivery_material_imported",
                {"product_id": product_id, "quantity": len(records)},
            )
            return True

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
                """SELECT r.order_platform, r.order_id, r.quantity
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
        if len(rows) != reserve["quantity"]:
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

    def принять_оплаченный_заказ(self, заказ: Заказ) -> bool:
        """Идемпотентно записать подтверждённую оплату без резерва/выдачи.

        Возвращает True только при создании новой записи. Повтор с той же
        неизменяемой идентичностью безопасен даже если заказ уже продвинут
        оператором до другого состояния.
        """
        if not isinstance(заказ, Заказ) or заказ.состояние is not СостояниеЗаказа.ОПЛАЧЕН:
            raise КонфликтРезервирования("В ядро можно принять только нормализованный оплаченный заказ")
        for value, label, maximum in (
            (заказ.площадка, "Площадка заказа", 256),
            (заказ.идентификатор, "Идентификатор заказа", 256),
            (заказ.товар_id, "Идентификатор товара", 256),
            (заказ.ключ_идемпотентности, "Ключ идемпотентности", 512),
        ):
            _идентификатор(value, label, maximum=maximum)
        with self._транзакция(запись=True) as connection:
            return self._принять_оплаченный_заказ_в_транзакции(connection, заказ)

    def _принять_оплаченный_заказ_в_транзакции(
        self, connection: sqlite3.Connection, заказ: Заказ,
    ) -> bool:
        existing = connection.execute(
            "SELECT product_id, quantity, idempotency_key FROM orders "
            "WHERE platform = ? AND order_id = ?",
            (заказ.площадка, заказ.идентификатор),
        ).fetchone()
        identity = (заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности)
        if existing is not None:
            if (existing["product_id"], existing["quantity"], existing["idempotency_key"]) != identity:
                raise КонфликтРезервирования("Повторный оплаченный заказ расходится с сохранённой идентичностью")
            return False
        try:
            connection.execute(
                """INSERT INTO orders(platform, order_id, product_id, quantity, state, idempotency_key)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (заказ.площадка, заказ.идентификатор, заказ.товар_id, заказ.количество,
                 заказ.состояние.value, заказ.ключ_идемпотентности),
            )
        except sqlite3.IntegrityError as exc:
            raise КонфликтРезервирования("Ключ идемпотентности уже связан с другим заказом") from exc
        self._аудит(
            connection, заказ.площадка, заказ.идентификатор,
            "paid_order_ingested", {"product_id": заказ.товар_id, "quantity": заказ.количество},
        )
        return True

    def синхронизировать_терминальный_статус_без_резерва(self, заказ: Заказ) -> bool:
        """Обновить статус принятого заказа только до любого резерва/выдачи."""
        допустимые = {
            СостояниеЗаказа.ОТМЕНЁН,
            СостояниеЗаказа.ВОЗВРАТ,
            СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
        }
        if not isinstance(заказ, Заказ) or заказ.состояние not in допустимые:
            raise КонфликтРезервирования("Для синхронизации разрешён только конечный статус заказа")
        for value, label, maximum in (
            (заказ.площадка, "Площадка заказа", 256),
            (заказ.идентификатор, "Идентификатор заказа", 256),
            (заказ.товар_id, "Идентификатор товара", 256),
            (заказ.ключ_идемпотентности, "Ключ идемпотентности", 512),
        ):
            _идентификатор(value, label, maximum=maximum)
        with self._транзакция(запись=True) as connection:
            return self._синхронизировать_терминальный_статус_в_транзакции(connection, заказ)

    def _синхронизировать_терминальный_статус_в_транзакции(
        self, connection: sqlite3.Connection, заказ: Заказ,
    ) -> bool:
        existing = connection.execute(
            "SELECT product_id, quantity, idempotency_key, state FROM orders "
            "WHERE platform = ? AND order_id = ?",
            (заказ.площадка, заказ.идентификатор),
        ).fetchone()
        if existing is None:
            return True
        if (existing["product_id"], existing["quantity"], existing["idempotency_key"]) != (
            заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности,
        ):
            raise КонфликтРезервирования("Терминальное событие расходится с идентичностью заказа")
        previous = СостояниеЗаказа(existing["state"])
        if previous is заказ.состояние:
            return True
        if previous is not СостояниеЗаказа.ОПЛАЧЕН:
            raise КонфликтРезервирования("Изменение статуса разрешено только для ещё не обработанного заказа")
        reserved = connection.execute(
            "SELECT 1 FROM reservations WHERE order_platform = ? AND order_id = ? LIMIT 1",
            (заказ.площадка, заказ.идентификатор),
        ).fetchone()
        attempted = connection.execute(
            "SELECT 1 FROM delivery_attempts WHERE order_platform = ? AND order_id = ? LIMIT 1",
            (заказ.площадка, заказ.идентификатор),
        ).fetchone()
        if reserved is not None or attempted is not None:
            raise КонфликтРезервирования("У заказа уже был резерв или запуск выдачи; нужна ручная проверка")
        connection.execute(
            "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
            (заказ.состояние.value, заказ.площадка, заказ.идентификатор),
        )
        self._аудит(
            connection, заказ.площадка, заказ.идентификатор,
            "marketplace_terminal_status_synced",
            {"from": previous.value, "to": заказ.состояние.value},
        )
        return True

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
    ) -> bool:
        """CAS-сохраняет монотонное состояние внешнего заказа без резервирования."""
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

        with self._транзакция(запись=True) as connection:
            return self._сохранить_снимок_заказа_в_транзакции(
                connection, заказ, ожидаемая_ревизия=ожидаемая_ревизия,
            )

    def _сохранить_снимок_заказа_в_транзакции(
        self,
        connection: sqlite3.Connection,
        заказ: Заказ,
        *,
        ожидаемая_ревизия: int | None,
        подтверждение_площадки: bool = False,
    ) -> bool:
        transitions = {
            СостояниеЗаказа.НОВЫЙ: {СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, СостояниеЗаказа.ОПЛАЧЕН},
            СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ: {СостояниеЗаказа.ОПЛАЧЕН},
            СостояниеЗаказа.ОПЛАЧЕН: {
                СостояниеЗаказа.В_ОБРАБОТКЕ, СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
                СостояниеЗаказа.ВЫДАН,
            },
            СостояниеЗаказа.В_ОБРАБОТКЕ: {СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, СостояниеЗаказа.ВЫДАЁТСЯ},
            СостояниеЗаказа.РЕЗЕРВ_СОЗДАН: {СостояниеЗаказа.ВЫДАЁТСЯ},
            СостояниеЗаказа.ВЫДАЁТСЯ: {СостояниеЗаказа.ВЫДАН},
            СостояниеЗаказа.ВЫДАН: {СостояниеЗаказа.ЗАВЕРШЁН},
        }
        if подтверждение_площадки:
            transitions[СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ].add(СостояниеЗаказа.ЗАВЕРШЁН)
            transitions[СостояниеЗаказа.ОПЛАЧЕН].add(СостояниеЗаказа.ЗАВЕРШЁН)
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
        if previous is заказ.состояние:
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

    def сохранить_снимок_и_применить_playerok_событие(
        self,
        событие: ТорговоеСобытие,
        заказ: Заказ,
        *,
        ожидаемая_ревизия: int | None,
        принимать_оплаченные_заказы: bool,
    ) -> bool:
        """Проверить claim, обновить снимок и применить разрешённое состояние атомарно."""
        if (
            not isinstance(событие, ТорговоеСобытие)
            or событие.источник != "Playerok"
            or not событие.claim_token
            or not isinstance(заказ, Заказ)
            or заказ.площадка != "Playerok"
            or событие.заказ_id != заказ.идентификатор
            or not isinstance(принимать_оплаченные_заказы, bool)
        ):
            raise ValueError("Для атомарной сверки требуется заявленное событие Playerok и его заказ")
        if ожидаемая_ревизия is not None and (
            isinstance(ожидаемая_ревизия, bool)
            or not isinstance(ожидаемая_ревизия, int)
            or ожидаемая_ревизия < 1
        ):
            raise ValueError("Ожидаемая ревизия должна быть положительным целым числом или None")

        paid_events = {"item_paid:paid", "new_deal:paid", "deal_status_changed:paid"}
        rollback_events = {
            "deal_rolled_back:rolled_back", "deal_status_changed:rolled_back",
        }
        confirmation_events = {
            "deal_confirmed:confirmed", "deal_confirmed_automatically:confirmed",
            "deal_status_changed:confirmed",
        }
        problem_events = {
            "deal_has_problem:problem", "deal_problem_resolved:problem_resolved",
            "deal_status_changed:problem", "deal_status_changed:problem_resolved",
        }
        event_states = {
            **{event: {СостояниеЗаказа.ОПЛАЧЕН} for event in paid_events},
            "item_sent:sent": {СостояниеЗаказа.ВЫДАН},
            "deal_status_changed:sent": {СостояниеЗаказа.ВЫДАН},
            "deal_confirmed:confirmed": {СостояниеЗаказа.ЗАВЕРШЁН},
            "deal_confirmed_automatically:confirmed": {СостояниеЗаказа.ЗАВЕРШЁН},
            "deal_status_changed:confirmed": {СостояниеЗаказа.ЗАВЕРШЁН},
            **{event: {СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ}
               for event in rollback_events},
            **{event: {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА} for event in problem_events},
        }
        if событие.тип in event_states and заказ.состояние not in event_states[событие.тип]:
            raise КонфликтРезервирования("Тип события Playerok не совпадает с состоянием заказа")
        with self._транзакция(запись=True) as connection:
            now = self._текущее_время()
            claim = connection.execute(
                """SELECT state, claim_token, lease_until, order_id, event_type, idempotency_key
                   FROM marketplace_events WHERE source = ? AND event_id = ?""",
                (событие.источник, событие.идентификатор),
            ).fetchone()
            if (
                claim is None
                or claim["state"] != "processing"
                or claim["claim_token"] != событие.claim_token
                or claim["lease_until"] is None
                or claim["lease_until"] <= now
                or claim["order_id"] != событие.заказ_id
                or claim["event_type"] != событие.тип
                or claim["idempotency_key"] != событие.ключ_идемпотентности
            ):
                return False
            snapshot = connection.execute(
                "SELECT revision FROM marketplace_order_snapshots WHERE platform = ? AND order_id = ?",
                (заказ.площадка, заказ.идентификатор),
            ).fetchone()
            if snapshot is None:
                if ожидаемая_ревизия is not None:
                    return False
            elif (
                ожидаемая_ревизия is None
                or snapshot["revision"] != ожидаемая_ревизия
            ):
                # Для operational apply любое несовпадение CAS — проигранная гонка,
                # даже если другой consumer уже записал тот же статус.
                return False
            if not self._сохранить_снимок_заказа_в_транзакции(
                connection, заказ, ожидаемая_ревизия=ожидаемая_ревизия,
                подтверждение_площадки=событие.тип in confirmation_events,
            ):
                return False

            if not принимать_оплаченные_заказы:
                return True
            if событие.тип in paid_events and заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН:
                self._принять_оплаченный_заказ_в_транзакции(connection, заказ)
            elif событие.тип in rollback_events and заказ.состояние in {
                СостояниеЗаказа.ОТМЕНЁН,
                СостояниеЗаказа.ВОЗВРАТ,
            }:
                if заказ.состояние is СостояниеЗаказа.ВОЗВРАТ:
                    reserve = connection.execute(
                        """SELECT reservation_id, product_id, quantity, order_platform, order_id
                           FROM reservations WHERE order_platform = ? AND order_id = ?""",
                        (заказ.площадка, заказ.идентификатор),
                    ).fetchone()
                    if reserve is not None:
                        operational = connection.execute(
                            """SELECT product_id, quantity, idempotency_key FROM orders
                               WHERE platform = ? AND order_id = ?""",
                            (заказ.площадка, заказ.идентификатор),
                        ).fetchone()
                        expected_identity = (
                            заказ.товар_id, заказ.количество, заказ.ключ_идемпотентности,
                        )
                        if (
                            reserve["order_platform"] != заказ.площадка
                            or reserve["order_id"] != заказ.идентификатор
                            or (reserve["product_id"], reserve["quantity"])
                            != expected_identity[:2]
                            or operational is None
                            or (operational["product_id"], operational["quantity"],
                                operational["idempotency_key"]) != expected_identity
                        ):
                            raise КонфликтРезервирования(
                                "Резерв не совпадает с идентичностью отменяемого заказа"
                            )
                        self._освободить_резерв_в_транзакции(
                            connection, reserve["reservation_id"], заказ.состояние,
                        )
                    else:
                        self._синхронизировать_терминальный_статус_в_транзакции(connection, заказ)
                else:
                    self._синхронизировать_терминальный_статус_в_транзакции(connection, заказ)
            elif событие.тип in problem_events and заказ.состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА:
                self._синхронизировать_терминальный_статус_в_транзакции(connection, заказ)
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
                        заказ.площадка,
                        заказ.идентификатор,
                        заказ.товар_id,
                        заказ.количество,
                        заказ.состояние.value,
                        заказ.ключ_идемпотентности,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise КонфликтРезервирования("Заказ или ключ идемпотентности уже используется") from exc

            units = connection.execute(
                """SELECT unit_id FROM inventory_units
                   WHERE product_id = ? AND state = 'available'
                   ORDER BY unit_id LIMIT ?""",
                (заказ.товар_id, количество_единиц),
            ).fetchall()
            if len(units) < количество_единиц:
                raise НедостаточноЕдиниц("Недостаточно свободных единиц для резерва")
            unit_ids = tuple(row["unit_id"] for row in units)
            try:
                connection.execute(
                    """INSERT INTO reservations(
                           reservation_id, order_platform, order_id, product_id,
                           quantity, state, unit_count
                       ) VALUES (?, ?, ?, ?, ?, 'reserved', ?)""",
                    (
                        reservation_id, заказ.площадка, заказ.идентификатор,
                        заказ.товар_id, количество_единиц, количество_единиц,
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
                connection,
                заказ.площадка,
                заказ.идентификатор,
                "reservation_created",
                {"product_id": заказ.товар_id, "quantity": количество_единиц},
            )
            return self._собрать_резерв(connection, reservation_id)

    def зарезервировать_точные_единицы(
        self,
        заказ: Заказ,
        резерв_id: str,
        unit_ids: Iterable[str],
    ) -> Резерв:
        """Атомарно закрепить конкретные складские ID для составного заказа."""
        if not isinstance(заказ, Заказ):
            raise ValueError("Требуется нормализованный заказ")
        _идентификатор(заказ.площадка, "Площадка заказа")
        _идентификатор(заказ.идентификатор, "Идентификатор заказа")
        _идентификатор(заказ.товар_id, "Идентификатор товара")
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
                    "SELECT state FROM inventory_units WHERE unit_id = ?", (unit_id,)
                ).fetchone()
                if row is None or row["state"] != "available":
                    raise НедостаточноЕдиниц(
                        "Одна или несколько точных складских единиц недоступны для резерва"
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
                       WHERE unit_id = ? AND state = 'available'""",
                    (reservation_id, заказ.площадка, заказ.идентификатор, unit_id),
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

    def сводка_очереди(self, источник: str) -> dict[str, int]:
        """Вернуть агрегатные счётчики inbox без чтения содержимого событий."""
        safe_source = _идентификатор(источник, "Источник события")
        with self._транзакция() as connection:
            now = self._текущее_время()
            row = connection.execute(
                """SELECT
                       COALESCE(SUM(CASE WHEN state = 'pending' AND available_at <= ? THEN 1 ELSE 0 END), 0) AS ready,
                       COALESCE(SUM(CASE WHEN state = 'pending' AND available_at > ? THEN 1 ELSE 0 END), 0) AS delayed,
                       COALESCE(SUM(CASE WHEN state = 'processing' THEN 1 ELSE 0 END), 0) AS processing,
                       COALESCE(SUM(CASE WHEN state = 'manual_review' THEN 1 ELSE 0 END), 0) AS manual_review
                   FROM marketplace_events WHERE source = ?""",
                (now, now, safe_source),
            ).fetchone()
        return {
            "готово": int(row["ready"]),
            "отложено": int(row["delayed"]),
            "обрабатывается": int(row["processing"]),
            "ручная_проверка": int(row["manual_review"]),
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
        self, источник: str, event_id: str, *, claim_token: str,
    ) -> bool:
        return self._перевести_событие(
            источник, event_id, claim_token, "manual_review", "marketplace_event_manual_review"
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
                {"state": target_state},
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
    ) -> tuple[Выдача, bool]:
        """Создать durable intent; bool разрешает только первый вызов адаптера."""
        if not isinstance(заказ, Заказ):
            raise ValueError("Требуется нормализованный заказ")
        safe_key = _идентификатор(ключ_идемпотентности, "Ключ выдачи", maximum=512)
        safe_reserve_id = _идентификатор(резерв_id, "Идентификатор резерва")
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

            saved_order = connection.execute(
                """SELECT product_id, quantity, state FROM orders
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
        )

    def получить_выдачу(self, delivery_id: str) -> Выдача | None:
        safe_id = _идентификатор(delivery_id, "Идентификатор выдачи")
        with self._транзакция() as connection:
            row = connection.execute(
                "SELECT * FROM delivery_attempts WHERE delivery_id = ?", (safe_id,)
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
            saved = self._собрать_выдачу(row)
            if (
                saved.заказ_id != результат.заказ_id
                or saved.резерв_id != результат.резерв_id
                or saved.ключ_идемпотентности != результат.ключ_идемпотентности
            ):
                raise КонфликтРезервирования("Результат выдачи не совпадает с сохранённым intent")
            if saved.состояние == результат.состояние:
                return False
            if saved.состояние is not СостояниеВыдачи.ВЫПОЛНЯЕТСЯ:
                raise КонфликтРезервирования("Терминальный результат выдачи нельзя переопределить")

            platform, order_id = row["order_platform"], row["order_id"]
            if результат.состояние is СостояниеВыдачи.ВЫПОЛНЕНА:
                order_state = СостояниеЗаказа.ВЫДАН
                reservation_state = "consumed"
                unit_state = "consumed"
                action = "delivery_confirmed"
            elif результат.состояние is СостояниеВыдачи.НЕИЗВЕСТНО:
                order_state = СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
                reservation_state = "manual_review"
                unit_state = "manual_review"
                action = "delivery_uncertain"
            else:
                order_state = СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
                reservation_state = "manual_review"
                unit_state = "manual_review"
                action = "delivery_manual_review"

            reserve_info = connection.execute(
                "SELECT quantity, state FROM reservations WHERE reservation_id = ?",
                (saved.резерв_id,),
            ).fetchone()
            if reserve_info is None or reserve_info["state"] != "reserved":
                raise КонфликтРезервирования("Активный резерв выдачи изменился")

            updated_delivery = connection.execute(
                "UPDATE delivery_attempts SET state = ? WHERE delivery_id = ? AND state = 'sending'",
                (результат.состояние.value, результат.идентификатор),
            )
            updated_order = connection.execute(
                "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
                (order_state.value, platform, order_id),
            )
            updated_reserve = connection.execute(
                "UPDATE reservations SET state = ? WHERE reservation_id = ? AND state = 'reserved'",
                (reservation_state, saved.резерв_id),
            )
            updated_units = connection.execute(
                "UPDATE inventory_units SET state = ? WHERE reservation_id = ? AND state = 'reserved'",
                (unit_state, saved.резерв_id),
            )
            if (
                updated_delivery.rowcount != 1
                or updated_order.rowcount != 1
                or updated_reserve.rowcount != 1
                or updated_units.rowcount != reserve_info["quantity"]
            ):
                raise ОшибкаТорговогоХранилища("Состояние заказа или складского резерва расходится с выдачей")
            self._аудит(
                connection,
                platform,
                order_id,
                action,
                {"delivery_id": saved.идентификатор, "reservation_id": saved.резерв_id},
            )
            return True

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
                    "SELECT quantity, state FROM reservations WHERE reservation_id = ?",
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
                    or updated_units.rowcount != reserve["quantity"]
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

    def _освободить_резерв_в_транзакции(
        self,
        connection: sqlite3.Connection,
        reserve_id: str,
        подтверждённое_состояние: СостояниеЗаказа,
    ) -> Резерв:
        reserve = connection.execute(
            "SELECT * FROM reservations WHERE reservation_id = ?", (reserve_id,)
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
            return self._собрать_резерв(connection, reserve_id)
        if reserve["state"] != "reserved":
            raise КонфликтРезервирования("Освобождать можно только активный резерв")
        delivery = connection.execute(
            "SELECT state FROM delivery_attempts WHERE reservation_id = ?",
            (reserve_id,),
        ).fetchone()
        if delivery is not None:
            raise КонфликтРезервирования(
                "Резерв с зарегистрированной выдачей нельзя освободить без сверки результата"
            )
        connection.execute(
            "UPDATE reservations SET state = 'released' WHERE reservation_id = ? AND state = 'reserved'",
            (reserve_id,),
        )
        connection.execute(
            "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
            (
                подтверждённое_состояние.value,
                reserve["order_platform"],
                reserve["order_id"],
            ),
        )
        connection.execute(
            """UPDATE inventory_units SET state = 'available', reservation_id = NULL,
                   order_platform = NULL, order_id = NULL
               WHERE reservation_id = ? AND state = 'reserved'""",
            (reserve_id,),
        )
        self._аудит(
            connection,
            reserve["order_platform"],
            reserve["order_id"],
            "reservation_released",
            {
                "reservation_id": reserve_id,
                "quantity": reserve["quantity"],
                "confirmed_order_state": подтверждённое_состояние.value,
            },
        )
        return self._собрать_резерв(connection, reserve_id)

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
        except sqlite3.DatabaseError:
            errors.append("база недоступна или повреждена")
            version = -1
        return ОтчётЦелостности(not errors, tuple(errors), version)
