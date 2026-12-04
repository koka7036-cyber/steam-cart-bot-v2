"""Изолированная репетиция миграции с временной или подтверждённой staging SQLite."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
from typing import Any

from services.legacy_migration_audit import (
    _ссылка_или_точка_перекрепления,
    проверить_структуры,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asset_identity import (
    разобрать_идентификатор_единицы,
    сформировать_идентификатор_единицы,
)
from services.trading_core import СостояниеЗаказа


_ПОЛЯ_КАРТЫ = {
    "asset_to_unit",
    "asset_to_product",
    "order_to_product",
    "order_to_quantity",
    "status_to_core_state",
    "order_to_reservation_state",
}
_КОДЫ_ТОЛЬКО_PRODUCTION = {
    "идентичность_заказа_и_товара_не_подтверждена",
    "источник_ledger_не_подтверждён",
    "live_steam_inventory_не_сверен",
    "импорт_в_sqlite_не_реализован",
}
_ПРОИЗВОДСТВЕННЫЕ_ОГРАНИЧЕНИЯ = (
    "источник_ledger_не_подтверждён",
    "live_steam_inventory_не_сверен",
    "требуется_отдельное_разрешение_на_cutover",
)
_STABLE_FUNPAY_ID = re.compile(r"[A-Za-z0-9]{4,24}\Z", re.ASCII)
_RESERVATION_STATES = {"reserved", "consumed", "manual_review"}


@dataclass(frozen=True)
class ОтчётРепетиции:
    готова: bool
    production_ready: bool
    заказов: int
    единиц: int
    зарезервированных_единиц: int
    списанных_единиц: int
    sqlite_целостна: bool | None
    sqlite_восстановление_проверено: bool | None
    sqlite_sha256: str | None
    препятствия: tuple[str, ...]
    производственные_ограничения: tuple[str, ...] = _ПРОИЗВОДСТВЕННЫЕ_ОГРАНИЧЕНИЯ


@dataclass(frozen=True)
class _Заказ:
    ledger_key: str
    order_id: str
    product_id: str
    quantity: int
    state: str
    reservation_state: str | None
    units: tuple[str, ...]


def _safe_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if (
        not normalized
        or len(normalized) > 256
        or any(ord(char) < 32 or ord(char) == 127 for char in normalized)
    ):
        return None
    return normalized


def _safe_asset(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    normalized = str(value)
    return normalized if normalized.isascii() and normalized.isdigit() else None


def _steam_owner(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return разобрать_идентификатор_единицы(
            сформировать_идентификатор_единицы(value, "1")
        ).steamid64
    except (TypeError, ValueError):
        return None


def _report(
    blockers: set[str] | list[str] | tuple[str, ...],
    *,
    orders: int = 0,
    units: int = 0,
    reserved: int = 0,
    consumed: int = 0,
    integrity: bool | None = None,
    restore_verified: bool | None = None,
    digest: str | None = None,
) -> ОтчётРепетиции:
    unique = tuple(sorted(set(blockers)))
    return ОтчётРепетиции(
        готова=not unique and integrity is True and restore_verified is True,
        production_ready=False,
        заказов=orders,
        единиц=units,
        зарезервированных_единиц=reserved,
        списанных_единиц=consumed,
        sqlite_целостна=integrity,
        sqlite_восстановление_проверено=restore_verified,
        sqlite_sha256=digest,
        препятствия=unique,
    )


def _подпись_базы(path: Path) -> tuple[object, ...]:
    таблицы = (
        ("orders", "platform, order_id"),
        ("inventory_units", "unit_id"),
        ("reservations", "reservation_id"),
        ("reservation_units", "reservation_id, ordinal"),
    )
    with closing(sqlite3.connect(path, timeout=5)) as connection:
        версия = connection.execute("PRAGMA user_version").fetchone()[0]
        строки = tuple(
            (
                table,
                tuple(connection.execute(f"SELECT * FROM {table} ORDER BY {ordering}")),
            )
            for table, ordering in таблицы
        )
    return версия, *строки


def _проверить_восстановление(source: Path, restored: Path) -> bool:
    """Проверить backup/restore на изолированной копии staging SQLite."""
    try:
        with closing(sqlite3.connect(source, timeout=5)) as source_connection:
            with closing(sqlite3.connect(restored, timeout=5)) as restored_connection:
                source_connection.backup(restored_connection)
        with closing(sqlite3.connect(restored, timeout=5)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                return False
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                return False
        восстановленное_хранилище = SQLiteТорговоеХранилище(restored)
        return (
            восстановленное_хранилище.проверить_целостность().здорово
            and _подпись_базы(source) == _подпись_базы(restored)
        )
    except (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError):
        return False


def _validate_staging_output(
    output: str | Path | None,
    confirmed: bool,
) -> Path | None:
    if output is None:
        if confirmed is not False:
            raise ValueError
        return None
    if confirmed is not True:
        raise ValueError
    path = Path(output).expanduser()
    if (
        not path.is_absolute()
        or ".." in path.parts
        or path.suffix.casefold() != ".sqlite3"
    ):
        raise ValueError
    for parent in reversed(path.parents):
        details = parent.lstat()
        if _ссылка_или_точка_перекрепления(details) or not stat.S_ISDIR(details.st_mode):
            raise ValueError
    try:
        path.lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            Path(str(path) + suffix).lstat()
        except FileNotFoundError:
            continue
        raise ValueError
    return path


def репетировать_миграцию(
    заказы: object,
    инвентарь: object,
    карта: object,
    *,
    staging_output: str | Path | None = None,
    staging_confirmed: bool = False,
) -> ОтчётРепетиции:
    """Построить и проверить SQLite-снимок из явно заданных legacy-связей.

    По умолчанию снимок удаляется вместе с временным каталогом. При явно
    подтверждённом ``staging_output`` проверенный файл атомарно публикуется по
    указанному пути. В любом режиме ``production_ready`` остаётся ``False``.
    """
    try:
        staging_path = _validate_staging_output(staging_output, staging_confirmed)
    except (OSError, TypeError, ValueError, RuntimeError):
        return _report({"staging_назначение_небезопасно"})

    try:
        if not isinstance(заказы, Mapping) or not isinstance(заказы.get("orders"), Mapping):
            return _report({"неподдерживаемая_структура_ledger"})
        if not isinstance(инвентарь, Mapping) or not isinstance(инвентарь.get("games"), Mapping):
            return _report({"неподдерживаемая_структура_инвентаря"})
        if not isinstance(карта, Mapping) or set(карта) != _ПОЛЯ_КАРТЫ:
            return _report({"карта_миграции_неполная_или_неподдерживаемая"})

        orders_report = проверить_структуры(заказы, инвентарь)
        blockers = set(orders_report.препятствия) - _КОДЫ_ТОЛЬКО_PRODUCTION
        if blockers:
            return _report(
                blockers, orders=orders_report.всего_заказов,
                units=orders_report.единиц_инвентаря,
            )

        legacy_orders = заказы["orders"]
        legacy_games = инвентарь["games"]
        inventory_owner = инвентарь.get("steamid64")
        if inventory_owner is not None:
            try:
                inventory_owner = _steam_owner(inventory_owner)
                if inventory_owner is None:
                    raise ValueError
            except (TypeError, ValueError):
                blockers.add("steam_владелец_кэша_некорректен")
                inventory_owner = None
        assets: dict[str, tuple[str, str, str | None, str | None]] = {}
        steam_owner_by_asset: dict[str, str] = {}
        # asset_id -> (unit_id, product_id, reservation_state, owner_order_id)
        for game_cards in legacy_games.values():
            if not isinstance(game_cards, Mapping):
                blockers.add("повреждённая_структура_инвентаря")
                continue
            for card_assets in game_cards.values():
                if not isinstance(card_assets, list):
                    blockers.add("повреждённая_структура_инвентаря")
                    continue
                for raw_asset in card_assets:
                    asset_id = _safe_asset(raw_asset)
                    if asset_id is None:
                        blockers.add("некорректный_asset_id")
                    else:
                        assets[asset_id] = ("", "", None, None)
                        if inventory_owner is not None:
                            steam_owner_by_asset[asset_id] = inventory_owner

        prepared_orders: list[_Заказ] = []
        order_keys_with_units: set[str] = set()
        consumed_owner_by_asset: dict[str, str] = {}
        seen_order_ids: set[str] = set()
        for raw_key, record in legacy_orders.items():
            ledger_key = _safe_id(raw_key)
            if ledger_key is None or not isinstance(record, Mapping):
                blockers.add("повреждённая_запись_заказа")
                continue
            raw_order_id = record.get("funpay_order_number")
            if not isinstance(raw_order_id, str) or not _STABLE_FUNPAY_ID.fullmatch(raw_order_id):
                blockers.add("стабильный_funpay_order_id_неподтверждён")
                continue
            order_id = raw_order_id.upper()
            if order_id in seen_order_ids:
                blockers.add("дублируется_funpay_order_id")
                continue
            seen_order_ids.add(order_id)

            product_id = _safe_id(
                карта["order_to_product"].get(ledger_key)
                if isinstance(карта["order_to_product"], Mapping) else None
            )
            quantity = (
                карта["order_to_quantity"].get(ledger_key)
                if isinstance(карта["order_to_quantity"], Mapping) else None
            )
            raw_status = record.get("status")
            state_map = карта["status_to_core_state"]
            raw_state = state_map.get(raw_status) if isinstance(state_map, Mapping) else None
            try:
                core_state = СостояниеЗаказа(raw_state).value
            except (TypeError, ValueError):
                blockers.add("состояние_не_сопоставлено")
                continue
            if product_id is None:
                blockers.add("товар_заказа_не_сопоставлен")
            if (
                isinstance(quantity, bool) or not isinstance(quantity, int)
                or quantity < 1 or quantity > 10_000
            ):
                blockers.add("количество_заказа_некорректно")

            reservation = record.get("reservation")
            reservation_assets: tuple[str, ...] = ()
            if reservation is not None:
                if not isinstance(reservation, Mapping) or not isinstance(reservation.get("asset_ids"), list):
                    blockers.add("структура_резерва_некорректна")
                    continue
                normalized = tuple(_safe_asset(value) for value in reservation["asset_ids"])
                if not normalized or any(value is None for value in normalized):
                    blockers.add("asset_id_резерва_некорректен")
                    continue
                reservation_assets = tuple(value for value in normalized if value is not None)

            consumed_raw = record.get("consumed_asset_ids", [])
            if not isinstance(consumed_raw, list):
                blockers.add("список_списаний_некорректен")
                continue
            consumed_assets_normalized = tuple(_safe_asset(value) for value in consumed_raw)
            if any(value is None for value in consumed_assets_normalized):
                blockers.add("asset_id_списания_некорректен")
                continue
            consumed_assets = tuple(value for value in consumed_assets_normalized if value is not None)
            if reservation_assets and consumed_assets:
                blockers.add("смешанные_состояния_резерва_неподдерживаются")
                continue
            order_assets = reservation_assets or consumed_assets
            if order_assets and inventory_owner is not None:
                raw_owner = (
                    reservation.get("steamid64")
                    if reservation_assets and isinstance(reservation, Mapping)
                    else record.get("consumed_steamid64")
                )
                order_owner = _steam_owner(raw_owner)
                if order_owner is None:
                    blockers.add("steam_owner_legacy_reservation_не_подтверждён")
                else:
                    for asset_id in order_assets:
                        previous_owner = steam_owner_by_asset.get(asset_id)
                        if previous_owner is not None and previous_owner != order_owner:
                            blockers.add("steam_asset_owner_конфликтует_в_legacy_данных")
                        steam_owner_by_asset[asset_id] = order_owner
            if core_state in {
                СостояниеЗаказа.ВЫДАН.value,
                СостояниеЗаказа.ЗАВЕРШЁН.value,
            } and not order_assets:
                blockers.add("выданный_заказ_без_списанных_единиц")
            reservation_state: str | None = None
            if order_assets:
                order_keys_with_units.add(ledger_key)
                state_map_for_order = карта["order_to_reservation_state"]
                state_value = (
                    state_map_for_order.get(ledger_key)
                    if isinstance(state_map_for_order, Mapping) else None
                )
                if state_value not in _RESERVATION_STATES:
                    blockers.add("состояние_резерва_не_сопоставлено")
                    continue
                reservation_state = state_value
                if isinstance(quantity, int) and not isinstance(quantity, bool) and quantity != len(order_assets):
                    blockers.add("количество_заказа_не_совпадает_с_резервом")
                if reservation_state == "reserved" and core_state != СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value:
                    blockers.add("активный_резерв_требует_состояние_reserved")
                elif reservation_state == "consumed" and core_state not in {
                    СостояниеЗаказа.ВЫДАН.value, СостояниеЗаказа.ЗАВЕРШЁН.value,
                }:
                    blockers.add("списанные_единицы_требуют_состояние_delivered_или_completed")
                elif reservation_state == "manual_review" and core_state not in {
                    СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value,
                    СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value,
                }:
                    blockers.add("резерв_manual_review_требует_состояние_ручной_проверки")
                for asset_id in order_assets:
                    if asset_id not in assets:
                        assets[asset_id] = ("", "", None, None)
                    previous = assets[asset_id]
                    assets[asset_id] = (previous[0], previous[1], reservation_state, order_id)
                    if consumed_assets:
                        consumed_owner_by_asset[asset_id] = ledger_key
            prepared_orders.append(_Заказ(
                ledger_key, order_id, product_id or "", quantity if isinstance(quantity, int) else 0,
                core_state, reservation_state, order_assets,
            ))

        global_consumed = заказы.get("consumed_asset_ids", [])
        if not isinstance(global_consumed, list):
            blockers.add("список_глобальных_списаний_некорректен")
        else:
            for raw_asset in global_consumed:
                asset_id = _safe_asset(raw_asset)
                if asset_id is None:
                    blockers.add("asset_id_глобального_списания_некорректен")
                elif asset_id not in consumed_owner_by_asset:
                    blockers.add("списанный_asset_без_владельца_заказа")

        expected_assets = set(assets)
        for field, blocker in (
            ("asset_to_unit", "asset_to_unit_не_полная"),
            ("asset_to_product", "asset_to_product_не_полная"),
        ):
            mapping = карта.get(field)
            if not isinstance(mapping, Mapping) or set(mapping) != expected_assets:
                blockers.add(blocker)

        order_products = карта.get("order_to_product")
        order_quantities = карта.get("order_to_quantity")
        if not isinstance(order_products, Mapping) or set(order_products) != set(legacy_orders):
            blockers.add("order_to_product_не_полная")
        if not isinstance(order_quantities, Mapping) or set(order_quantities) != set(legacy_orders):
            blockers.add("order_to_quantity_не_полная")
        reservation_map = карта.get("order_to_reservation_state")
        if not isinstance(reservation_map, Mapping) or set(reservation_map) != order_keys_with_units:
            blockers.add("order_to_reservation_state_не_полная")

        statuses = {
            record.get("status") for record in legacy_orders.values()
            if isinstance(record, Mapping) and isinstance(record.get("status"), str)
        }
        status_map = карта.get("status_to_core_state")
        if not isinstance(status_map, Mapping) or set(status_map) != statuses:
            blockers.add("status_to_core_state_не_полная")

        normalized_assets: dict[str, tuple[str, str, str | None, str | None]] = {}
        unit_ids: set[str] = set()
        product_by_asset = карта.get("asset_to_product")
        unit_by_asset = карта.get("asset_to_unit")
        if isinstance(product_by_asset, Mapping) and isinstance(unit_by_asset, Mapping):
            for asset_id, (_, _, reservation_state, owner) in assets.items():
                unit_id = _safe_id(unit_by_asset.get(asset_id))
                product_id = _safe_id(product_by_asset.get(asset_id))
                if unit_id is None or product_id is None:
                    blockers.add("asset_unit_или_product_id_некорректен")
                    continue
                expected_owner = steam_owner_by_asset.get(asset_id, inventory_owner)
                if expected_owner is not None:
                    try:
                        reference = разобрать_идентификатор_единицы(unit_id)
                    except (TypeError, ValueError):
                        blockers.add("steam_asset_owner_не_совпадает_с_картой")
                    else:
                        if (
                            reference.steamid64 != expected_owner
                            or reference.asset_id != asset_id
                        ):
                            blockers.add("steam_asset_owner_не_совпадает_с_картой")
                if unit_id in unit_ids:
                    blockers.add("unit_id_повторяется")
                unit_ids.add(unit_id)
                if owner is not None:
                    order = next((item for item in prepared_orders if item.order_id == owner), None)
                    if order is None or order.product_id != product_id:
                        blockers.add("product_id_актива_не_совпадает_с_заказом")
                normalized_assets[asset_id] = (unit_id, product_id, reservation_state, owner)

        if blockers:
            return _report(
                blockers, orders=len(prepared_orders), units=len(assets),
                reserved=sum(1 for row in assets.values() if row[2] == "reserved"),
                consumed=sum(1 for row in assets.values() if row[2] == "consumed"),
            )

        temporary_options = {"prefix": "steam-cart-migration-"}
        if staging_path is not None:
            temporary_options["dir"] = str(staging_path.parent)
        with tempfile.TemporaryDirectory(**temporary_options) as temporary_directory:
            database_path = Path(temporary_directory) / "rehearsal.sqlite3"
            restored_path = Path(temporary_directory) / "rehearsal-restored.sqlite3"
            store = SQLiteТорговоеХранилище(database_path)
            reservation_id_by_order: dict[str, str] = {}
            idempotency_by_order: dict[str, str] = {}
            for order in prepared_orders:
                idempotency_by_order[order.order_id] = "legacy:" + hashlib.sha256(
                    f"FunPay:{order.order_id}".encode("utf-8")
                ).hexdigest()
                if order.units:
                    reservation_id_by_order[order.order_id] = "legacy:" + hashlib.sha256(
                        f"reservation:FunPay:{order.order_id}".encode("utf-8")
                    ).hexdigest()

            with closing(sqlite3.connect(database_path, timeout=5)) as connection:
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("BEGIN IMMEDIATE")
                connection.executemany(
                    """INSERT INTO orders(platform, order_id, product_id, quantity, state, idempotency_key)
                       VALUES ('FunPay', ?, ?, ?, ?, ?)""",
                    ((item.order_id, item.product_id, item.quantity, item.state,
                      idempotency_by_order[item.order_id]) for item in prepared_orders),
                )
                connection.executemany(
                    """INSERT INTO reservations(
                           reservation_id, order_platform, order_id, product_id,
                           quantity, state, unit_count
                       ) VALUES ('legacy:' || ?, 'FunPay', ?, ?, ?, ?, ?)""",
                    ((
                        hashlib.sha256(f"reservation:FunPay:{item.order_id}".encode("utf-8")).hexdigest(),
                        item.order_id, item.product_id, item.quantity, item.reservation_state,
                        len(item.units),
                    ) for item in prepared_orders if item.units),
                )
                for asset_id, (unit_id, product_id, reservation_state, owner) in normalized_assets.items():
                    if reservation_state is None or owner is None:
                        connection.execute(
                            "INSERT INTO inventory_units(unit_id, product_id, state) VALUES (?, ?, 'available')",
                            (unit_id, product_id),
                        )
                    else:
                        connection.execute(
                            """INSERT INTO inventory_units(
                                   unit_id, product_id, state, reservation_id, order_platform, order_id
                               ) VALUES (?, ?, ?, ?, 'FunPay', ?)""",
                            (
                                unit_id, product_id, reservation_state,
                                reservation_id_by_order[owner], owner,
                            ),
                        )
                for item in prepared_orders:
                    if item.units:
                        reservation_id = reservation_id_by_order[item.order_id]
                        connection.executemany(
                            "INSERT INTO reservation_units(reservation_id, unit_id, ordinal) VALUES (?, ?, ?)",
                            ((reservation_id, normalized_assets[asset_id][0], ordinal)
                             for ordinal, asset_id in enumerate(item.units)),
                        )
                connection.commit()

            integrity = store.проверить_целостность()
            if not integrity.здорово:
                return _report(
                    {"sqlite_целостность_не_подтверждена"},
                    orders=len(prepared_orders), units=len(normalized_assets),
                    reserved=sum(1 for row in normalized_assets.values() if row[2] == "reserved"),
                    consumed=sum(1 for row in normalized_assets.values() if row[2] == "consumed"),
                    integrity=False,
                )
            with closing(sqlite3.connect(database_path, timeout=5)) as connection:
                actual_orders = connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
                actual_units = connection.execute("SELECT COUNT(*) FROM inventory_units").fetchone()[0]
                actual_reservations = connection.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
            if (
                actual_orders != len(prepared_orders)
                or actual_units != len(normalized_assets)
                or actual_reservations != len(reservation_id_by_order)
            ):
                return _report(
                    {"число_записей_staging_sqlite_расходится"},
                    orders=actual_orders, units=actual_units,
                    integrity=False,
                )
            restore_verified = _проверить_восстановление(database_path, restored_path)
            if not restore_verified:
                return _report(
                    {"sqlite_восстановление_не_подтверждено"},
                    orders=actual_orders, units=actual_units,
                    reserved=sum(1 for row in normalized_assets.values() if row[2] == "reserved"),
                    consumed=sum(1 for row in normalized_assets.values() if row[2] == "consumed"),
                    integrity=True, restore_verified=False,
                )
            digest = hashlib.sha256(database_path.read_bytes()).hexdigest()
            if staging_path is not None:
                try:
                    # A hard link publishes the already-verified database atomically
                    # and fails if another process created the destination meanwhile.
                    os.link(database_path, staging_path)
                except FileExistsError:
                    return _report(
                        {"staging_назначение_уже_существует"},
                        orders=actual_orders, units=actual_units,
                        reserved=sum(1 for row in normalized_assets.values() if row[2] == "reserved"),
                        consumed=sum(1 for row in normalized_assets.values() if row[2] == "consumed"),
                        integrity=True, restore_verified=True,
                    )
                except OSError:
                    return _report(
                        {"staging_не_опубликован"},
                        orders=actual_orders, units=actual_units,
                        reserved=sum(1 for row in normalized_assets.values() if row[2] == "reserved"),
                        consumed=sum(1 for row in normalized_assets.values() if row[2] == "consumed"),
                        integrity=True, restore_verified=True,
                    )
            return _report(
                (), orders=actual_orders, units=actual_units,
                reserved=sum(1 for row in normalized_assets.values() if row[2] == "reserved"),
                consumed=sum(1 for row in normalized_assets.values() if row[2] == "consumed"),
                integrity=True, restore_verified=True, digest=digest,
            )
    except (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError, KeyError):
        return _report({"репетиция_не_выполнена"})
