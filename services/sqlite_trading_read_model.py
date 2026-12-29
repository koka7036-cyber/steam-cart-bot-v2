"""Read-only aggregate view of the local SQLite trading warehouse."""
from __future__ import annotations

from collections.abc import Iterable
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from itertools import chain, groupby
import json
import math
import os
import stat
from pathlib import Path
import re
import sqlite3
import time

from services.dashboard_order_read_model import (
    ЗаписьСнимкаЗаказа,
    объединить_заказы_панели,
    прочитать_журналы_заказов,
)
from services.sqlite_trading_store import (
    SQL_СОСТОЯНИЕ_АРЕНДЫ, прочитать_счётчики_аренды,
    ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ, ПРИЧИНЫ_ПРОВЕРКИ_СОБЫТИЯ, ОтчётСверкиЕдиниц,
    проверить_карту_единиц, сверить_строки_единиц,
)
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_asset_identity import разобрать_идентификатор_единицы, сформировать_идентификатор_единицы
from services.trading_core import (
    СостояниеЗаказа, СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ, ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ,
)


_СТАТУСЫ_ЕДИНИЦ = frozenset({"available", "reserved", "consumed", "manual_review"})


class ОшибкаЧтенияСводкиСклада(RuntimeError):
    """Локальная сводка склада недоступна или её схема не подтверждена."""


class ОшибкаЧтенияСводкиОчереди(RuntimeError):
    """Локальная сводка очереди недоступна или её схема не подтверждена."""


def прочитать_события_на_проверке(путь: str | Path, источник: str, до: int | None = None):
    """Прочитать страницу событий ручной проверки без ключей и данных обработки."""
    result = прочитать_события_очереди(путь, источник, до, "manual_review")
    if result is not None:
        for item in result["события"]:
            item.pop("состояние")
            item.pop("аренда")
    return result


def прочитать_события_очереди(путь: str | Path, источник: str, до: int | None = None,
                             состояние: str = "all"):
    """Прочитать страницу очереди по состоянию без содержимого и ключей событий."""
    from services.playerok_event_adapter import безопасный_тип_playerok
    if not isinstance(состояние, str) or состояние not in {
        "all", "ready", "delayed", "processing", "manual_review", "processed", "expired", "unknown_lease",
    }:
        raise ValueError("Неизвестное состояние очереди")
    if источник not in {"FunPay", "Playerok"} or (до is not None and
            (type(до) is not int or not 1 <= до <= 2**63 - 1)):
        raise ValueError("Некорректный источник или номер страницы")
    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        info = path.lstat()
        if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400 or not path.is_file():
            raise ОшибкаЧтенияСводкиОчереди("Недопустимый путь базы очереди")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            if db.execute("PRAGMA user_version").fetchone()[0] != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиОчереди("Версия схемы очереди не подтверждена")
            now = time.time()
            rows = db.execute(
                "WITH scoped AS (SELECT *, CASE WHEN state='pending' AND available_at<=? THEN 'ready' "
                "WHEN state='pending' AND available_at>? THEN 'delayed' "
                "WHEN state IN ('processing','manual_review','processed') THEN state END AS view_state, "
                f"{SQL_СОСТОЯНИЕ_АРЕНДЫ} AS lease_state "
                "FROM marketplace_events WHERE source=?) "
                "SELECT e.receipt_id, e.order_id, e.event_type, e.attempt_count, e.view_state, e.lease_state, "
                "(SELECT CASE WHEN length(a.details_json)<=2048 THEN a.details_json END FROM audit_log a WHERE a.order_platform=e.source "
                "AND a.order_id=e.event_id AND a.action='marketplace_event_manual_review' "
                "ORDER BY a.audit_id DESC LIMIT 1) AS review_details FROM scoped e "
                "WHERE (?='all' OR e.view_state=? OR e.lease_state=?) AND (? IS NULL OR e.receipt_id < ?) "
                "ORDER BY e.receipt_id DESC LIMIT 51", (now, now, now, источник, состояние, состояние, состояние, до, до)).fetchall()
            items = []
            for row in rows[:50]:
                number, order, kind, attempts = (row[k] for k in ("receipt_id", "order_id", "event_type", "attempt_count"))
                if (type(number) is not int or number < 1 or type(attempts) is not int or not 0 <= attempts <= 2**31 - 1
                        or row["view_state"] not in {"ready", "delayed", "processing", "manual_review", "processed"}):
                    raise ОшибкаЧтенияСводкиОчереди("Записи очереди не подтверждены")
                safe_kind = безопасный_тип_playerok(kind) if источник == "Playerok" else None
                reason = None
                try:
                    details = json.loads(row["review_details"]) if row["review_details"] else {}
                    candidate = details.get("reason") if isinstance(details, dict) else None
                    if isinstance(candidate, str) and candidate in ПРИЧИНЫ_ПРОВЕРКИ_СОБЫТИЯ:
                        reason = candidate
                except (ValueError, TypeError, RecursionError):
                    pass
                items.append({"номер": number, "заказ": order if isinstance(order, str) and
                              re.fullmatch(r"[A-Za-z0-9_-]{1,64}", order) else None,
                              "тип": safe_kind or (kind if kind in {"paid", "order_paid", "order_refunded", "deal_paid", "cancelled", "refunded",
                                                       "reconcile_order", "sync"} else "unknown"),
                              "попытки": attempts, "причина": reason, "состояние": row["view_state"],
                              "аренда": row["lease_state"]})
            return {"события": items, "до": items[-1]["номер"] if len(rows) > 50 else None}
    except ОшибкаЧтенияСводкиОчереди:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиОчереди("Очередь недоступна или повреждена") from None


class ОшибкаЧтенияСводкиЗаказов(RuntimeError):
    """Локальная сводка заказов недоступна или её схема не подтверждена."""


@dataclass(frozen=True)
class СводкаСкладаЯдра:
    доступно: int
    зарезервировано: int
    использовано: int
    ручная_проверка: int

    def __post_init__(self) -> None:
        for value in (
            self.доступно, self.зарезервировано,
            self.использовано, self.ручная_проверка,
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("Счётчики локального склада должны быть неотрицательными целыми")


@dataclass(frozen=True)
class ОстаткиТовараЯдра:
    """Агрегаты одной карточки товара без физических ID складских единиц."""

    товар_id: str
    доступно: int
    зарезервировано: int
    использовано: int
    ручная_проверка: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.товар_id, str)
            or not self.товар_id.strip()
            or len(self.товар_id) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in self.товар_id)
        ):
            raise ValueError("Идентификатор товара склада не подтверждён")
        for value in (
            self.доступно, self.зарезервировано,
            self.использовано, self.ручная_проверка,
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("Счётчики остатков товара должны быть неотрицательными целыми")


@dataclass(frozen=True)
class ЗаписьИсторииЗаказа:
    """Безопасное событие истории без исходных деталей аудита."""

    дата_время: str
    действие: str

    def __post_init__(self) -> None:
        if not isinstance(self.дата_время, str) or not 1 <= len(self.дата_время) <= 40:
            raise ValueError("Время события заказа не подтверждено")
        try:
            parsed = datetime.fromisoformat(self.дата_время.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("Время события заказа не подтверждено") from None
        if parsed.tzinfo is None:
            raise ValueError("Время события заказа не подтверждено")
        if self.действие not in {*_ДЕЙСТВИЯ_АУДИТА.values(), "Системное событие"}:
            raise ValueError("Действие события заказа не подтверждено")


@dataclass(frozen=True)
class ЗаписьИсторииСклада:
    """Безопасное представление операции склада без исходных деталей аудита."""

    дата_время: str
    действие: str
    товар_id: str | None
    количество: int | None

    def __post_init__(self) -> None:
        if not isinstance(self.дата_время, str) or not 1 <= len(self.дата_время) <= 40:
            raise ValueError("Время операции склада не подтверждено")
        try:
            parsed = datetime.fromisoformat(self.дата_время.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("Время операции склада не подтверждено") from None
        if parsed.tzinfo is None:
            raise ValueError("Время операции склада не подтверждено")
        if self.действие not in {*_ДЕЙСТВИЯ_СКЛАДА.values()}:
            raise ValueError("Действие операции склада не подтверждено")
        if self.товар_id is not None and (
            not isinstance(self.товар_id, str)
            or not self.товар_id.strip()
            or len(self.товар_id) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in self.товар_id)
        ):
            raise ValueError("Идентификатор товара операции не подтверждён")
        if self.количество is not None and (
            isinstance(self.количество, bool)
            or not isinstance(self.количество, int)
            or not 1 <= self.количество <= 1_000_000
        ):
            raise ValueError("Количество складской операции не подтверждено")


_МАКС_ЗАКАЗОВ_ПАНЕЛИ = 100
_МАКС_ТОВАРОВ_СКЛАДА_ПАНЕЛИ = 100
_МАКС_ЗАПИСЕЙ_ИСТОРИИ_ЗАКАЗА = 50
_МАКС_ЗАПИСЕЙ_ИСТОРИИ_СКЛАДА = 100
_ДЕЙСТВИЯ_АУДИТА = {
    "marketplace_snapshot_created": "Заказ принят торговым ядром",
    "marketplace_snapshot_updated": "Состояние заказа обновлено",
    "reservation_created": "Товар зарезервирован",
    "reservation_released": "Резерв освобождён",
    "marketplace_event_received": "Событие площадки получено",
    "marketplace_event_deferred": "Событие площадки отложено",
    "marketplace_event_requeued_after_restart": "Событие возвращено в очередь после перезапуска",
    "marketplace_event_requeued_during_lease_upgrade": "Событие возвращено в очередь при обновлении",
    "delivery_started": "Началась выдача",
    "delivery_confirmed": "Выдача подтверждена",
    "delivery_reconciled_confirmed": "Выдача подтверждена после сверки",
    "delivery_uncertain": "Результат выдачи не подтверждён",
    "delivery_manual_review": "Выдача требует ручной проверки",
    "delivery_reconciled_failed": "Выдача не подтверждена при сверке",
    "delivery_external_reference_attached": "Ссылка внешней выдачи сохранена",
    "delivery_recovered_as_unknown": "Неопределённая выдача обнаружена при восстановлении",
}
_ДЕЙСТВИЯ_СКЛАДА = {
    "inventory_units_added": "Товар добавлен на склад",
    "inventory_units_reconciled": "Складские единицы сверены и добавлены",
    "supplier_stock_received": "Поступление на склад",
    "reservation_created": "Товар зарезервирован",
    "reservation_released": "Резерв освобождён",
    "delivery_confirmed": "Выдача подтверждена",
    "delivery_reconciled_confirmed": "Выдача подтверждена после сверки",
    "delivery_uncertain": "Результат выдачи не подтверждён",
    "delivery_manual_review": "Выдача требует ручной проверки",
    "delivery_reconciled_failed": "Выдача не подтверждена при сверке",
    "delivery_recovered_as_unknown": "Неопределённая выдача обнаружена при восстановлении",
}


# Неопределённость в прошлом допускает последующую сверку с подтверждением или отказом.
_ИСХОДЫ_СОБЫТИЯ_STEAM = {
    "delivery_started": ("sending", "unknown", "delivered", "failed", "manual_review"),
    "delivery_confirmed": ("delivered",),
    "delivery_uncertain": ("unknown", "delivered", "failed"),
    "delivery_manual_review": ("failed", "manual_review"),
    "delivery_recovered_as_unknown": ("unknown", "delivered", "failed"),
    "delivery_reconciled_confirmed": ("delivered",),
    "delivery_reconciled_failed": ("failed",),
}
_ДЕЙСТВИЯ_ПРОФИЛЯ_STEAM = {
    key: _ДЕЙСТВИЯ_АУДИТА[key] for key in ("reservation_created", "reservation_released", *_ИСХОДЫ_СОБЫТИЯ_STEAM)
}
_СОСТОЯНИЯ_ПРОФИЛЯ_STEAM = {
    ("reserved", СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, None): "В резерве",
    ("reserved", СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, "pending"): "В резерве",
    ("reserved", СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, "sending"): "Выдача начата",
    ("released", СостояниеЗаказа.ОТМЕНЁН, None): "Резерв снят",
    ("released", СостояниеЗаказа.ВОЗВРАТ, None): "Резерв снят",
    ("consumed", СостояниеЗаказа.ВЫДАН, "delivered"): "Выдано",
    ("manual_review", СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА, "failed"): "На проверке",
    ("manual_review", СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА, "manual_review"): "На проверке",
    ("manual_review", СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА, "unknown"): "Нет подтверждения",
}


def _допустимая_позиция_истории_steam(значение: int | None) -> bool:
    return значение is None or (type(значение) is int and 1 <= значение <= 2**63 - 1)


@dataclass(frozen=True)
class ЗаписьИсторииПрофиляSteam(ЗаписьИсторииЗаказа):
    """Историческое событие и текущее состояние того же резерва."""

    количество: int
    состояние: str
    позиция: int | None = field(default=None, repr=False, compare=False)
    обмен: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if (self.действие not in _ДЕЙСТВИЯ_ПРОФИЛЯ_STEAM.values()
                or type(self.количество) is not int or not 1 <= self.количество <= 1_000_000
                or not _допустимая_позиция_истории_steam(self.позиция)
                or (self.обмен is not None and (self.действие != "Началась выдача"
                    or self.обмен not in ("Есть привязка", "Нет привязки", "Другой источник")))
                or self.состояние not in _СОСТОЯНИЯ_ПРОФИЛЯ_STEAM.values()):
            raise ValueError("Операция профиля Steam не подтверждена")


def прочитать_снимки_заказов(
    путь: str | Path,
    *,
    лимит: int = 50,
    площадка: str | None = None,
    состояние: str | None = None,
    заказ_id: str | None = None,
    сверить_с_журналом: set[tuple[str, str]] | None = None,
) -> tuple[ЗаписьСнимкаЗаказа, ...] | None:
    """Читает ограниченный список снимков из существующей БД без записи/миграции."""
    if isinstance(лимит, bool) or not isinstance(лимит, int) or not 1 <= лимит <= _МАКС_ЗАКАЗОВ_ПАНЕЛИ:
        raise ValueError("Лимит списка заказов должен быть от 1 до 100")
    for value, label in ((площадка, "Площадка"), (состояние, "Состояние"), (заказ_id, "Номер заказа")):
        if value is not None and (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError(f"Фильтр {label.lower()} задан некорректно")
    if (состояние is not None and состояние != ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ
            and состояние not in {state.value for state in СостояниеЗаказа}):
        raise ValueError("Фильтр состояния заказа неизвестен")

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            connection.execute("BEGIN")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(marketplace_order_snapshots)"
                ).fetchall()
            }
            required = {
                "platform", "order_id", "product_id", "quantity", "state",
                "idempotency_key", "revision",
            }
            if not required.issubset(columns):
                raise ОшибкаЧтенияСводкиСклада("Схема снимков заказов не подтверждена")

            filters = []
            values: list[object] = []
            if площадка is not None:
                connection.create_function(
                    "platform_identity", 1,
                    lambda value: value.strip().casefold() if isinstance(value, str) else None,
                    deterministic=True,
                )
                filters.append("platform_identity(platform) = ?")
                values.append(площадка.strip().casefold())
            if заказ_id is not None:
                filters.append("order_id = ?")
                values.append(заказ_id)
            select = """SELECT platform, order_id, product_id, quantity, state, revision,
                (SELECT CAST(strftime('%s', audit.created_at) AS INTEGER)
                 FROM audit_log AS audit
                 WHERE audit.order_platform = snapshot.platform
                   AND audit.order_id = snapshot.order_id
                   AND audit.action IN ('marketplace_snapshot_created', 'marketplace_snapshot_updated')
                 ORDER BY audit.audit_id DESC LIMIT 1) AS updated_at
                FROM marketplace_order_snapshots AS snapshot"""
            matching_rows = []
            if сверить_с_журналом:
                connection.create_function(
                    "in_order_ledger", 2,
                    lambda platform, order_id: (platform, order_id) in сверить_с_журналом,
                    deterministic=True,
                )
                matching_where = " WHERE " + " AND ".join([*filters, "in_order_ledger(platform, order_id)"])
                matching_rows = connection.execute(select + matching_where, values).fetchall()
                filters.append("NOT in_order_ledger(platform, order_id)")
            if состояние == ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ:
                filters.append("state IN (" + ",".join("?" for _ in СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ) + ")")
                values.extend(sorted(СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ))
            elif состояние is not None:
                filters.append("state = ?")
                values.append(состояние)
            where = " WHERE " + " AND ".join(filters) if filters else ""
            rows = connection.execute(
                select + where + " ORDER BY updated_at DESC, platform, order_id LIMIT ?",
                (*values, лимит),
            ).fetchall()
            try:
                return tuple(
                    ЗаписьСнимкаЗаказа(
                        площадка=row["platform"],
                        заказ_id=row["order_id"],
                        товар_id=row["product_id"],
                        количество=row["quantity"],
                        состояние=row["state"],
                        ревизия=row["revision"],
                        обновлено=row["updated_at"],
                    )
                    for row in (*matching_rows, *rows)
                )
            except (TypeError, ValueError):
                raise ОшибкаЧтенияСводкиСклада("Снимки заказов содержат неподтверждённые данные") from None
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_заказы_панели(
    база: str | Path,
    путь_funpay: str | Path,
    путь_playerok: str | Path,
    *,
    лимит: int,
    площадка: str | None,
    состояние: str | None,
    заказ_id: str | None = None,
) -> tuple[ЗаписьСнимкаЗаказа, ...]:
    """Общий источник заказов обеих панелей для чтения и сверки."""
    ledger_rows = прочитать_журналы_заказов(путь_funpay, путь_playerok)
    if заказ_id is not None:
        ledger_rows = tuple(row for row in ledger_rows if row.заказ_id == заказ_id)
    core_rows = прочитать_снимки_заказов(
        база, лимит=_МАКС_ЗАКАЗОВ_ПАНЕЛИ, площадка=площадка, состояние=состояние,
        заказ_id=заказ_id,
        сверить_с_журналом={(row.площадка, row.заказ_id) for row in ledger_rows},
    )
    return объединить_заказы_панели(
        core_rows, ledger_rows, лимит=лимит, площадка=площадка, состояние=состояние,
    )


def прочитать_остатки_склада(
    путь: str | Path,
    *,
    лимит: int = 100,
) -> tuple[ОстаткиТовараЯдра, ...] | None:
    """Читает по товарам агрегаты единиц из существующей БД строго без записи."""
    if (
        isinstance(лимит, bool)
        or not isinstance(лимит, int)
        or not 1 <= лимит <= _МАКС_ТОВАРОВ_СКЛАДА_ПАНЕЛИ
    ):
        raise ValueError("Лимит списка складских товаров должен быть от 1 до 100")

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            rows = connection.execute(
                "WITH selected_products AS ("
                " SELECT product_id FROM inventory_units"
                " GROUP BY product_id ORDER BY product_id LIMIT ?"
                ") "
                "SELECT units.product_id, units.state, COUNT(*) AS quantity "
                "FROM inventory_units AS units "
                "JOIN selected_products AS selected ON selected.product_id = units.product_id "
                "GROUP BY units.product_id, units.state "
                "ORDER BY units.product_id, units.state",
                (лимит,),
            ).fetchall()
            counts: dict[str, dict[str, int]] = {}
            for row in rows:
                product_id = row["product_id"]
                state = row["state"]
                quantity = row["quantity"]
                if (
                    not isinstance(product_id, str)
                    or not product_id.strip()
                    or len(product_id) > 256
                    or any(ord(char) < 32 or ord(char) == 127 for char in product_id)
                    or state not in _СТАТУСЫ_ЕДИНИЦ
                    or type(quantity) is not int
                    or quantity < 1
                ):
                    raise ОшибкаЧтенияСводкиСклада("Остатки склада содержат неподтверждённые данные")
                product_counts = counts.setdefault(
                    product_id,
                    {status: 0 for status in _СТАТУСЫ_ЕДИНИЦ},
                )
                product_counts[state] = quantity
            try:
                return tuple(
                    ОстаткиТовараЯдра(
                        товар_id=product_id,
                        доступно=values["available"],
                        зарезервировано=values["reserved"],
                        использовано=values["consumed"],
                        ручная_проверка=values["manual_review"],
                    )
                    for product_id, values in sorted(counts.items())
                )
            except (TypeError, ValueError):
                raise ОшибкаЧтенияСводкиСклада("Остатки склада содержат неподтверждённые данные") from None
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_сверку_единиц(путь: str | Path, units) -> ОтчётСверкиЕдиниц | None:
    """Предпросмотр карты по существующей БД без миграций и записи."""
    pairs = проверить_карту_единиц(units)
    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_file() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            if int(connection.execute("PRAGMA user_version").fetchone()[0]) != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи базы торгового ядра повреждены")
            new, available, blocked = сверить_строки_единиц(connection, pairs)
            return ОтчётСверкиЕдиниц(len(new), available, blocked, False)
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise ОшибкаЧтенияСводкиСклада("База торгового ядра недоступна") from exc


def прочитать_свободные_единицы_steam(путь: str | Path, units) -> set[str]:
    """Вернуть только точные свободные единицы заданных товаров из среза ядра."""
    from services.digital_order_event_reader import _plain_database

    pairs = проверить_карту_единиц(units) if units else ()
    try:
        path = Path(путь).absolute()
        before = _plain_database(path)
        with _снимок_склада_steam(path) as db:
            if db is None:
                raise ОшибкаЧтенияСводкиСклада("База склада отсутствует")
            available = set()
            for unit, product in pairs:
                разобрать_идентификатор_единицы(unit)
                row = db.execute(
                    "SELECT product_id, state, reservation_id, order_platform, order_id "
                    "FROM inventory_units WHERE unit_id = ?", (unit,),
                ).fetchone()
                if row is None:
                    continue
                if row["product_id"] != product or row["state"] not in _СТАТУСЫ_ЕДИНИЦ:
                    raise ОшибкаЧтенияСводкиСклада("Привязка единицы Steam не подтверждена")
                if row["state"] == "available":
                    if any(row[key] is not None for key in ("reservation_id", "order_platform", "order_id")):
                        raise ОшибкаЧтенияСводкиСклада("Свободная единица связана с заказом")
                    available.add(unit)
        after = _plain_database(path)
        if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            raise ОшибкаЧтенияСводкиСклада("База склада изменилась во время чтения")
        return available
    except (OSError, sqlite3.Error, ValueError):
        raise ОшибкаЧтенияСводкиСклада("Свободные единицы Steam не подтверждены") from None


def прочитать_резервы_профилей_steam(
    путь: str | Path, владельцы: Iterable[str],
) -> dict[str, dict[str, int]] | None:
    """Сводка текущих резервов ядра по владельцу без оценки доступности в Steam."""
    return _прочитать_резервы_steam(путь, владельцы)


def сверить_резервы_инвентаря_steam(
    путь: str | Path, снимок: SteamAccountInventorySnapshot,
) -> dict[str, int] | None:
    """Сверить полный снимок подтверждённого владельца с резервами одного среза SQLite."""
    if not isinstance(снимок, SteamAccountInventorySnapshot) or not isinstance(снимок.cards, tuple):
        raise ValueError("Для сверки требуется полный снимок инвентаря Steam")
    units: set[str] = set()
    for card in снимок.cards:
        if not isinstance(card, SteamInventoryCard):
            raise ValueError("Некорректная карточка в снимке Steam")
        reference = разобрать_идентификатор_единицы(card.unit_id)
        if (reference.steamid64 != снимок.steamid64 or reference.asset_id != card.asset_id
                or card.unit_id in units):
            raise ValueError("В снимке Steam обнаружена повторная или неверно привязанная карточка")
        units.add(card.unit_id)

    counts = _прочитать_резервы_steam(путь, (снимок.steamid64,), units)
    if counts is None:
        return None
    totals = counts[снимок.steamid64]
    return {
        "карт_в_снимке": len(units),
        "в_резерве": totals["карточек"],
        "на_проверке": totals["на_проверке"],
        "не_найдено_в_резерве": totals["не_найдено_в_резерве"],
        "не_найдено_на_проверке": totals["не_найдено_на_проверке"],
    }


def прочитать_остаток_товара(путь: str | Path, товар_id: str) -> ОстаткиТовараЯдра | None:
    """Прочитать точный товар без ограничения списка и без изменения базы.

    None означает отсутствие базы. Для неизвестного товара в существующей
    исправной базе возвращаются нулевые счётчики.
    """
    if (not isinstance(товар_id, str) or not товар_id.strip() or len(товар_id) > 256
            or any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
                   for char in товар_id)):
        raise ValueError("Некорректный идентификатор товара")
    try:
        path = Path(путь).expanduser().absolute()
        original = None
        for part in reversed((path, *path.parents)):
            try:
                info = part.lstat()
            except FileNotFoundError:
                return None
            if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                    or (part != path and not stat.S_ISDIR(info.st_mode))
                    or (part == path and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
                raise ОшибкаЧтенияСводкиСклада("Недопустимый путь к складу")
            if part == path:
                original = info
        with _снимок_склада_steam(path) as db:
            if db is None:
                raise ОшибкаЧтенияСводкиСклада("База склада изменилась во время чтения")
            rows = db.execute(
                "SELECT state, COUNT(*) AS quantity FROM inventory_units "
                "WHERE product_id = ? COLLATE BINARY GROUP BY state",
                (товар_id,),
            ).fetchall()
            counts = {state: 0 for state in _СТАТУСЫ_ЕДИНИЦ}
            for row in rows:
                state, quantity = row["state"], row["quantity"]
                if state not in counts or type(quantity) is not int or quantity < 1:
                    raise ОшибкаЧтенияСводкиСклада("Остатки товара содержат неподтверждённые данные")
                counts[state] = quantity
            if not os.path.samestat(original, path.lstat()):
                raise ОшибкаЧтенияСводкиСклада("База склада изменилась во время чтения")
            return ОстаткиТовараЯдра(товар_id, counts["available"], counts["reserved"],
                                     counts["consumed"], counts["manual_review"])
    except (OSError, sqlite3.Error, TypeError, ValueError, ОшибкаЧтенияСводкиСклада):
        raise ОшибкаЧтенияСводкиСклада("Локальная база склада недоступна или повреждена") from None


@contextmanager
def _снимок_склада_steam(путь: str | Path):
    path = Path(путь).expanduser()
    if not path.exists():
        yield None
        return
    if path.is_symlink() or not path.is_file() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
        raise ОшибкаЧтенияСводкиСклада("Недопустимый путь к складу Steam")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone()[0] != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
            raise ОшибкаЧтенияСводкиСклада("Версия схемы склада Steam не подтверждена")
        if (db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise ОшибкаЧтенияСводкиСклада("Нарушена целостность склада Steam")
        yield db


def _проверить_состав_steam(group, owner: str, expected: int, snapshot_units: set[str] | None = None) -> int:
    """Строки сгруппированы по резерву и упорядочены по ID, чтобы заметить дубли."""
    previous = None
    quantity = missing = 0
    for unit in group:
        if (not unit["matches"] or unit["unit_id"] == previous
                or разобрать_идентификатор_единицы(unit["unit_id"]).steamid64 != owner):
            raise ОшибкаЧтенияСводкиСклада("Некорректный состав резерва Steam")
        previous = unit["unit_id"]
        quantity += 1
        if snapshot_units is not None and unit["unit_id"] not in snapshot_units:
            missing += 1
    if type(expected) is not int or quantity != expected or quantity < 1:
        raise ОшибкаЧтенияСводкиСклада("Не подтверждён размер резерва Steam")
    return missing


def _прочитать_резервы_steam(
    путь: str | Path, владельцы: Iterable[str], snapshot_units: set[str] | None = None,
) -> dict[str, dict[str, int]] | None:
    counts = {}
    for owner in владельцы:
        сформировать_идентификатор_единицы(owner, "1")
        counts[owner] = {"резервов": 0, "карточек": 0, "на_проверке": 0, "неизвестных_выдач": 0}
        if snapshot_units is not None:
            counts[owner].update(не_найдено_в_резерве=0, не_найдено_на_проверке=0)
    if not counts:
        return {}
    try:
        with _снимок_склада_steam(путь) as db:
            if db is None:
                return None
            # Проверяем связи в обе стороны. После освобождения резерва его
            # исторические строки сохраняются даже при повторном резервировании.
            if db.execute("""
                SELECT 1 FROM inventory_units u
                LEFT JOIN reservations r ON r.reservation_id = u.reservation_id
                LEFT JOIN reservation_units ru ON ru.reservation_id = u.reservation_id AND ru.unit_id = u.unit_id
                WHERE u.unit_id GLOB 'steam-card:*' AND u.state IN ('reserved', 'manual_review')
                AND (ru.unit_id IS NULL OR r.state != u.state)
                LIMIT 1
            """).fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Не подтверждена связь карточки с резервом")
            # Состав проверяем до отбора карточек, иначе пустой резерв или
            # лишняя единица другого вида исчезнут из выборки по владельцу.
            if db.execute("""
                SELECT 1 FROM reservations r
                LEFT JOIN reservation_units ru ON ru.reservation_id = r.reservation_id
                WHERE r.state IN ('reserved', 'manual_review')
                GROUP BY r.reservation_id
                HAVING r.unit_count <= 0 OR COUNT(ru.unit_id) != r.unit_count
                LIMIT 1
            """).fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Не подтверждён состав активного резерва")
            if db.execute("""
                SELECT 1 FROM delivery_attempts d
                JOIN reservations r ON r.reservation_id = d.reservation_id
                WHERE r.state IN ('reserved', 'manual_review')
                AND (d.order_platform != r.order_platform OR d.order_id != r.order_id)
                LIMIT 1
            """).fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Выдача не соответствует заказу резерва")
            rows = db.execute("""
                SELECT u.unit_id, u.state, r.reservation_id, r.unit_count, o.state AS order_state,
                       d.state AS delivery_state,
                       u.reservation_id IS r.reservation_id AND u.state = r.state
                       AND u.order_platform IS r.order_platform AND u.order_id IS r.order_id
                       AND o.product_id = r.product_id AND u.product_id = r.product_id AND o.quantity = r.quantity
                       AND (d.delivery_id IS NULL OR d.reservation_id = r.reservation_id) AS matches
                FROM reservations r
                JOIN orders o ON o.platform = r.order_platform AND o.order_id = r.order_id
                JOIN reservation_units ru ON ru.reservation_id = r.reservation_id
                JOIN inventory_units u ON u.unit_id = ru.unit_id
                LEFT JOIN delivery_attempts d ON d.order_platform = o.platform AND d.order_id = o.order_id
                WHERE r.state IN ('reserved', 'manual_review') AND u.unit_id GLOB 'steam-card:*'
                ORDER BY r.reservation_id, u.unit_id
            """)
            for _, group in groupby(rows, key=lambda row: row["reservation_id"]):
                first = next(group)
                owner = разобрать_идентификатор_единицы(first["unit_id"]).steamid64
                quantity = first["unit_count"]
                missing = _проверить_состав_steam(chain((first,), group), owner, quantity, snapshot_units)
                if owner not in counts:
                    continue
                totals = counts[owner]
                order = СостояниеЗаказа(first["order_state"])
                delivery = first["delivery_state"]
                if (first["state"], order, delivery) not in _СОСТОЯНИЯ_ПРОФИЛЯ_STEAM:
                    raise ОшибкаЧтенияСводкиСклада("Состояния заказа и резерва Steam расходятся")
                if first["state"] == "reserved":
                    totals["резервов"] += 1
                    totals["карточек"] += quantity
                    if missing:
                        totals["не_найдено_в_резерве"] += missing
                else:
                    totals["на_проверке"] += quantity
                    totals["неизвестных_выдач"] += int(delivery == "unknown")
                    if missing:
                        totals["не_найдено_на_проверке"] += missing
        return counts
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        raise ОшибкаЧтенияСводкиСклада("Сводка резервов Steam недоступна") from exc


def _состояние_привязки_обмена(provider: str, reference: str) -> str:
    """Локальное наличие ссылки не подтверждает принятие предложения."""
    if provider == reference == "":
        return "Нет привязки"
    if (not isinstance(provider, str) or not isinstance(reference, str)
            or not 1 <= len(provider) <= 64 or not 1 <= len(reference) <= 256
            or any(value != value.strip() or not value.isprintable() for value in (provider, reference))):
        raise ОшибкаЧтенияСводкиСклада("Нарушена привязка попытки выдачи")
    if provider != "steam_trade_offer":
        return "Другой источник"
    if not re.fullmatch(r"[0-9]{1,32}", reference):
        raise ОшибкаЧтенияСводкиСклада("Некорректная привязка к обмену Steam")
    return "Есть привязка"


def прочитать_историю_профиля_steam(
    путь: str | Path, владелец: str, *, лимит: int = 50,
    до: int | None = None, только_проверка: bool = False, попытки: bool = False,
) -> tuple[ЗаписьИсторииПрофиляSteam, ...] | None:
    """События владельца до указанной позиции, с текущим исходом в той же транзакции."""
    сформировать_идентификатор_единицы(владелец, "1")
    if type(лимит) is not int or not 1 <= лимит <= _МАКС_ЗАПИСЕЙ_ИСТОРИИ_СКЛАДА:
        raise ValueError("Лимит истории профиля должен быть от 1 до 100")
    if not _допустимая_позиция_истории_steam(до) or type(только_проверка) is not bool or type(попытки) is not bool:
        raise ValueError("Некорректная позиция или фильтр истории профиля Steam")
    try:
        with _снимок_склада_steam(путь) as db:
            if db is None:
                return None
            # Связь с владельцем сохраняется в исходном составе резерва, даже
            # если карту уже освободили и зарезервировали для другого заказа.
            pattern = f"steam-card:v1:{владелец}:*"
            if db.execute("""
                SELECT 1 FROM inventory_units u
                LEFT JOIN reservation_units ru ON ru.reservation_id = u.reservation_id AND ru.unit_id = u.unit_id
                WHERE u.unit_id GLOB ? AND u.state != 'available' AND ru.unit_id IS NULL LIMIT 1
            """, (pattern,)).fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Не подтверждена связь карточки с резервом")
            # У заказа одна попытка. Проверяем число записей о начале и привязке
            # до разбиения на страницы, иначе пропуск или дубль исказит результат.
            if попытки and db.execute("""
                SELECT 1 FROM reservations r
                JOIN delivery_attempts d ON d.order_platform = r.order_platform AND d.order_id = r.order_id
                WHERE r.reservation_id IN (SELECT reservation_id FROM reservation_units WHERE unit_id GLOB ?)
                  AND (d.reservation_id != r.reservation_id
                       OR (SELECT count(*) FROM audit_log a
                           WHERE a.order_platform = d.order_platform AND a.order_id = d.order_id
                             AND a.action = 'delivery_started') != 1
                       OR (SELECT count(*) FROM audit_log a
                           WHERE a.order_platform = d.order_platform AND a.order_id = d.order_id
                             AND a.action = 'delivery_external_reference_attached') != (d.external_provider != ''))
                LIMIT 1
            """, (pattern,)).fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Журнал и попытка выдачи Steam расходятся")
            actions = ("delivery_started",) if попытки else tuple(_ДЕЙСТВИЯ_ПРОФИЛЯ_STEAM)
            links = "d.external_provider, d.external_reference," if попытки else ""
            placeholders = ",".join("?" for _ in actions)
            # Порядок задаёт журнал. Новые записи и одинаковое время не сдвигают страницу.
            boundary = "AND a.audit_id < ?" if до is not None else ""
            params = (*actions, pattern) if до is None else (*actions, pattern, до)
            # Достаточно признака проверки в любой из трёх таблиц. Расхождение
            # состояний должно выявляться при проверке строк, а не скрываться фильтром.
            rows = db.execute(f"""
                SELECT a.audit_id, a.created_at, a.action, r.reservation_id, r.unit_count, r.state,
                       {links}
                       o.state AS order_state, d.state AS delivery_state,
                       o.product_id = r.product_id AND o.quantity = r.quantity
                       AND (d.delivery_id IS NULL OR d.reservation_id = r.reservation_id) AS matches
                FROM audit_log a
                JOIN reservations r ON r.order_platform = a.order_platform AND r.order_id = a.order_id
                JOIN orders o ON o.platform = a.order_platform AND o.order_id = a.order_id
                LEFT JOIN delivery_attempts d ON d.order_platform = a.order_platform AND d.order_id = a.order_id
                WHERE a.action IN ({placeholders}) AND r.reservation_id IN (
                    SELECT reservation_id FROM reservation_units WHERE unit_id GLOB ?
                )
                {boundary}
                AND (? = 0 OR r.state = 'manual_review'
                    OR o.state IN ('manual_review', 'delivery_uncertain')
                    OR d.state IN ('unknown', 'manual_review', 'failed'))
                ORDER BY a.audit_id DESC LIMIT ?
            """, (*params, только_проверка, лимит)).fetchall()
            if not rows:
                return ()
            # Проверяем весь состав каждого резерва один раз, включая единицы
            # вне фильтра. Одно событие набора остаётся одной строкой.
            expected = {row["reservation_id"]: row["unit_count"] for row in rows}
            marks = ",".join("?" for _ in expected)
            if db.execute(f"""
                SELECT 1 FROM delivery_attempts d
                JOIN reservations r ON r.reservation_id = d.reservation_id
                WHERE d.reservation_id IN ({marks})
                  AND (d.order_id != r.order_id OR d.order_platform != r.order_platform) LIMIT 1
            """, tuple(expected)).fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Выдача не соответствует заказу резерва")
            units = db.execute(f"""
                SELECT r.reservation_id, ru.unit_id,
                       u.product_id = r.product_id AND (
                           (r.state = 'released' AND u.reservation_id IS NOT r.reservation_id)
                           OR (u.reservation_id IS r.reservation_id AND u.state = r.state
                               AND u.order_platform IS r.order_platform AND u.order_id IS r.order_id)
                       ) AS matches
                FROM reservations r
                JOIN reservation_units ru ON ru.reservation_id = r.reservation_id
                JOIN inventory_units u ON u.unit_id = ru.unit_id
                WHERE r.reservation_id IN ({marks}) ORDER BY r.reservation_id, ru.unit_id
            """, tuple(expected))
            for key, group in groupby(units, key=lambda row: row["reservation_id"]):
                _проверить_состав_steam(group, владелец, expected.pop(key))
            if expected:
                raise ОшибкаЧтенияСводкиСклада("Состав резерва Steam отсутствует")
            events = []
            for row in rows:
                delivery = row["delivery_state"]
                state = _СОСТОЯНИЯ_ПРОФИЛЯ_STEAM.get((row["state"], row["order_state"], delivery))
                if (not row["matches"] or not state
                        or (row["action"] == "reservation_released" and row["state"] != "released")
                        or (row["action"] in _ИСХОДЫ_СОБЫТИЯ_STEAM
                            and delivery not in _ИСХОДЫ_СОБЫТИЯ_STEAM[row["action"]])):
                    raise ОшибкаЧтенияСводкиСклада("Событие, заказ и резерв Steam расходятся")
                events.append(ЗаписьИсторииПрофиляSteam(
                    row["created_at"], _ДЕЙСТВИЯ_ПРОФИЛЯ_STEAM[row["action"]], row["unit_count"], state,
                    позиция=row["audit_id"],
                    обмен=_состояние_привязки_обмена(row["external_provider"], row["external_reference"])
                    if попытки else None,
                ))
            return tuple(events)
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада("История профиля Steam недоступна") from None


def прочитать_состояния_единиц(путь: str | Path, units) -> dict[str, str | None] | None:
    """Прочитать состояния точной карты складских единиц без миграций и записи.

    Результат содержит только запрошенные ID: состояние либо ``None``, если
    единица ещё не зарегистрирована в ядре. Несовпадение товара закрывает
    проверку, чтобы вызывающий код не считал чужую запись свободным остатком.
    """
    pairs = проверить_карту_единиц(units)
    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_file() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            connection.execute("BEGIN")
            if int(connection.execute("PRAGMA user_version").fetchone()[0]) != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи базы торгового ядра повреждены")

            result: dict[str, str | None] = {unit: None for unit, _product in pairs}
            for offset in range(0, len(pairs), 900):
                batch = pairs[offset:offset + 900]
                placeholders = ",".join("?" for _ in batch)
                # После освобождения резерва его состав остаётся в истории.
                # Индекс reservation_units_by_unit позволяет проверить только запрошенные ID.
                rows = connection.execute(
                    f"""SELECT u.unit_id, u.product_id, u.state, u.reservation_id, u.order_platform, u.order_id,
                               EXISTS (
                                   SELECT 1 FROM reservation_units ru
                                   JOIN reservations r ON r.reservation_id = ru.reservation_id
                                   WHERE u.state = 'available' AND ru.unit_id = u.unit_id AND r.state != 'released'
                               ) AS conflicting_reservation
                        FROM inventory_units u WHERE u.unit_id IN ({placeholders})""",
                    tuple(unit for unit, _product in batch),
                ).fetchall()
                expected_products = dict(batch)
                for row in rows:
                    unit, product, state = row["unit_id"], row["product_id"], row["state"]
                    if (
                        not isinstance(unit, str)
                        or unit not in expected_products
                        or product != expected_products[unit]
                        or state not in _СТАТУСЫ_ЕДИНИЦ
                        or row["conflicting_reservation"]
                        or (
                            state == "available"
                            and any(row[key] is not None for key in (
                                "reservation_id", "order_platform", "order_id",
                            ))
                        )
                    ):
                        raise ОшибкаЧтенияСводкиСклада(
                            "Состояние складской единицы не подтверждено"
                        )
                    result[unit] = state
            return result
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        raise ОшибкаЧтенияСводкиСклада("База торгового ядра недоступна") from exc


def прочитать_сводку_склада(путь: str | Path) -> СводкаСкладаЯдра | None:
    """Прочитать только агрегаты из существующей БД, не создавая и не мигрируя её."""
    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            rows = connection.execute(
                "SELECT state, COUNT(*) AS quantity FROM inventory_units GROUP BY state"
            ).fetchall()
            counts = {state: 0 for state in _СТАТУСЫ_ЕДИНИЦ}
            for row in rows:
                state = row["state"]
                quantity = row["quantity"]
                if state not in counts or type(quantity) is not int or quantity < 0:
                    raise ОшибкаЧтенияСводкиСклада("Состояние локального склада не подтверждено")
                counts[state] = quantity
            return СводкаСкладаЯдра(
                доступно=counts["available"],
                зарезервировано=counts["reserved"],
                использовано=counts["consumed"],
                ручная_проверка=counts["manual_review"],
            )
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_сводку_очереди(
    путь: str | Path,
    источник: str = "Playerok",
    *,
    сейчас: float | None = None,
    включить_аренды: bool = False,
) -> dict[str, int] | None:
    """Прочитать безопасные агрегаты очереди, не создавая и не меняя базу."""
    if not isinstance(источник, str) or источник not in {"Playerok", "FunPay"}:
        raise ValueError("Источник очереди не поддерживается")
    now = time.time() if сейчас is None else сейчас
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        raise ValueError("Время для сводки очереди задано некорректно")

    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_file():
            raise ОшибкаЧтенияСводкиОчереди(
                "Путь базы торгового ядра не является обычным файлом"
            )
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            connection.execute("BEGIN")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиОчереди(
                    "Версия схемы торгового ядра не подтверждена"
                )
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиОчереди(
                    "Проверка локальной базы торгового ядра не пройдена"
                )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиОчереди(
                    "Связи локальной базы торгового ядра повреждены"
                )
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(marketplace_events)"
                ).fetchall()
            }
            if not {"source", "state", "available_at"}.issubset(columns):
                raise ОшибкаЧтенияСводкиОчереди(
                    "Схема очереди торгового ядра не подтверждена"
                )

            invalid = connection.execute(
                "SELECT 1 FROM marketplace_events "
                "WHERE source = ? AND (state NOT IN "
                "('pending', 'processing', 'processed', 'manual_review') "
                "OR (state = 'pending' AND typeof(available_at) NOT IN ('integer', 'real'))) "
                "LIMIT 1",
                (источник,),
            ).fetchone()
            if invalid is not None:
                raise ОшибкаЧтенияСводкиОчереди(
                    "Состояние локальной очереди не подтверждено"
                )
            row = connection.execute(
                "SELECT "
                "COALESCE(SUM(CASE WHEN state = 'pending' AND available_at <= ? THEN 1 ELSE 0 END), 0) AS ready, "
                "COALESCE(SUM(CASE WHEN state = 'pending' AND available_at > ? THEN 1 ELSE 0 END), 0) AS delayed, "
                "COALESCE(SUM(CASE WHEN state = 'processing' THEN 1 ELSE 0 END), 0) AS processing, "
                "COALESCE(SUM(CASE WHEN state = 'manual_review' THEN 1 ELSE 0 END), 0) AS manual_review, "
                "COALESCE(SUM(CASE WHEN state = 'processed' THEN 1 ELSE 0 END), 0) AS done "
                "FROM marketplace_events WHERE source = ?",
                (now, now, источник),
            ).fetchone()
            counts = tuple(row[name] for name in (
                "ready", "delayed", "processing", "manual_review", "done",
            ))
            if any(type(value) is not int or value < 0 for value in counts):
                raise ОшибкаЧтенияСводкиОчереди(
                    "Счётчики локальной очереди не подтверждены"
                )
            leases = прочитать_счётчики_аренды(connection, источник, now) if включить_аренды else {}
            return {
                "готово": counts[0],
                "отложено": counts[1],
                "обрабатывается": counts[2],
                "ручная_проверка": counts[3],
                "завершено": counts[4],
                **leases,
            }
    except ОшибкаЧтенияСводкиОчереди:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиОчереди(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_сводку_заказов(путь: str | Path) -> dict[str, int] | None:
    """Прочитать только подтверждённые агрегаты статусов заказов ядра."""
    в_работе = СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ
    ручная_проверка = СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value
    выдача_не_подтверждена = СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиЗаказов(
                "Путь базы торгового ядра не является обычным файлом"
            )
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиЗаказов(
                    "Версия схемы торгового ядра не подтверждена"
                )
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиЗаказов(
                    "Проверка локальной базы торгового ядра не пройдена"
                )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиЗаказов(
                    "Связи локальной базы торгового ядра повреждены"
                )
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(marketplace_order_snapshots)"
                ).fetchall()
            }
            if not {"platform", "order_id", "state"}.issubset(columns):
                raise ОшибкаЧтенияСводкиЗаказов(
                    "Схема снимков заказов не подтверждена"
                )

            allowed = {
                state.value for state in СостояниеЗаказа
            }
            invalid = connection.execute(
                "SELECT 1 FROM marketplace_order_snapshots "
                "WHERE state NOT IN (" + ",".join("?" for _ in allowed) + ") LIMIT 1",
                tuple(sorted(allowed)),
            ).fetchone()
            if invalid is not None:
                raise ОшибкаЧтенияСводкиЗаказов(
                    "Состояния локальных заказов не подтверждены"
                )
            rows = connection.execute(
                "SELECT state, COUNT(*) AS quantity "
                "FROM marketplace_order_snapshots GROUP BY state"
            ).fetchall()
            counts = {row["state"]: row["quantity"] for row in rows}
            if any(
                not isinstance(state, str)
                or state not in allowed
                or type(quantity) is not int
                or quantity < 0
                for state, quantity in counts.items()
            ):
                raise ОшибкаЧтенияСводкиЗаказов(
                    "Счётчики локальных заказов не подтверждены"
                )
            return {
                "всего": sum(counts.values()),
                "в_работе": sum(counts.get(state, 0) for state in в_работе),
                "ручная_проверка": counts.get(ручная_проверка, 0),
                "выдача_не_подтверждена": counts.get(выдача_не_подтверждена, 0),
            }
    except ОшибкаЧтенияСводкиЗаказов:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиЗаказов(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_историю_заказа(
    путь: str | Path,
    площадка: str,
    заказ_id: str,
    *,
    лимит: int = 20,
) -> tuple[ЗаписьИсторииЗаказа, ...] | None:
    """Читает ограниченную историю точного заказа из SQLite строго без записи."""
    for value, label in ((площадка, "Площадка"), (заказ_id, "Идентификатор заказа")):
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError(f"{label} для истории заказа задан некорректно")
    if (
        isinstance(лимит, bool)
        or not isinstance(лимит, int)
        or not 1 <= лимит <= _МАКС_ЗАПИСЕЙ_ИСТОРИИ_ЗАКАЗА
    ):
        raise ValueError("Лимит истории заказа должен быть от 1 до 50")

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(audit_log)").fetchall()
            }
            if not {"audit_id", "order_platform", "order_id", "action", "created_at"}.issubset(columns):
                raise ОшибкаЧтенияСводкиСклада("Схема аудита заказов не подтверждена")
            rows = connection.execute(
                """SELECT action, created_at FROM audit_log
                   WHERE order_platform = ? AND order_id = ?
                   ORDER BY audit_id DESC LIMIT ?""",
                (площадка.strip(), заказ_id.strip(), лимит),
            ).fetchall()
            try:
                return tuple(
                    ЗаписьИсторииЗаказа(
                        дата_время=row["created_at"],
                        действие=_ДЕЙСТВИЯ_АУДИТА.get(row["action"], "Системное событие"),
                    )
                    for row in reversed(rows)
                )
            except (TypeError, ValueError):
                raise ОшибкаЧтенияСводкиСклада("История заказов содержит неподтверждённые данные") from None
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_историю_операций_склада(
    путь: str | Path,
    *,
    лимит: int = 50,
) -> tuple[ЗаписьИсторииСклада, ...] | None:
    """Читает ограниченный список разрешённых операций склада строго без записи."""
    if (
        isinstance(лимит, bool)
        or not isinstance(лимит, int)
        or not 1 <= лимит <= _МАКС_ЗАПИСЕЙ_ИСТОРИИ_СКЛАДА
    ):
        raise ValueError("Лимит истории склада должен быть от 1 до 100")

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(audit_log)").fetchall()
            }
            required = {
                "audit_id", "order_platform", "order_id", "action", "details_json", "created_at",
            }
            if not required.issubset(columns):
                raise ОшибкаЧтенияСводкиСклада("Схема аудита склада не подтверждена")
            actions = tuple(_ДЕЙСТВИЯ_СКЛАДА)
            placeholders = ",".join("?" for _ in actions)
            rows = connection.execute(
                f"""SELECT order_platform, order_id, action, details_json, created_at FROM audit_log
                    WHERE action IN ({placeholders})
                      AND (action NOT IN ('inventory_units_added', 'inventory_units_reconciled')
                           OR order_platform = 'inventory')
                    ORDER BY audit_id DESC LIMIT ?""",
                (*actions, лимит),
            ).fetchall()
            result = []
            for row in reversed(rows):
                try:
                    details = json.loads(row["details_json"])
                except (TypeError, ValueError):
                    details = {}
                if not isinstance(details, dict):
                    details = {}
                product_id = details.get("product_id")
                if row["action"] == "inventory_units_added":
                    product_id = row["order_id"]
                if not isinstance(product_id, str):
                    product_id = None
                quantity = details.get("quantity", details.get("unit_count"))
                if isinstance(quantity, bool) or not isinstance(quantity, int):
                    quantity = None
                try:
                    result.append(ЗаписьИсторииСклада(
                        дата_время=row["created_at"],
                        действие=_ДЕЙСТВИЯ_СКЛАДА[row["action"]],
                        товар_id=product_id,
                        количество=quantity,
                    ))
                except (TypeError, ValueError):
                    raise ОшибкаЧтенияСводкиСклада(
                        "История склада содержит неподтверждённые данные"
                    ) from None
            return tuple(result)
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None

@dataclass(frozen=True)
class ЗаписьДействияЯдра:
    """Безопасная строка общего журнала без идентификаторов и деталей аудита."""

    дата_время: str
    действие: str
    область: str

    def __post_init__(self) -> None:
        if not isinstance(self.дата_время, str) or not 1 <= len(self.дата_время) <= 40:
            raise ValueError("Время действия ядра не подтверждено")
        try:
            parsed = datetime.fromisoformat(self.дата_время.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError("Время действия ядра не подтверждено") from None
        if parsed.tzinfo is None:
            raise ValueError("Время действия ядра не подтверждено")
        actions = {"Заказы": _ДЕЙСТВИЯ_АУДИТА, "Склад": _ДЕЙСТВИЯ_СКЛАДА}
        if self.область not in actions or self.действие not in actions[self.область].values():
            raise ValueError("Действие ядра не подтверждено")


def прочитать_последние_действия_ядра(
    путь: str | Path, *, лимит: int = 5,
) -> tuple[ЗаписьДействияЯдра, ...] | None:
    """Последние разрешённые действия заказов и склада, новые первыми.

    Отсутствующая БД возвращает None, пустая история возвращает пустой кортеж.
    Поля order_id и details_json не запрашиваются.
    """
    if type(лимит) is not int or not 1 <= лимит <= 50:
        raise ValueError("Лимит действий ядра должен быть от 1 до 50")

    order_actions = tuple(_ДЕЙСТВИЯ_АУДИТА)
    stock_actions = ("inventory_units_added", "inventory_units_reconciled")
    order_marks = ",".join("?" for _ in order_actions)
    stock_marks = ",".join("?" for _ in stock_actions)
    try:
        path = Path(путь).expanduser()
        if path.is_symlink():
            raise ОшибкаЧтенияСводкиСклада("Недопустимый путь базы торгового ядра")
        # Общий снимок проверяет версию, целостность и открывается только для чтения.
        with _снимок_склада_steam(path) as db:
            if db is None:
                return None
            columns = {row["name"] for row in db.execute("PRAGMA table_info(audit_log)")}
            if not {"audit_id", "order_platform", "action", "created_at"}.issubset(columns):
                raise ОшибкаЧтенияСводкиСклада("Схема аудита торгового ядра не подтверждена")
            rows = db.execute(
                f"""SELECT order_platform, action, created_at FROM audit_log
                    WHERE (order_platform IN ('FunPay', 'Playerok') AND action IN ({order_marks}))
                       OR (order_platform = 'inventory' AND action IN ({stock_marks}))
                       OR (order_platform = 'supplier' AND action = 'supplier_stock_received')
                    ORDER BY audit_id DESC LIMIT ?""",
                (*order_actions, *stock_actions, лимит),
            ).fetchall()
            result = []
            for row in rows:
                platform, action = row["order_platform"], row["action"]
                area = "Склад" if platform in {"inventory", "supplier"} else "Заказы"
                labels = _ДЕЙСТВИЯ_СКЛАДА if area == "Склад" else _ДЕЙСТВИЯ_АУДИТА
                result.append(ЗаписьДействияЯдра(row["created_at"], labels[action], area))
            return tuple(result)
    except ОшибкаЧтенияСводкиСклада:
        raise ОшибкаЧтенияСводкиСклада("Журнал торгового ядра недоступен или повреждён") from None
    except (OSError, sqlite3.Error, TypeError, ValueError, KeyError):
        raise ОшибкаЧтенияСводкиСклада("Журнал торгового ядра недоступен или повреждён") from None
