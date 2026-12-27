"""Просмотр цифрового заказа по проверенным источникам без изменения магазина."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

from services.digital_marketplace_binding import ПодтверждённаяПокупка, проецировать_цифровую_покупку
from services.digital_order_event_reader import прочитать_событие_оплаты_playerok
from services.playerok_verified_digital import проверить_цифровой_заказ_playerok

_IDS = {"FunPay": re.compile(r"[A-Z0-9]{4,24}\Z", re.ASCII),
        "Playerok": re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)}
_REASONS = {
    "record_invalid": "Запись заказа не подтверждена.",
    "paid_event_missing": "В локальной очереди нет однозначного события оплаты.",
    "deal_identity_missing": "ID сделки не подтверждён.",
    "listing_identity_missing": "ID объявления не подтверждён.",
    "mapping_conflict": "В журнале есть конфликт привязки объявления.",
    "payment_unconfirmed": "Оплата заказа не подтверждена.",
    "legacy_sets_invalid": "Старый размер набора некорректен.",
    "fulfillment_requires_review": "Состояние заказа требует ручной проверки.",
    "paid_event_mismatch": "Событие оплаты не совпадает с текущей записью заказа.",
    "sales_quantity_unconfirmed": "Число продаж не подтверждено. Размер набора Steam не заменяет число продаж.",
    "sales_identity_mismatch": "Подтверждение количества относится к другой сделке или объявлению.",
    "sales_quantity_invalid": "Подтверждённое количество продаж некорректно.",
}

def _failure(reason):
    return {"готово": False, "причина": reason}

def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторный ключ журнала")
        result[key] = value
    return result

def _read_record(root, platform, order_id):
    path = root / ("funpay_orders.json" if platform == "FunPay" else "playerok_orders.json")
    for part in reversed((path, *path.parents)):
        try:
            info = part.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Ссылка в пути журнала")
        if part != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError("Некорректный каталог журнала")
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Некорректный файл журнала")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened):
            raise ValueError("Журнал изменился")
        raw = stream.read(8 * 1024 * 1024 + 1)
        after = os.fstat(stream.fileno())
    if (len(raw) > 8 * 1024 * 1024 or not os.path.samestat(after, path.lstat())
            or (opened.st_size, opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
        raise ValueError("Журнал изменился или превышает лимит")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    orders = data.get("orders") if isinstance(data, dict) else None
    if not isinstance(orders, dict) or len(orders) > 100_000:
        raise ValueError("Некорректный журнал")
    key = "fp-order-" + order_id if platform == "FunPay" else order_id
    row = orders.get(key)
    field = "funpay_order_number" if platform == "FunPay" else "deal_id"
    if not isinstance(row, dict) or row.get(field) != order_id:
        return None
    if platform == "FunPay" and row.get("key", key) != key:
        return None
    return row

class DigitalOrderReview:
    """Источники подтверждений подключает доверенная сборка приложения.

    Без источника связи FunPay или количества Playerok локальные записи
    не превращаются в подтверждённую покупку.
    """
    def __init__(self, read_record, read_event, read_catalog, *, read_funpay=None, read_quantity=None, read_stock=None,
                 funpay_candidate_only=False):
        self.read_record = read_record
        self.read_event = read_event
        self.read_catalog = read_catalog
        self.read_funpay = read_funpay
        self.read_quantity = read_quantity
        self.read_stock = read_stock
        self.funpay_candidate_only = funpay_candidate_only

    def preview(self, platform, order_id):
        if not isinstance(platform, str) or platform not in _IDS or not isinstance(order_id, str) or not _IDS[platform].fullmatch(order_id):
            raise ValueError("Некорректная площадка или номер заказа")
        try:
            record = self.read_record(platform, order_id)
            if record is None:
                return _failure("Заказ не найден в локальном журнале.")
            if platform == "FunPay":
                if record.get("status") != "awaiting_input" or record.get("steam_trade_offer_id") or record.get("reservation"):
                    return _failure("Состояние заказа FunPay требует ручной сверки.")
                if self.read_funpay is None:
                    return _failure("Полный заказ FunPay и независимый источник связи с лотом не подключены.")
                result = self.read_funpay(order_id)
                if result.причина:
                    return _failure(result.описание)
            else:
                event = self.read_event(order_id)
                quantity = self.read_quantity(order_id) if self.read_quantity else None
                result = проверить_цифровой_заказ_playerok(record, event, количество=quantity)
                if result.причина:
                    return _failure(_REASONS.get(result.причина, "Нужна ручная проверка заказа."))
            purchase = result.покупка
            if (type(purchase) is not ПодтверждённаяПокупка or purchase.площадка != platform
                    or purchase.заказ_id != order_id):
                return _failure("Подтверждение относится к другому заказу.")
            try:
                order = проецировать_цифровую_покупку(purchase, self.read_catalog())
            except ValueError:
                return _failure("Количественная привязка товара отсутствует или не подтверждена.")
            if platform == "FunPay" and self.funpay_candidate_only:
                # Поле ответа пока не имеет подтверждённого контракта связи с лотом.
                return {"готово": False, "причина": "Связь с лотом не подтверждена. Показан только кандидат по полю ответа FunPay.",
                        "кандидат": {"товар_id": order.товар_id, "количество": order.количество}}
            result = {"готово": True, "товар_id": order.товар_id, "количество": order.количество}
            if self.read_stock is not None:
                result["склад"] = self._stock_preview(order.товар_id, order.количество)
            return result
        except (OSError, ValueError, RuntimeError, TypeError, AttributeError):
            return _failure("Локальные источники недоступны или не прошли проверку.")

    def _stock_preview(self, product_id, quantity):
        from services.sqlite_trading_read_model import ОстаткиТовараЯдра

        try:
            stock = self.read_stock(product_id)
            if type(stock) is not ОстаткиТовараЯдра or stock.товар_id != product_id:
                return None
            return {"доступно": stock.доступно, "зарезервировано": stock.зарезервировано,
                    "ручная_проверка": stock.ручная_проверка, "достаточно": stock.доступно >= quantity}
        except (OSError, ValueError, RuntimeError, TypeError):
            return None

def локальная_проверка_цифровых_заказов(root, read_catalog):
    path = Path(os.path.abspath(os.fspath(root)))
    return DigitalOrderReview(
        lambda platform, order_id: _read_record(path, platform, order_id),
        lambda order_id: прочитать_событие_оплаты_playerok(path / "trading_core.sqlite3", order_id),
        read_catalog,
    )
