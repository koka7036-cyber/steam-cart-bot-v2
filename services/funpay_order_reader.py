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


def проверить_ответ_заказа_funpay(payload, order_id, seller_id):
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
    if row.get("status") != "paid":
        return {"оплата": False, "продаж": None, "статус": "Оплата заказа не подтверждена FunPay."}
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
    return {"оплата": True, "продаж": int(number),
            "статус": "Оплата и число продаж подтверждены FunPay. Связь с лотом требует отдельного подтверждения."}


def прочитать_заказ_funpay(order_id, data_root, *, session_factory=requests.Session):
    """Выполнить ограниченный запрос чтения /api/orders/get после проверки локальной записи."""
    if not допустимый_номер_funpay(order_id):
        raise ValueError("Некорректный номер заказа")
    root = Path(data_root)
    record = _read_record(root, "FunPay", order_id)
    if record is None:
        return {"оплата": False, "продаж": None, "статус": "Заказ не найден в локальном журнале."}
    key = _read_key(root / "funpay_config.json")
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
    return проверить_ответ_заказа_funpay(payload, order_id, seller_id)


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
