"""Предпросмотр локального Steam-резерва Playerok без изменения склада."""
from __future__ import annotations

from pathlib import Path
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re

from runtime.process_guards import acquire_store_data_lock, acquire_store_snapshot_guard
from services.digital_order_event_reader import _plain_database, прочитать_событие_оплаты_playerok
from services.digital_order_review import _read_record
from services.playerok_steam_runtime import создать_планировщик_steam_playerok
from services.playerok_verified_digital import проверить_цифровой_заказ_playerok
from services.sqlite_trading_store import SQLiteТорговоеХранилище


class PlayerokSteamPreviewBusy(RuntimeError):
    """Магазин занят ботом или изменением локальных данных."""


class PlayerokSteamPreviewConflict(ValueError):
    """План изменился после предпросмотра."""


def отпечаток_плана_playerok(plan, event, quantity, existing, snapshot):
    """Связать подтверждение с точными картами и версией заказа."""
    payload = [plan.заказ.идентификатор, event.идентификатор, quantity.лот_id, quantity.продаж,
               plan.заказ.товар_id, plan.заказ.количество, plan.единицы,
               existing.идентификатор if existing else None, snapshot.ревизия if snapshot else None]
    return sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def предпросмотреть_резерв_steam_playerok(root, project, number, read_catalog, read_quantity):
    """Проверить оплату, количество и карты. Вернуть только сводку без активов."""
    return _проверить_план(root, project, number, read_catalog, read_quantity)


def подтвердить_резерв_steam_playerok(root, project, number, read_catalog, read_quantity, fingerprint):
    """Повторить проверку под блокировками и записать только локальный резерв."""
    if type(fingerprint) is not str or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("Некорректный отпечаток плана")
    data_lock = acquire_store_data_lock(root)
    if data_lock is None:
        raise PlayerokSteamPreviewBusy("Остановите бот перед резервированием")
    with data_lock:
        snapshot_lock = acquire_store_snapshot_guard(root)
        if snapshot_lock is None:
            raise PlayerokSteamPreviewBusy("Данные магазина изменяются")
        with snapshot_lock:
            return _проверить_план(root, project, number, read_catalog, read_quantity, fingerprint)


def _проверить_план(root, project, number, read_catalog, read_quantity, fingerprint=None):
    if type(number) is not str or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", number, re.ASCII):
        raise ValueError("Некорректный ID сделки Playerok")
    root = Path(root)
    database = root / "trading_core.sqlite3"
    before = _plain_database(database)
    record = _read_record(root, "Playerok", number)
    event = прочитать_событие_оплаты_playerok(database, number)
    if record is None or event is None:
        raise ValueError("Запись сделки или событие оплаты не подтверждены")
    quantity = read_quantity(number)
    if проверить_цифровой_заказ_playerok(record, event, количество=quantity).покупка is None:
        raise ValueError("Оплата и число продаж не подтверждены")
    catalog = read_catalog()
    with SQLiteТорговоеХранилище(database, только_чтение=True, без_миграций=True) as store:
        plan = создать_планировщик_steam_playerok(root, project, store)(record, event, quantity, catalog)
        if plan is None:
            raise ValueError("Steam-товар не подтверждён")
        existing = store.получить_резерв_заказа("Playerok", number)
        snapshot = store.получить_снимок_заказа("Playerok", number)
        digest = отпечаток_плана_playerok(plan, event, quantity, existing, snapshot)
        result = {"заказ": number, "товар": plan.заказ.товар_id, "наборов": plan.заказ.количество,
                  "карт": len(plan.единицы), "есть_резерв": existing is not None,
                  "резерв_создан": False, "отпечаток": digest}
    if (not os.path.samestat(before, _plain_database(database))
            or record != _read_record(root, "Playerok", number)
            or event != прочитать_событие_оплаты_playerok(database, number)
            or catalog != read_catalog()):
        raise PlayerokSteamPreviewConflict("Данные изменились во время проверки")
    if fingerprint is not None:
        if not compare_digest(fingerprint, digest):
            raise PlayerokSteamPreviewConflict("План изменился. Повторите проверку.")
        from services.playerok_inbox_consumer import PlayerokInboxConsumer

        with SQLiteТорговоеХранилище(database, без_миграций=True) as store:
            if not os.path.samestat(before, _plain_database(database)):
                raise PlayerokSteamPreviewConflict("База склада изменилась")
            store.подтвердить_локальный_steam_резерв_playerok(
                plan.заказ, event, plan.единицы, PlayerokInboxConsumer._paid_reservation_id(plan.заказ),
                ожидаемая_ревизия=snapshot.ревизия if snapshot else None,
            )
        result.update(есть_резерв=True, резерв_создан=existing is None)
    return result
