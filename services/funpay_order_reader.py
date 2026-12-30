"""Явная сверка полного заказа FunPay. Только чтение, без сохранения ответа."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import html
import json
from pathlib import Path
import re
from threading import Lock
import time

import requests

from services.digital_order_review import _read_record, _unique
from services.funpay_candidate_preview import допустимый_номер_funpay
from services.funpay_listing_reader import _read_key

_LIMIT = 1024 * 1024


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def _body(response, deadline):
    if response.status_code != 200:
        raise ValueError("FunPay не подтвердил чтение")
    result = bytearray()
    for chunk in response.iter_content(16384):
        result.extend(chunk)
        if len(result) > _LIMIT or time.monotonic() > deadline:
            raise ValueError("Ответ FunPay превышает ограничения")
    return bytes(result).decode("utf-8")


def _поля_заказа_funpay(payload, order_id, seller_id):
    """Проверить поля ответа чтения, не сохраняя секреты и описание заказа."""
    if not допустимый_номер_funpay(order_id) or type(seller_id) is not int or seller_id <= 0:
        raise ValueError("Некорректная идентичность заказа")
    if not isinstance(payload, dict) or payload.get("status") != "SUCCESS":
        raise ValueError("Ответ FunPay не подтверждён")
    data = payload.get("data")
    row = data.get(order_id) if isinstance(data, dict) else None
    if not isinstance(row, dict) or row.get("order_uid") != order_id:
        raise ValueError("Заказ FunPay не подтверждён")
    seller = row.get("seller")
    if not isinstance(seller, dict) or type(seller.get("user_id")) is not int or seller["user_id"] != seller_id:
        raise ValueError("Продавец заказа не подтверждён")
    return row


def _количество_продаж_funpay(row):
    details = row.get("type_data")
    amount = details.get("amount") if isinstance(details, dict) else None
    if (type(amount) not in (str, int, float) or len(str(amount)) > 32
            or not re.fullmatch(r"[0-9]{1,5}(?:\.0{1,8})?", str(amount), re.ASCII)):
        raise ValueError("Количество продаж не подтверждено")
    try:
        number = Decimal(str(amount))
        if not number.is_finite() or number != number.to_integral_value() or not 1 <= number <= 10_000:
            raise ValueError("Количество продаж не подтверждено")
    except InvalidOperation:
        raise ValueError("Количество продаж не подтверждено") from None
    return int(number)


def проверить_ответ_заказа_funpay(payload, order_id, seller_id):
    """Проверить поля ответа чтения, не сохраняя секреты и описание заказа."""
    row = _поля_заказа_funpay(payload, order_id, seller_id)
    if row.get("status") != "paid":
        return {"оплата": False, "продаж": None, "статус": "Оплата заказа не подтверждена FunPay."}
    return {"оплата": True, "продаж": _количество_продаж_funpay(row),
            "статус": "Оплата и число продаж подтверждены FunPay. Связь с лотом требует отдельного подтверждения."}


def _прочитать_ответ_заказа_funpay(order_id, data_root, *, session_factory, workspace_key=None):
    """Прочитать ответ авторизованного аккаунта после проверки локальной записи."""
    if not допустимый_номер_funpay(order_id):
        raise ValueError("Некорректный номер заказа")
    root = Path(data_root)
    if workspace_key is None:
        record = _read_record(root, "FunPay", order_id)
        if record is None:
            return None
        key = _read_key(root / "funpay_config.json")
    else:
        if not isinstance(workspace_key, str) or not workspace_key or any(c in workspace_key for c in "\r\n;"):
            raise ValueError("Golden Key FunPay не настроен")
        key = workspace_key
    deadline = time.monotonic() + 25
    with session_factory() as session:
        session.cookies.set("golden_key", key, domain="funpay.com", path="/", secure=True)
        with session.get("https://funpay.com/", timeout=8, allow_redirects=False, stream=True) as response:
            home = _body(response, deadline)
        match = re.search(r'data-app-data="([^"]+)"', home)
        if not match:
            raise ValueError("Авторизация FunPay не подтверждена")
        profile = _json(html.unescape(match.group(1)))
        seller_id = profile.get("userId") if isinstance(profile, dict) else None
        if type(seller_id) is not int or seller_id <= 0:
            raise ValueError("Авторизация FunPay не подтверждена")
        # Этот POST читает заказы. Запрос не содержит команд изменения.
        with session.post("https://funpay.com/api/orders/get",
                          json={"order_uids": [order_id], "include": ["details", "users"]},
                          headers={"Accept-Language": "ru"}, timeout=8,
                          allow_redirects=False, stream=True) as response:
            payload = _json(_body(response, deadline))
    return payload, seller_id


def прочитать_заказ_funpay(order_id, data_root, *, session_factory=requests.Session):
    """Прочитать подтверждённые оплату и количество без сохранения ответа."""
    result = _прочитать_ответ_заказа_funpay(order_id, data_root, session_factory=session_factory)
    if result is None:
        return {"оплата": False, "продаж": None, "статус": "Заказ не найден в локальном журнале."}
    payload, seller_id = result
    return проверить_ответ_заказа_funpay(payload, order_id, seller_id)


class _НекорректныйЛотFunPay(ValueError):
    """Поле лота присутствует, но не соответствует допустимому формату."""


def _источник_лота_из_ответа_funpay(row, order_id, seller_id):
    """Связь только из поля offer_id проверенного ответа полного заказа.

    Поле необязательно. Описание, кандидаты и локальные отметки не используются.
    Вызывающий код уже проверил номер, продавца и статус ответа.
    """
    from services.funpay_verified_digital import СвязьЗаказаСЛотомFunPay

    details = row.get("type_data")
    offer_id = details.get("offer_id") if isinstance(details, dict) else None
    if offer_id is None:
        return lambda *_: None
    if type(offer_id) is int and 1 <= offer_id < 10**32:
        offer_id = str(offer_id)
    if type(offer_id) is not str or not re.fullmatch(r"[1-9][0-9]{0,31}", offer_id, re.ASCII):
        raise _НекорректныйЛотFunPay("Поле лота FunPay имеет некорректный формат")
    amount = _количество_продаж_funpay(row)
    link = СвязьЗаказаСЛотомFunPay(order_id, seller_id, offer_id, amount)

    def source(requested_order, requested_seller):
        return link if (requested_order == order_id and requested_seller == seller_id) else None

    return source


def _проверить_выбор_источника_funpay(источник_связи, использовать_поле_лота):
    if type(использовать_поле_лота) is not bool:
        raise TypeError("Выбор поля лота должен быть логическим")
    if использовать_поле_лота and источник_связи is not None:
        raise ValueError("Нельзя одновременно выбирать два источника связи")


def проверить_цифровой_ответ_funpay(payload, order_id, seller_id, *, источник_связи=None, использовать_поле_лота=False):
    """Проверить полный ответ без сетевого доступа и изменения склада."""
    from services.funpay_verified_digital import РезультатПроверкиFunPay, _проверить_связь_funpay

    _проверить_выбор_источника_funpay(источник_связи, использовать_поле_лота)
    payment = проверить_ответ_заказа_funpay(payload, order_id, seller_id)
    if payment["оплата"] is not True:
        return РезультатПроверкиFunPay(None, "payment_unconfirmed")
    source = источник_связи
    if использовать_поле_лота:
        row = _поля_заказа_funpay(payload, order_id, seller_id)
        try:
            source = _источник_лота_из_ответа_funpay(row, order_id, seller_id)
        except _НекорректныйЛотFunPay:
            return РезультатПроверкиFunPay(None, "link_invalid")
    return _проверить_связь_funpay(order_id, seller_id, payment["продаж"], source)


def проверить_ответ_возврата_funpay(payload, order_id, seller_id, *, источник_связи=None, использовать_поле_лота=False):
    """Проверить полный возврат по ответу без сетевого доступа."""
    from services.funpay_verified_refund import (
        РезультатПроверкиВозвратаFunPay, _подтвердить_возврат_funpay,
    )

    _проверить_выбор_источника_funpay(источник_связи, использовать_поле_лота)
    row = _поля_заказа_funpay(payload, order_id, seller_id)
    if row.get("status") != "refunded":
        return РезультатПроверкиВозвратаFunPay(None, "refund_unconfirmed")
    source = источник_связи
    if использовать_поле_лота:
        try:
            source = _источник_лота_из_ответа_funpay(row, order_id, seller_id)
        except _НекорректныйЛотFunPay:
            return РезультатПроверкиВозвратаFunPay(None, "link_invalid")
    return _подтвердить_возврат_funpay(order_id, seller_id, _количество_продаж_funpay(row), source)


def поставщик_цифровой_проверки_funpay(data_root, *, источник_связи=None, использовать_поле_лота=False, session_factory=requests.Session):
    """Создать явный read-only проверяющий для FunPayInboxConsumer.

    Источник связи передаётся доверенной сборкой приложения либо явно выбирается
    поле offer_id полного ответа. Без выбора источника запросы не выполняются.
    """
    from services.funpay_verified_digital import РезультатПроверкиFunPay

    _проверить_выбор_источника_funpay(источник_связи, использовать_поле_лота)
    lock = Lock()

    def проверить(order_id):
        if not допустимый_номер_funpay(order_id):
            return РезультатПроверкиFunPay(None, "order_id_invalid")
        if источник_связи is None and not использовать_поле_лота:
            return РезультатПроверкиFunPay(None, "link_source_missing")
        if источник_связи is not None and not callable(источник_связи):
            return РезультатПроверкиFunPay(None, "link_invalid")
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка цифрового заказа FunPay уже выполняется")
        try:
            result = _прочитать_ответ_заказа_funpay(order_id, data_root, session_factory=session_factory)
            if result is None:
                return РезультатПроверкиFunPay(None, "order_invalid")
            payload, seller_id = result
            return проверить_цифровой_ответ_funpay(
                payload, order_id, seller_id, источник_связи=источник_связи,
                использовать_поле_лота=использовать_поле_лота,
            )
        finally:
            lock.release()

    return проверить


def поставщик_сверки_заказа_funpay(data_root):
    lock = Lock()
    def review(order_id):
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка FunPay уже выполняется")
        try:
            return прочитать_заказ_funpay(order_id, data_root)
        finally:
            lock.release()
    return review


def поставщик_проверки_возврата_funpay(data_root, *, источник_связи=None, использовать_поле_лота=False, session_factory=requests.Session):
    """Создать явную проверку полного возврата без изменения данных FunPay."""
    from services.funpay_verified_refund import (
        РезультатПроверкиВозвратаFunPay,
    )

    _проверить_выбор_источника_funpay(источник_связи, использовать_поле_лота)
    lock = Lock()

    def проверить(order_id):
        if not допустимый_номер_funpay(order_id):
            return РезультатПроверкиВозвратаFunPay(None, "order_id_invalid")
        if источник_связи is None and not использовать_поле_лота:
            return РезультатПроверкиВозвратаFunPay(None, "link_source_missing")
        if источник_связи is not None and not callable(источник_связи):
            return РезультатПроверкиВозвратаFunPay(None, "link_invalid")
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка возврата FunPay уже выполняется")
        try:
            result = _прочитать_ответ_заказа_funpay(order_id, data_root, session_factory=session_factory)
            if result is None:
                return РезультатПроверкиВозвратаFunPay(None, "order_invalid")
            payload, seller_id = result
            return проверить_ответ_возврата_funpay(
                payload, order_id, seller_id, источник_связи=источник_связи,
                использовать_поле_лота=использовать_поле_лота,
            )
        finally:
            lock.release()

    return проверить
