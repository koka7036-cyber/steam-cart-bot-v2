"""Предпросмотр локального Steam-резерва Playerok без изменения склада."""
from __future__ import annotations

from pathlib import Path
import re

from services.digital_order_event_reader import _plain_database, прочитать_событие_оплаты_playerok
from services.digital_order_review import _read_record
from services.playerok_steam_runtime import создать_планировщик_steam_playerok
from services.playerok_verified_digital import проверить_цифровой_заказ_playerok
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def предпросмотреть_резерв_steam_playerok(root, project, number, read_catalog, read_quantity):
    """Проверить оплату, количество и карты. Вернуть только сводку без активов."""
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
        result = {"заказ": number, "товар": plan.заказ.товар_id, "наборов": plan.заказ.количество,
                  "карт": len(plan.единицы), "есть_резерв": existing is not None, "резерв_создан": False}
    import os
    if (not os.path.samestat(before, _plain_database(database))
            or record != _read_record(root, "Playerok", number)
            or event != прочитать_событие_оплаты_playerok(database, number)
            or catalog != read_catalog()):
        raise ValueError("Данные изменились во время проверки")
    return result
