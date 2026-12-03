"""Изолированный SQLite-журнал операций закупки без сетевых и финансовых действий."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import math
from pathlib import Path
import re
import sqlite3
import time
from typing import Callable
from uuid import uuid4

from supplier_purchase import (
    ДействиеВосстановления,
    ПланЗакупки,
    СостояниеЗакупки,
    действие_восстановления,
    проверить_переход,
    собрать_план_закупки,
)


_КЛЮЧ = re.compile(r"[A-Za-z0-9:_-]{8,128}\Z", re.ASCII)
_ИД_ПОСТАВЩИКА = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z", re.ASCII)
_ОБЛАСТЬ_ЛИМИТА = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)


class КонфликтЗакупки(ValueError):
    """Операция конфликтует с уже сохранённым состоянием журнала."""


class ОжиданиеИнтервалаПовтора(КонфликтЗакупки):
    """До следующего обращения к поставщику необходимо выдержать интервал."""

    def __init__(self, повторить_через_секунд: float) -> None:
        self.повторить_через_секунд = max(0.0, float(повторить_через_секунд))
        super().__init__("Повторное обращение к поставщику пока отложено")


class СостояниеЖурналаЗакупок(StrEnum):
    ПОДГОТОВЛЕНА = "prepared"
    ОБРАБАТЫВАЕТСЯ = "processing"
    ВОССТАНАВЛИВАЕТСЯ = "recovering"
    ВЫДАН = "delivered"
    ОШИБКА = "failed"
    ВОЗВРАЩЁН = "refunded"


@dataclass(frozen=True)
class ЗаписьЖурналаЗакупки:
    ключ_идемпотентности: str = field(repr=False)
    товар_id: int
    количество: int
    цена_единицы_коп: int
    максимум_итого_коп: int
    итого_по_снимку_коп: int
    client_order_id: str | None = field(repr=False)
    заказ_id: str | None = field(repr=False)
    состояние: СостояниеЖурналаЗакупок
    обновлено_в: float
    последний_запрос_в: float | None
    аренда_запроса_до: float
    последняя_попытка_в: float | None = None
    повторить_не_раньше: float | None = None


class SQLiteЖурналЗакупок:
    """Долговечно фиксирует неизменяемые параметры заказа до возможного POST.

    Хранилище получает только явно переданный путь. Оно никогда не подключается
    к runtime автоматически и не сохраняет API-ключи или delivery_data.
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
            or timeout > 300
        ):
            raise ValueError("Таймаут SQLite должен быть положительным и не превышать 300 секунд")
        if not callable(clock):
            raise ValueError("Часы журнала должны быть вызываемыми")
        self.timeout = float(timeout)
        self._clock = clock
        self.путь.parent.mkdir(parents=True, exist_ok=True)
        self._применить_схему()

    def _подключиться(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.путь, timeout=self.timeout, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {max(1, int(self.timeout * 1000))}")
        return connection

    def _применить_схему(self) -> None:
        connection = self._подключиться()
        try:
            connection.execute("BEGIN IMMEDIATE")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > 3:
                raise ValueError("Версия журнала закупок новее поддерживаемой")
            if version == 0:
                tables = {
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                }
                if tables:
                    raise ValueError("Файл SQLite не пустой и не является журналом закупок")
                connection.execute(
                    """CREATE TABLE supplier_purchase_operations (
                        idempotency_key TEXT PRIMARY KEY,
                        product_id INTEGER NOT NULL CHECK(product_id > 0),
                        quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 100),
                        unit_price_kopeks INTEGER NOT NULL CHECK(unit_price_kopeks > 0),
                        max_total_kopeks INTEGER NOT NULL CHECK(max_total_kopeks BETWEEN 1 AND 100000000),
                        quoted_total_kopeks INTEGER NOT NULL CHECK(quoted_total_kopeks BETWEEN 1 AND 100000000),
                        client_order_id TEXT,
                        provider_order_id TEXT UNIQUE,
                        state TEXT NOT NULL CHECK(state IN (
                            'prepared', 'processing', 'recovering', 'delivered', 'failed', 'refunded'
                        )),
                        updated_at REAL NOT NULL,
                        last_attempt_at REAL,
                        last_request_at REAL,
                        retry_after_at REAL,
                        request_lease_until REAL NOT NULL DEFAULT 0,
                        request_token TEXT
                    )"""
                )
                connection.execute(
                    """CREATE TABLE supplier_purchase_rate_limits (
                        scope_key TEXT PRIMARY KEY,
                        retry_after_at REAL NOT NULL
                    )"""
                )
                connection.execute("PRAGMA user_version = 3")
                version = 3
            if version == 1:
                columns = {
                    row["name"] for row in connection.execute(
                        "PRAGMA table_info(supplier_purchase_operations)"
                    ).fetchall()
                }
                if not columns:
                    raise ValueError("Схема журнала закупок неполная")
                for name, statement in (
                    ("last_attempt_at", "ADD COLUMN last_attempt_at REAL"),
                    ("last_request_at", "ADD COLUMN last_request_at REAL"),
                    ("retry_after_at", "ADD COLUMN retry_after_at REAL"),
                    ("request_lease_until", "ADD COLUMN request_lease_until REAL NOT NULL DEFAULT 0"),
                    ("request_token", "ADD COLUMN request_token TEXT"),
                ):
                    if name not in columns:
                        connection.execute(
                            f"ALTER TABLE supplier_purchase_operations {statement}"
                        )
                connection.execute(
                    "UPDATE supplier_purchase_operations SET last_attempt_at = updated_at "
                    "WHERE last_attempt_at IS NULL AND state IN ('processing', 'recovering')"
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS supplier_purchase_rate_limits (
                        scope_key TEXT PRIMARY KEY,
                        retry_after_at REAL NOT NULL
                    )"""
                )
                connection.execute("PRAGMA user_version = 3")
                version = 3
            if version == 2:
                columns = {
                    row["name"] for row in connection.execute(
                        "PRAGMA table_info(supplier_purchase_operations)"
                    ).fetchall()
                }
                if "retry_after_at" not in columns:
                    connection.execute(
                        "ALTER TABLE supplier_purchase_operations ADD COLUMN retry_after_at REAL"
                    )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS supplier_purchase_rate_limits (
                        scope_key TEXT PRIMARY KEY,
                        retry_after_at REAL NOT NULL
                    )"""
                )
                connection.execute("PRAGMA user_version = 3")
                version = 3
            if version == 3:
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS supplier_purchase_rate_limits (
                        scope_key TEXT PRIMARY KEY,
                        retry_after_at REAL NOT NULL
                    )"""
                )
            if version != 3 or connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='supplier_purchase_operations'"
            ).fetchone() is None:
                raise ValueError("Схема журнала закупок неполная")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _сейчас(self) -> float:
        value = self._clock()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Часы журнала должны возвращать конечное числовое время")
        return float(value)

    @staticmethod
    def _проверить_лимит_частоты(
        connection: sqlite3.Connection,
        scope: str | None,
        now: float,
    ) -> None:
        if scope is None:
            return
        row = connection.execute(
            "SELECT retry_after_at FROM supplier_purchase_rate_limits WHERE scope_key = ?",
            (scope,),
        ).fetchone()
        if row is not None and row["retry_after_at"] > now:
            raise ОжиданиеИнтервалаПовтора(row["retry_after_at"] - now)

    @staticmethod
    def _собрать_запись(row: sqlite3.Row) -> ЗаписьЖурналаЗакупки:
        try:
            state = СостояниеЖурналаЗакупок(row["state"])
        except ValueError:
            raise ValueError("В журнале закупок сохранено неизвестное состояние") from None
        return ЗаписьЖурналаЗакупки(
            row["idempotency_key"], row["product_id"], row["quantity"],
            row["unit_price_kopeks"], row["max_total_kopeks"],
            row["quoted_total_kopeks"], row["client_order_id"],
            row["provider_order_id"], state, row["updated_at"],
            row["last_request_at"], row["request_lease_until"], row["last_attempt_at"],
            row["retry_after_at"],
        )

    def зарегистрировать(self, план: ПланЗакупки) -> ЗаписьЖурналаЗакупки:
        """Атомарно сохранить параметры до внешнего запроса; точный replay безопасен."""
        if not isinstance(план, ПланЗакупки):
            raise ValueError("Требуется проверенный DRY RUN план закупки")
        body = план.тело_для_запроса()
        client_order_id = body.get("client_order_id")
        if client_order_id is not None and not isinstance(client_order_id, str):
            raise ValueError("Некорректный client_order_id в плане закупки")
        verified = собрать_план_закупки(
            ключ_идемпотентности=план.ключ_идемпотентности,
            товар_id=план.товар_id,
            количество=план.количество,
            цена_единицы_коп=план.цена_единицы_коп,
            доступно=None,
            максимум_итого_коп=план.максимум_итого_коп,
            client_order_id=client_order_id,
        )
        if план.режим != "dry_run" or план.закупка_разрешена is not False or verified != план:
            raise ValueError("План закупки не прошёл повторную проверку безопасного режима")
        connection = self._подключиться()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM supplier_purchase_operations WHERE idempotency_key = ?",
                (план.ключ_идемпотентности,),
            ).fetchone()
            expected = (
                план.товар_id, план.количество, план.цена_единицы_коп,
                план.максимум_итого_коп, план.итого_по_снимку_коп, client_order_id,
            )
            if existing is not None:
                saved = (
                    existing["product_id"], existing["quantity"], existing["unit_price_kopeks"],
                    existing["max_total_kopeks"], existing["quoted_total_kopeks"],
                    existing["client_order_id"],
                )
                if saved != expected:
                    raise КонфликтЗакупки("Ключ операции уже связан с другими параметрами закупки")
                result = self._собрать_запись(existing)
            else:
                connection.execute(
                    """INSERT INTO supplier_purchase_operations(
                           idempotency_key, product_id, quantity, unit_price_kopeks,
                           max_total_kopeks, quoted_total_kopeks, client_order_id,
                           state, updated_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, 'prepared', ?)""",
                    (
                        план.ключ_идемпотентности, план.товар_id, план.количество,
                        план.цена_единицы_коп, план.максимум_итого_коп,
                        план.итого_по_снимку_коп, client_order_id, self._сейчас(),
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM supplier_purchase_operations WHERE idempotency_key = ?",
                    (план.ключ_идемпотентности,),
                ).fetchone()
                result = self._собрать_запись(row)
            connection.commit()
            return result
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def получить(self, ключ_идемпотентности: str) -> ЗаписьЖурналаЗакупки | None:
        if not isinstance(ключ_идемпотентности, str) or not _КЛЮЧ.fullmatch(ключ_идемпотентности):
            raise ValueError("Некорректный ключ операции закупки")
        connection = self._подключиться()
        try:
            row = connection.execute(
                "SELECT * FROM supplier_purchase_operations WHERE idempotency_key = ?",
                (ключ_идемпотентности,),
            ).fetchone()
        finally:
            connection.close()
        return self._собрать_запись(row) if row is not None else None

    def получить_план(self, ключ_идемпотентности: str) -> ПланЗакупки | None:
        record = self.получить(ключ_идемпотентности)
        if record is None:
            return None
        return собрать_план_закупки(
            ключ_идемпотентности=record.ключ_идемпотентности,
            товар_id=record.товар_id,
            количество=record.количество,
            цена_единицы_коп=record.цена_единицы_коп,
            доступно=None,
            максимум_итого_коп=record.максимум_итого_коп,
            client_order_id=record.client_order_id,
        )

    def обновить(
        self,
        ключ_идемпотентности: str,
        *,
        состояние: СостояниеЗакупки,
        заказ_id: str | None = None,
        отложить_повтор_сек: int | None = None,
        лимит_scope: str | None = None,
    ) -> bool:
        """Сохранить ответ/неопределённость; выдача и её данные сюда не передаются."""
        if not isinstance(ключ_идемпотентности, str) or not _КЛЮЧ.fullmatch(ключ_идемпотентности):
            raise ValueError("Некорректный ключ операции закупки")
        if not isinstance(состояние, СостояниеЗакупки):
            raise ValueError("Некорректное состояние заказа поставщика")
        if отложить_повтор_сек is not None and (
            isinstance(отложить_повтор_сек, bool)
            or not isinstance(отложить_повтор_сек, int)
            or not 0 <= отложить_повтор_сек <= 2_147_483_647
        ):
            raise ValueError("Retry-After имеет недопустимое значение")
        if лимит_scope is not None and (
            not isinstance(лимит_scope, str) or not _ОБЛАСТЬ_ЛИМИТА.fullmatch(лимит_scope)
        ):
            raise ValueError("Некорректная область лимита запросов поставщика")
        if отложить_повтор_сек is not None and лимит_scope is None:
            raise ValueError("Для хранения Retry-After требуется область лимита")
        if заказ_id is not None and (
            not isinstance(заказ_id, str) or not _ИД_ПОСТАВЩИКА.fullmatch(заказ_id)
        ):
            raise ValueError("Некорректный ID заказа поставщика")

        connection = self._подключиться()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM supplier_purchase_operations WHERE idempotency_key = ?",
                (ключ_идемпотентности,),
            ).fetchone()
            if row is None:
                raise KeyError("Операция закупки не найдена в журнале")
            try:
                previous = СостояниеЖурналаЗакупок(row["state"])
            except ValueError:
                raise КонфликтЗакупки("Состояние журнала неизвестно; операция заблокирована") from None
            previous_api_state = (
                None if previous is СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА
                else СостояниеЗакупки(previous.value)
            )
            if previous_api_state is not None and not проверить_переход(previous_api_state, состояние):
                raise КонфликтЗакупки("Недопустимый переход состояния закупки")
            current_provider_id = row["provider_order_id"]
            if current_provider_id is not None and заказ_id is not None and current_provider_id != заказ_id:
                raise КонфликтЗакупки("ID заказа поставщика уже закреплён за операцией")
            selected_provider_id = current_provider_id or заказ_id
            now = self._сейчас()
            retry_after_at = row["retry_after_at"]
            if отложить_повтор_сек is None:
                retry_after_at = None
            else:
                retry_after_at = max(
                    float(retry_after_at or 0), now + отложить_повтор_сек,
                )
            if (
                previous.value == состояние.value
                and selected_provider_id == current_provider_id
                and retry_after_at == row["retry_after_at"]
                and отложить_повтор_сек is None
            ):
                connection.commit()
                return False
            try:
                connection.execute(
                    """UPDATE supplier_purchase_operations
                       SET state = ?, provider_order_id = ?, updated_at = ?, retry_after_at = ?
                       WHERE idempotency_key = ?""",
                    (
                        состояние.value, selected_provider_id, now, retry_after_at,
                        ключ_идемпотентности,
                    ),
                )
                if отложить_повтор_сек is not None:
                    connection.execute(
                        """INSERT INTO supplier_purchase_rate_limits(scope_key, retry_after_at)
                           VALUES (?, ?)
                           ON CONFLICT(scope_key) DO UPDATE SET retry_after_at =
                               MAX(retry_after_at, excluded.retry_after_at)""",
                        (лимит_scope, now + отложить_повтор_сек),
                    )
            except sqlite3.IntegrityError:
                raise КонфликтЗакупки("ID поставщика уже закреплён за другой операцией") from None
            connection.commit()
            return True
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def начать_попытку(
        self,
        ключ_идемпотентности: str,
        *,
        проверка_выданного: bool = False,
        лимит_scope: str | None = None,
    ) -> ДействиеВосстановления:
        """Атомарно занять слот поставщика и вернуть разрешённое описание запроса."""
        if not isinstance(ключ_идемпотентности, str) or not _КЛЮЧ.fullmatch(ключ_идемпотентности):
            raise ValueError("Некорректный ключ операции закупки")
        if not isinstance(проверка_выданного, bool):
            raise ValueError("Флаг проверки выданного заказа должен быть логическим")
        if лимит_scope is not None and (
            not isinstance(лимит_scope, str) or not _ОБЛАСТЬ_ЛИМИТА.fullmatch(лимит_scope)
        ):
            raise ValueError("Некорректная область лимита запросов поставщика")
        connection = self._подключиться()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM supplier_purchase_operations WHERE idempotency_key = ?",
                (ключ_идемпотентности,),
            ).fetchone()
            if row is None:
                raise KeyError("Операция закупки не найдена в журнале")
            try:
                state = СостояниеЖурналаЗакупок(row["state"])
            except ValueError:
                raise КонфликтЗакупки("Состояние журнала неизвестно; операция заблокирована") from None
            terminal_check = state is СостояниеЖурналаЗакупок.ВЫДАН and проверка_выданного
            if terminal_check and row["provider_order_id"] is None:
                raise КонфликтЗакупки("Для проверки выданного заказа недостаточно данных журнала")
            if state is СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА:
                if проверка_выданного:
                    raise КонфликтЗакупки("Для состояния операции восстановление не требуется")
            elif state in {
                СостояниеЖурналаЗакупок.ОБРАБАТЫВАЕТСЯ,
                СостояниеЖурналаЗакупок.ВОССТАНАВЛИВАЕТСЯ,
            }:
                pass
            elif not terminal_check:
                raise КонфликтЗакупки("Для состояния операции восстановление не требуется")

            plan = собрать_план_закупки(
                ключ_идемпотентности=row["idempotency_key"],
                товар_id=row["product_id"],
                количество=row["quantity"],
                цена_единицы_коп=row["unit_price_kopeks"],
                доступно=None,
                максимум_итого_коп=row["max_total_kopeks"],
                client_order_id=row["client_order_id"],
            )
            action = действие_восстановления(plan, row["provider_order_id"])
            now = self._сейчас()
            self._проверить_лимит_частоты(connection, лимит_scope, now)
            last_attempt = row["last_attempt_at"]
            if last_attempt is None and state in {
                СостояниеЖурналаЗакупок.ОБРАБАТЫВАЕТСЯ,
                СостояниеЖурналаЗакупок.ВОССТАНАВЛИВАЕТСЯ,
            }:
                last_attempt = row["updated_at"]
            if last_attempt is not None:
                remaining = float(last_attempt) + action.минимальный_интервал_сек - now
                if remaining > 1e-9:
                    raise ОжиданиеИнтервалаПовтора(remaining)
            retry_after_at = row["retry_after_at"]
            if retry_after_at is not None:
                remaining = float(retry_after_at) - now
                if remaining > 1e-9:
                    raise ОжиданиеИнтервалаПовтора(remaining)
            if state is СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА:
                connection.execute(
                    """UPDATE supplier_purchase_operations
                       SET state = 'processing', updated_at = ?, last_attempt_at = ?
                       WHERE idempotency_key = ?""",
                    (now, now, ключ_идемпотентности),
                )
            else:
                connection.execute(
                    "UPDATE supplier_purchase_operations SET last_attempt_at = ? WHERE idempotency_key = ?",
                    (now, ключ_идемпотентности),
                )
            connection.commit()
            return action
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


    def занять_попытку(
        self,
        ключ_идемпотентности: str,
        *,
        минимальный_интервал_сек: float,
        срок_аренды_сек: float = 60.0,
        лимит_scope: str | None = None,
    ) -> str:
        """Атомарно ограничить частоту и исключить параллельные API-вызовы."""
        if not isinstance(ключ_идемпотентности, str) or not _КЛЮЧ.fullmatch(ключ_идемпотентности):
            raise ValueError("Некорректный ключ операции закупки")
        if лимит_scope is not None and (
            not isinstance(лимит_scope, str) or not _ОБЛАСТЬ_ЛИМИТА.fullmatch(лимит_scope)
        ):
            raise ValueError("Некорректная область лимита запросов поставщика")
        for value, name, maximum in (
            (минимальный_интервал_сек, "Минимальный интервал", 3600),
            (срок_аренды_сек, "Срок аренды", 300),
        ):
            if (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0 or value > maximum
            ):
                raise ValueError(f"{name} имеет недопустимое значение")
        if срок_аренды_сек < 5:
            raise ValueError("Срок аренды должен быть не меньше 5 секунд")

        connection = self._подключиться()
        token = uuid4().hex
        try:
            connection.execute("BEGIN IMMEDIATE")
            now = self._сейчас()
            row = connection.execute(
                "SELECT last_request_at, request_lease_until FROM supplier_purchase_operations "
                "WHERE idempotency_key = ?",
                (ключ_идемпотентности,),
            ).fetchone()
            if row is None:
                raise KeyError("Операция закупки не найдена в журнале")
            self._проверить_лимит_частоты(connection, лимит_scope, now)
            if row["request_lease_until"] > now:
                raise КонфликтЗакупки("Запрос к поставщику уже выполняется")
            last_request_at = row["last_request_at"]
            allowed_at = (last_request_at or 0) + float(минимальный_интервал_сек)
            if last_request_at is not None and now < allowed_at:
                raise КонфликтЗакупки("Не выдержан минимальный интервал опроса поставщика")
            connection.execute(
                "UPDATE supplier_purchase_operations SET last_request_at = ?, "
                "request_lease_until = ?, request_token = ? WHERE idempotency_key = ?",
                (now, now + float(срок_аренды_сек), token, ключ_идемпотентности),
            )
            connection.commit()
            return token
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def освободить_попытку(self, ключ_идемпотентности: str, token: str) -> bool:
        """Снять только собственную аренду; устаревший worker не освобождает чужую."""
        if not isinstance(ключ_идемпотентности, str) or not _КЛЮЧ.fullmatch(ключ_идемпотентности):
            raise ValueError("Некорректный ключ операции закупки")
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
            raise ValueError("Некорректный token аренды запроса")
        connection = self._подключиться()
        try:
            cursor = connection.execute(
                "UPDATE supplier_purchase_operations SET request_lease_until = 0, request_token = NULL "
                "WHERE idempotency_key = ? AND request_token = ?",
                (ключ_идемпотентности, token),
            )
            return cursor.rowcount == 1
        finally:
            connection.close()

    def количество(self) -> int:
        connection = self._подключиться()
        try:
            row = connection.execute("SELECT COUNT(*) FROM supplier_purchase_operations").fetchone()
        finally:
            connection.close()
        return int(row[0])


def действие_восстановления_из_журнала(
    журнал: SQLiteЖурналЗакупок, ключ_идемпотентности: str,
) -> ДействиеВосстановления:
    """Восстановить только безопасную инструкцию API из заранее сохранённого плана."""
    if not isinstance(журнал, SQLiteЖурналЗакупок):
        raise ValueError("Требуется журнал закупок")
    record = журнал.получить(ключ_идемпотентности)
    if record is None:
        raise KeyError("Операция закупки не найдена в журнале")
    if record.состояние in {
        СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА,
        СостояниеЖурналаЗакупок.ВЫДАН,
        СостояниеЖурналаЗакупок.ОШИБКА,
        СостояниеЖурналаЗакупок.ВОЗВРАЩЁН,
    }:
        raise КонфликтЗакупки("Для состояния операции восстановление не требуется")
    plan = журнал.получить_план(ключ_идемпотентности)
    if plan is None:
        raise KeyError("Параметры операции не найдены в журнале")
    return действие_восстановления(plan, record.заказ_id)
