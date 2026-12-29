"""Ручная связь существующего резерва FunPay с ядром без выдачи."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import tempfile
import time

from product_model import Product
from services.funpay_candidate_preview import допустимый_номер_funpay
from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.funpay_core_reservation_bridge import связать_запись_funpay_с_ядром
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_account_inventory import сформировать_кэш_инвентаря
from services.steam_account_inventory_projection import проектировать_остаток_аккаунта
from services.steam_set_product_rules import SteamSetProductRules, проверить_состав_набора_steam
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеРезерва


class FunPaySteamLinkConflict(ValueError):
    """План связи изменился или склад не подтверждает резерв."""


class FunPaySteamLinkBusy(RuntimeError):
    """Магазин занят работающим процессом."""


def прочитать_журнал_связи_funpay(path):
    """Прочитать обычный файл журнала с проверкой его неизменности."""
    from services.digital_order_review import _unique
    from services.steam_move_preview import source_signature
    path = Path(path)
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Ссылки на журнал не поддерживаются.")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Журнал должен быть обычным файлом.")
    before = source_signature(path)
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise FunPaySteamLinkConflict("Журнал изменился.")
        raw = stream.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024 or source_signature(path) != before:
        raise FunPaySteamLinkConflict("Журнал изменился или превышает лимит.")
    ledger = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(ledger, dict) or not isinstance(ledger.get("orders"), dict):
        raise ValueError("Некорректный журнал FunPay.")
    from funpay_orders import reservation_assets_are_unique
    if not reservation_assets_are_unique(ledger):
        raise ValueError("Конфликт резервов FunPay.")
    return ledger, before


def сохранить_связь_funpay(path, ledger, expected_signature):
    """Атомарная замена под блокировкой данных после проверки версии файла."""
    from services.steam_move_preview import source_signature
    from funpay_orders import reservation_assets_are_unique
    path = Path(path)
    if not reservation_assets_are_unique(ledger):
        raise ValueError("Конфликт резервов FunPay.")
    fd, temporary = tempfile.mkstemp(prefix=".steam-cart-link-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(ledger, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        if source_signature(path) != expected_signature:
            raise FunPaySteamLinkConflict("Журнал изменился перед записью.")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def подготовить_связь_funpay_steam(*, number, proof, ledger, catalog, rules, snapshots, store, legacy):
    """Проверить оплату, привязку лота, точный состав и доступность без записи."""
    if (not допустимый_номер_funpay(number) or type(proof) is not РезультатПроверкиFunPay or type(proof.покупка) is not ПодтверждённаяПокупка
            or proof.покупка.площадка != "FunPay" or proof.покупка.заказ_id != number
            or proof.покупка.оплата_подтверждена is not True):
        raise ValueError("Оплата и независимая связь заказа с лотом не подтверждены.")
    purchase = proof.покупка
    if not isinstance(rules, SteamSetProductRules) or not isinstance(store, SQLiteТорговоеХранилище):
        raise ValueError("Правила и склад Steam не подтверждены.")
    if not isinstance(catalog, (tuple, list)) or any(not isinstance(p, Product) for p in catalog):
        raise ValueError("Каталог не подтверждён.")
    matches = [p for p in catalog if p.funpay_lot_id == purchase.лот_id]
    if (len(matches) != 1 or matches[0].catalog_active is not True
            or matches[0].delivery_method != "steam_trade"
            or sum(p.product_id == matches[0].product_id for p in catalog) != 1):
        raise ValueError("Лот не связан с единственным активным Steam-товаром.")
    product = matches[0]
    if (type(purchase.продаж) is not int or not 1 <= purchase.продаж <= 10_000
            or type(product.funpay_sets_per_item) is not int or product.funpay_sets_per_item not in (1, 5)):
        raise ValueError("Количество наборов не подтверждено.")
    if not isinstance(ledger, dict) or not isinstance(ledger.get("orders"), dict):
        raise ValueError("Журнал FunPay не подтверждён.")
    key = f"fp-order-{number}"
    row = ledger["orders"].get(key)
    if (not isinstance(row, dict) or row.get("key") != key or row.get("funpay_order_number") != number
            or row.get("status") != "reserved" or type(row.get("quantity")) is not int
            or row["quantity"] != purchase.продаж or type(row.get("sets_total")) is not int
            or row["sets_total"] != purchase.продаж * product.funpay_sets_per_item
            or type(row.get("sets_per_item")) is not int or row["sets_per_item"] != product.funpay_sets_per_item):
        raise ValueError("Сохранённый резерв не совпадает с подтверждённым заказом.")
    order = Заказ("FunPay", number, product.product_id, row["sets_total"], СостояниеЗаказа.ОПЛАЧЕН, f"FunPay:{number}")
    reservation = row.get("reservation")
    if not isinstance(reservation, dict) or not isinstance(reservation.get("asset_ids"), list):
        raise ValueError("Состав резерва FunPay отсутствует.")
    owner, assets = reservation.get("steamid64"), reservation["asset_ids"]
    if any(type(asset) not in (str, int) for asset in assets):
        raise ValueError("Некорректные активы резерва.")
    assets = tuple(map(str, assets))
    размер = проверить_состав_набора_steam(snapshots, rules, product.product_id, owner, assets, order.количество)
    units = tuple(сформировать_идентификатор_единицы(owner, asset) for asset in assets)
    snapshot = next(s for s in snapshots.снимки if s.steamid64 == owner)
    cards = {card.asset_id: card for card in snapshot.cards}
    if any(cards[asset].tradable is not True for asset in assets):
        raise ValueError("Возможность передачи части карт не подтверждена.")
    vouchers, consumed, consumed_by_owner = legacy
    other_orders = {k: v for k, v in ledger["orders"].items() if k != key}
    available = проектировать_остаток_аккаунта(
        сформировать_кэш_инвентаря(snapshot, time.time()), owner,
        other_orders, vouchers, consumed, consumed_by_owner, strict=True,
    )
    free = {str(asset) for game in available["games"].values()
            for group in game.values() for asset in group}
    if not set(assets).issubset(free):
        raise FunPaySteamLinkConflict("Карты заняты другим резервом или списаны.")
    report, new = store.предпросмотреть_сверку_единиц(dict.fromkeys(units, product.product_id))
    existing = store.получить_резерв_заказа("FunPay", number)
    linked = row.get("core_reservation_id")
    if linked is not None and (not isinstance(linked, str) or existing is None or existing.идентификатор != linked):
        raise FunPaySteamLinkConflict("Ссылка на резерв ядра не подтверждена.")
    if existing is None:
        if new or report.заблокированных or report.свободных != len(units):
            raise FunPaySteamLinkConflict("Точные карты не доступны в общем складе.")
    else:
        saved = store.получить_заказ("FunPay", number)
        if (existing.состояние is not СостояниеРезерва.СОЗДАН or existing.единицы != units
                or saved is None or saved.товар_id != order.товар_id or saved.количество != order.количество
                or saved.ключ_идемпотентности != order.ключ_идемпотентности
                or saved.состояние is not СостояниеЗаказа.РЕЗЕРВ_СОЗДАН):
            raise FunPaySteamLinkConflict("Резерв ядра не совпадает с резервом FunPay.")
    payload = [number, purchase.лот_id, purchase.продаж, product.product_id, order.количество,
               units, existing.идентификатор if existing else None, linked, размер]
    digest = sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return {"заказ": number, "товар": product.product_id, "наборов": order.количество,
            "карт": len(units), "связано": linked is not None, "отпечаток": digest}, order


def применить_связь_funpay_steam(*, ожидаемый_отпечаток, load_ledger, save_ledger, ledger_lock, **inputs):
    """Вызывать при удержании межпроцессной блокировки данных магазина."""
    with ledger_lock:
        ledger = load_ledger()
        plan, order = подготовить_связь_funpay_steam(ledger=ledger, **inputs)
        if plan["отпечаток"] != ожидаемый_отпечаток:
            raise FunPaySteamLinkConflict("План изменился. Повторите проверку.")
        связать_запись_funpay_с_ядром(
            order=order, store=inputs["store"], правила=inputs["rules"], снимки=inputs["snapshots"],
            ledger_lock=ledger_lock, load_ledger=load_ledger, save_ledger=save_ledger,
        )
        return {**plan, "связано": True}
