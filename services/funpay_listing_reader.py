"""Явное чтение собственных форм лотов FunPay без отправки форм."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import stat
import time

import requests

from listing_snapshots import ListingSnapshot

MAX_BOUND_ITEMS = 12
_MAX_PAGE = 1024 * 1024
_FIELDS = {"node_id", "offer_id", "price", "amount", "fields[summary][ru]", "fields[summary][en]",
           "fields[desc][ru]", "fields[desc][en]"}


class _EditorParser(HTMLParser):
    """Сохраняет только разрешённые поля, исключая ключи и данные автовыдачи."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = 0
        self.inside = False
        self.values = {}
        self.textarea = None
        self.select = None
        self.offer = None
        self.auto_delivery = False
        self.feedback_depth = 0
        self.feedback_text = ""
        self.currencies = set()
        self.invalid_numbers = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and "form-offer-editor" in (attrs.get("class") or "").split():
            self.forms += 1
            self.inside = True
            self.offer = attrs.get("data-offer")
        if not self.inside:
            return
        if self.feedback_depth:
            if tag == "span":
                self.feedback_depth += 1
        elif tag == "span" and "form-control-feedback" in (attrs.get("class") or "").split():
            self.feedback_depth = 1
            self.feedback_text = ""
        if tag == "input" and attrs.get("name") == "auto_delivery":
            self.auto_delivery |= ("checked" in attrs if attrs.get("type") == "checkbox"
                                   else attrs.get("value") in ("on", "1"))
            return
        if attrs.get("name") in {"price", "amount"} and (
            tag != "input" or "disabled" in attrs or (attrs.get("type") or "text") not in {"text", "number"}
        ):
            self.invalid_numbers.add(attrs["name"])
            return
        if tag == "option" and self.select and "selected" in attrs:
            if self.values[self.select] is not None:
                raise ValueError("Повторное выбранное значение FunPay")
            self.values[self.select] = attrs.get("value") or ""
            return
        if tag not in {"input", "textarea", "select"}:
            return
        name = attrs.get("name")
        if name not in _FIELDS:
            return
        if name in self.values:
            raise ValueError("Повторное поле формы FunPay")
        self.values[name] = (attrs.get("value") or "") if tag == "input" else None if tag == "select" else ""
        if tag == "textarea":
            self.textarea = name
        if tag == "select":
            self.select = name

    def handle_data(self, data):
        if self.inside and self.feedback_depth:
            self.feedback_text += data
        if self.inside and self.textarea:
            self.values[self.textarea] += data

    def handle_endtag(self, tag):
        if tag == "span" and self.feedback_depth:
            self.feedback_depth -= 1
            if not self.feedback_depth:
                token = self.feedback_text.strip().upper()
                currency = {"₽": "RUB", "RUB": "RUB", "РУБ.": "RUB", "USD": "USD",
                            "€": "EUR", "EUR": "EUR"}.get(token)
                if currency:
                    self.currencies.add(currency)
        if tag == "textarea":
            self.textarea = None
        if tag == "select":
            self.select = None
        if tag == "form" and self.inside:
            self.inside = False


def parse_funpay_editor(page: str, identity: str) -> dict:
    if not isinstance(page, str) or len(page) > _MAX_PAGE or not re.fullmatch(r"[1-9][0-9]{0,14}", identity):
        raise ValueError("Некорректная форма FunPay")
    parser = _EditorParser()
    parser.feed(page)
    parser.close()
    if parser.forms != 1 or parser.inside:
        raise ValueError("Форма редактирования FunPay не подтверждена")
    evidence = []
    if parser.offer:
        try:
            offer = json.loads(html.unescape(parser.offer))
        except (ValueError, TypeError):
            raise ValueError("Некорректная идентичность лота FunPay") from None
        if isinstance(offer, dict) and "id" in offer:
            evidence.append(str(offer["id"]))
    if parser.values.get("offer_id"):
        evidence.append(parser.values["offer_id"])
    if not evidence or any(value != identity for value in evidence):
        raise ValueError("ID формы FunPay не подтверждён")
    category = parser.values.get("node_id", "")
    if not isinstance(category, str) or not re.fullmatch(r"[1-9][0-9]{0,14}", category):
        raise ValueError("Категория FunPay не подтверждена")
    localized = {}
    for language in ("ru", "en"):
        title = parser.values.get(f"fields[summary][{language}]")
        description = parser.values.get(f"fields[desc][{language}]")
        if title and len(title) > 256 or description and len(description) > 2000:
            raise ValueError("Поля FunPay превышают допустимый размер")
        localized[language] = {"title": title or None, "description": description}
    price = currency = quantity = None
    raw_price = parser.values.get("price")
    if ("price" not in parser.invalid_numbers and isinstance(raw_price, str)
            and re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,4})?", raw_price)
            and len(parser.currencies) == 1 and Decimal(raw_price) > 0):
        price, currency = Decimal(raw_price), next(iter(parser.currencies))
    raw_amount = parser.values.get("amount")
    # При встроенной автовыдаче количество может зависеть от секретных товаров.
    if ("amount" not in parser.invalid_numbers and not parser.auto_delivery
            and isinstance(raw_amount, str) and re.fullmatch(r"[0-9]{1,9}", raw_amount)):
        quantity = int(raw_amount)
    return {"id": identity, "title": localized["ru"]["title"] or localized["en"]["title"] or "",
            "category": category, "localized": localized, "price": price, "currency": currency, "quantity": quantity}


def _read_key(path: Path) -> str:
    # Новый рабочий профиль хранит ключ в Windows. Старые профили не меняют источник.
    marker = path.parent / ".steam-cart-workspace"
    if not path.exists() and marker.is_file() and marker.read_text(encoding="utf-8") == "steam-cart-workspace-v1":
        from services.seller_workspace import SellerWorkspace
        key = SellerWorkspace(path.parent).secret("funpay")
        if not key or len(key) > 4096 or any(c in key for c in "\r\n;"):
            raise ValueError("Golden Key FunPay не настроен")
        return key
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Недопустимый путь конфигурации FunPay")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino) or not stat.S_ISREG(opened.st_mode):
            raise ValueError("Конфигурация FunPay изменилась во время открытия")
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Конфигурация FunPay слишком велика")
    def unique(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ValueError("Повторное поле конфигурации FunPay")
            result[name] = value
        return result

    document = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    key = document.get("golden_key") if isinstance(document, dict) else None
    if not isinstance(key, str) or not key.strip() or len(key) > 4096 or any(c in key for c in "\r\n;"):
        raise ValueError("Golden Key FunPay не настроен")
    return key.strip()


def читать_лоты_funpay(ids: tuple[str, ...], *, каталог_данных: str | Path, session_factory=requests.Session, workspace_key=None) -> ListingSnapshot:
    if (not isinstance(ids, tuple) or not 1 <= len(ids) <= MAX_BOUND_ITEMS or len(set(ids)) != len(ids)
            or any(not isinstance(i, str) or not re.fullmatch(r"[1-9][0-9]{0,14}", i) for i in ids)):
        raise ValueError("Некорректные привязки FunPay")
    key = _read_key(Path(каталог_данных) / "funpay_config.json") if workspace_key is None else workspace_key
    if not isinstance(key, str) or not key or len(key) > 4096 or any(c in key for c in "\r\n;"):
        raise ValueError("Golden Key FunPay не настроен")
    deadline = time.monotonic() + 30
    rows = []
    with session_factory() as session:
        session.cookies.set("golden_key", key, domain="funpay.com", path="/", secure=True)

        def get_page(url, params=None):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Время чтения FunPay истекло")
            with session.get(url, params=params, timeout=min(8, remaining), allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise ValueError("FunPay не подтвердил чтение")
                body = bytearray()
                for chunk in response.iter_content(16384):
                    body.extend(chunk)
                    if len(body) > _MAX_PAGE or time.monotonic() > deadline:
                        raise ValueError("Ответ FunPay превышает ограничения")
                return body.decode("utf-8")

        home = get_page("https://funpay.com/")
        match = re.search(r'data-app-data="([^"]+)"', home)
        if not match:
            raise ValueError("Авторизация FunPay не подтверждена")
        app_data = json.loads(html.unescape(match.group(1)))
        if not isinstance(app_data, dict) or type(app_data.get("userId")) is not int or app_data["userId"] <= 0:
            raise ValueError("Авторизация FunPay не подтверждена")
        for identity in ids:
            page = get_page("https://funpay.com/lots/offerEdit", {"offer": identity})
            rows.append(parse_funpay_editor(page, identity))
    return ListingSnapshot("FunPay", datetime.now(timezone.utc), False, tuple(rows))
