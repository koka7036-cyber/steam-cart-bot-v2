"""Постраничное чтение собственных продаж FunPay без данных покупателей."""
from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import re
from threading import Lock
import time
import unicodedata

import requests

from services.funpay_listing_reader import _read_key
from services.funpay_order_reader import _body

_ID = re.compile(r"[A-Z0-9]{4,24}\Z", re.ASCII)
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_CURRENCIES = {"₽": "RUB", "RUB": "RUB", "$": "USD", "USD": "USD",
               "€": "EUR", "EUR": "EUR", "₴": "UAH", "UAH": "UAH", "грн": "UAH", "грн.": "UAH"}
_LABELS = {"paid": "Оплачен", "closed": "Закрыт", "refunded": "Возврат"}
_PRICE = re.compile(r"(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]{1,12})(?:[.,][0-9]{1,2})?\Z", re.ASCII)


class FunPaySalesAccessError(ValueError):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _check_access(response):
    if response.status_code == 429:
        from services.http_retry import retry_after_seconds
        delay = retry_after_seconds(getattr(response, "headers", {}).get("Retry-After"))
        raise FunPaySalesAccessError("Достигнут лимит запросов FunPay", delay)
    if response.status_code in (401, 403, 302):
        raise FunPaySalesAccessError("FunPay отклонил доступ. Проверьте ключ и права.")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторное поле ответа FunPay")
        result[key] = value
    return result


class _Element:
    def __init__(self, tag="", attrs=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []

    def has(self, name):
        return name in self.attrs.get("class", "").split()

    def descendants(self):
        for child in self.children:
            if isinstance(child, _Element):
                yield child
                yield from child.descendants()

    def text(self):
        def parts(node):
            for child in node.children:
                if isinstance(child, _Element):
                    if child.tag not in ("script", "style"):
                        yield from parts(child)
                else:
                    yield child
        return " ".join(" ".join(parts(self)).split())


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Element()
        self.stack = [self.root]
        self.count = 0

    def handle_starttag(self, tag, attrs):
        self.count += 1
        if self.count > 40000 or len(self.stack) > 100:
            raise ValueError("Страница FunPay слишком сложна")
        fields = {}
        for key, value in attrs:
            if key in fields and key in ("class", "name", "value", "type", "data-app-data"):
                raise ValueError("Неоднозначные поля страницы FunPay")
            fields[key] = value or ""
        if tag == "a" and any(n.tag == "a" and n.has("tc-item") for n in self.stack):
            raise ValueError("Вложенная карточка продажи FunPay")
        node = _Element(tag, fields)
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                if any(n.tag == "a" and n.has("tc-item") for n in self.stack[index + 1:]):
                    raise ValueError("Незавершённая карточка продажи FunPay")
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _single(nodes, message):
    values = list(nodes)
    if len(values) != 1:
        raise ValueError(message)
    return values[0]


def _price(text):
    number, separator, unit = text.rpartition(" ")
    if not separator or unit not in _CURRENCIES or not _PRICE.fullmatch(number):
        raise ValueError("Цена продажи FunPay не подтверждена")
    number = number.replace(" ", "").replace(",", ".")
    whole, _, fraction = number.partition(".")
    if len(whole) > 12:
        raise ValueError("Цена продажи FunPay превышает предел")
    return f"{whole}.{fraction.ljust(2, '0')}", _CURRENCIES[unit]


def _разобрать_продажи_funpay(html, *, требуется_вход=True, продавец_id=None):
    """Проверить структуру страницы и вернуть только разрешённые поля."""
    if not isinstance(html, str) or len(html) > 1024 * 1024:
        raise ValueError("Страница FunPay превышает предел")
    parser = _Page()
    parser.feed(html)
    parser.close()
    if any(n.tag == "a" and n.has("tc-item") for n in parser.stack):
        raise ValueError("Незавершённая карточка продажи FunPay")
    nodes = list(parser.root.descendants())
    bodies = [n for n in nodes if n.tag == "body" and "data-app-data" in n.attrs]
    owner = None
    if bodies:
        if len(bodies) != 1:
            raise ValueError("Неоднозначный профиль FunPay")
        data = json.loads(bodies[0].attrs["data-app-data"], object_pairs_hook=_unique)
        owner = data.get("userId") if isinstance(data, dict) else None
        if type(owner) is not int or owner <= 0 or (продавец_id is not None and owner != продавец_id):
            raise ValueError("Профиль FunPay не подтверждён")
    elif требуется_вход:
        raise ValueError("Профиль FunPay не подтверждён")
    headers = [n for n in nodes if n.tag == "h1" and n.has("page-header") and n.has("page-header-no-hr")]
    sales_header = len(headers) == 1 and headers[0].text().casefold() in (
        "мои продажи", "my sales", "мої продажі",
    )
    if требуется_вход and (not sales_header or not any(n.has("user-link-name") for n in nodes)):
        raise ValueError("Страница собственных продаж FunPay не подтверждена")
    cards = [n for n in nodes if n.tag == "a" and n.has("tc-item")]
    if len(cards) > 100 or (not cards and not sales_header):
        raise ValueError("Список продаж FunPay не подтверждён")
    rows, seen = [], set()
    for card in cards:
        classes = set(card.attrs.get("class", "").split())
        if "warning" in classes and "info" in classes:
            raise ValueError("Статус продажи FunPay неоднозначен")
        if "warning" in classes:
            status = "refunded"
        elif "info" in classes:
            status = "paid"
        elif classes <= {"tc-item", "success"}:
            status = "closed"
        else:
            raise ValueError("Неизвестный статус продажи FunPay")
        children = list(card.descendants())
        order = _single((n for n in children if n.has("tc-order")), "Нет номера продажи FunPay").text()
        match = re.fullmatch(r"#\s*([A-Z0-9]{4,24})", order, re.ASCII)
        if not match or match[1] in seen:
            raise ValueError("Некорректный или повторный номер продажи FunPay")
        identity = match[1]
        seen.add(identity)
        amount, currency = _price(_single(
            (n for n in children if n.has("tc-price")), "Нет цены продажи FunPay",
        ).text())
        date = _single((n for n in children if n.has("tc-date-time")), "Нет даты продажи FunPay").text()
        if not 1 <= len(date) <= 64 or any(unicodedata.category(c).startswith("C") for c in date):
            raise ValueError("Некорректная дата продажи FunPay")
        rows.append({"заказ_id": identity, "статус": status, "название_статуса": _LABELS[status],
                     "дата": date, "сумма": amount, "валюта": currency})
    cursors = [n for n in nodes if n.tag == "input" and n.attrs.get("name") == "continue"
               and n.attrs.get("type") == "hidden"]
    if len(cursors) > 1:
        raise ValueError("Неоднозначная страница продаж FunPay")
    cursor = cursors[0].attrs.get("value") if cursors else None
    if cursor is not None and (not _ID.fullmatch(cursor) or not rows):
        raise ValueError("Некорректный курсор продаж FunPay")
    return {"заказы": rows, "есть_ещё": cursor is not None, "следующий_курсор": cursor}, owner


def разобрать_продажи_funpay(html):
    """Проверить полную страницу собственных продаж без сетевых запросов."""
    return _разобрать_продажи_funpay(html)[0]


def поставщик_истории_продаж_funpay(data_root, *, session_factory=requests.Session, workspace_key=None, include_owner=False):
    """Создать явное чтение продаж. Ключ читается только при вызове."""
    lock = Lock()
    root = Path(data_root)

    def read(cursor=None):
        if cursor is not None and (not isinstance(cursor, str) or not _ID.fullmatch(cursor)):
            raise ValueError("Некорректный курсор продаж FunPay")
        if not lock.acquire(blocking=False):
            raise RuntimeError("Чтение продаж FunPay уже выполняется")
        try:
            key = _read_key(root / "funpay_config.json") if workspace_key is None else workspace_key
            if not isinstance(key, str) or not key or any(c in key for c in "\r\n;"):
                raise ValueError("Golden Key FunPay не настроен")
            deadline = time.monotonic() + 25
            headers = {"Accept-Language": "ru"}
            with session_factory() as session:
                session.cookies.set("golden_key", key, domain="funpay.com", path="/", secure=True)
                with session.get("https://funpay.com/orders/trade", headers=headers, timeout=8,
                                 allow_redirects=False, stream=True) as response:
                    _check_access(response)
                    first = _body(response, deadline)
                # Проверяем вход на полной странице перед чтением продолжения.
                initial, seller = _разобрать_продажи_funpay(first)
                if cursor is None:
                    return dict(initial, seller_id=seller) if include_owner else initial
                with session.post("https://funpay.com/orders/trade", data={"continue": cursor},
                                  headers=headers, timeout=8, allow_redirects=False, stream=True) as response:
                    _check_access(response)
                    page = _body(response, deadline)
                result, _ = _разобрать_продажи_funpay(page, требуется_вход=False, продавец_id=seller)
                if result["следующий_курсор"] == cursor:
                    raise ValueError("Курсор продаж FunPay не изменился")
                return dict(result, seller_id=seller) if include_owner else result
        finally:
            lock.release()
    return read
