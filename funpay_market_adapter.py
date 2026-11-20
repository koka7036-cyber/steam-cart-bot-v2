"""Read-only FunPay market page adapter with explicit product-to-lot mapping.

The caller supplies a session (for example, from bot.get_fp_session), a FunPay
category ID and the lot IDs already verified to represent the specified product.
Only the requested category page is read; no pagination is performed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

from market_model import РыночноеПредложение, СнимокРынка, собрать_снимок_рынка


_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)
_CURRENCIES = {"₽": "RUB", "RUB": "RUB", "$": "USD", "USD": "USD", "€": "EUR", "EUR": "EUR"}


def _lot_id(href: str) -> str:
    url = urlsplit(urljoin("https://funpay.com/", href))
    query = parse_qs(url.query, keep_blank_values=True)
    ids = query.get("id", [])
    if (
        url.scheme != "https"
        or url.netloc != "funpay.com"
        or url.path != "/lots/offer"
        or len(ids) != 1
        or not re.fullmatch(r"[0-9]+", ids[0])
    ):
        raise ValueError("Некорректная ссылка на предложение FunPay.")
    return ids[0]


def _price(text: str) -> tuple[Decimal, str]:
    text = " ".join(text.split())
    match = re.fullmatch(
        r"([0-9]+(?: [0-9]{3})*(?:[.,][0-9]{1,2})?)\s*(₽|\$|€|RUB|USD|EUR)",
        text,
        re.IGNORECASE,
    )
    if not match:
        raise ValueError("Некорректная цена или валюта предложения FunPay.")
    amount = Decimal(match.group(1).replace(" ", "").replace(",", "."))
    return amount, _CURRENCIES[match.group(2).upper()]


@dataclass
class _Row:
    href: str
    price: list[str] = field(default_factory=list)
    amount: list[str] = field(default_factory=list)
    fields: set[str] = field(default_factory=set)


class _MarketPageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, set[str]]] = []
        self.has_table = False
        self.rows: list[tuple[str, str, str]] = []
        self.row: _Row | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if "tc" in classes or "tc-list" in classes:
            self.has_table = True
        if tag == "a" and "tc-item" in classes:
            if self.row is not None:
                raise ValueError("Вложенное предложение FunPay.")
            self.row = _Row(attributes.get("href") or "")
        if self.row is not None:
            for class_name in ("tc-price", "tc-amount"):
                if class_name in classes:
                    if class_name in self.row.fields:
                        raise ValueError("Повторное поле предложения FunPay.")
                    self.row.fields.add(class_name)
        if tag not in _VOID_TAGS:
            self.stack.append((tag, classes))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self.row is None:
            return
        classes = set().union(*(classes for _, classes in self.stack))
        if "tc-price" in classes:
            self.row.price.append(data)
        if "tc-amount" in classes:
            self.row.amount.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID_TAGS:
            return
        if not self.stack or self.stack[-1][0] != tag:
            if self.row is not None:
                raise ValueError("Некорректная разметка предложения FunPay.")
            return
        _, classes = self.stack.pop()
        if tag == "a" and "tc-item" in classes:
            if self.row is None:
                raise ValueError("Некорректная разметка предложения FunPay.")
            self.rows.append((self.row.href, "".join(self.row.price), "".join(self.row.amount)))
            self.row = None


def получить_снимок_funpay(
    session: requests.Session,
    идентификатор_товара: str,
    идентификатор_категории: str,
    идентификаторы_лотов: set[str],
) -> СнимокРынка:
    """Fetch one page and include only explicitly mapped lot IDs.

    An empty or invalid mapping is rejected; unknown page rows are not assigned
    to the product. HTTP failures and invalid matched rows raise an exception.
    """
    if not isinstance(идентификатор_товара, str) or not идентификатор_товара.strip():
        raise ValueError("Идентификатор товара не может быть пустым.")
    if not isinstance(идентификатор_категории, str) or not re.fullmatch(r"[0-9]+", идентификатор_категории):
        raise ValueError("Некорректный идентификатор категории FunPay.")
    if not идентификаторы_лотов or any(
        not isinstance(lot_id, str) or not re.fullmatch(r"[0-9]+", lot_id)
        for lot_id in идентификаторы_лотов
    ):
        raise ValueError("Требуется явное сопоставление товара с ID лотов FunPay.")

    response = session.get(
        f"https://funpay.com/lots/{идентификатор_категории}/trade",
        timeout=15,
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError("Неожиданный HTTP-ответ FunPay.")

    parser = _MarketPageParser()
    parser.feed(response.text)
    parser.close()
    if not parser.has_table or parser.row is not None:
        raise ValueError("Не удалось прочитать таблицу предложений FunPay.")

    предложения: list[РыночноеПредложение] = []
    seen: set[str] = set()
    товар = идентификатор_товара.strip()
    for href, raw_price, raw_amount in parser.rows:
        lot_id = _lot_id(href)
        if lot_id not in идентификаторы_лотов:
            continue
        if lot_id in seen:
            raise ValueError("Повторный ID предложения FunPay.")
        seen.add(lot_id)
        price, currency = _price(raw_price)
        amount = " ".join(raw_amount.split())
        if not re.fullmatch(r"[0-9]+(?: [0-9]{3})*", amount) or int(amount.replace(" ", "")) < 1:
            raise ValueError("Некорректное количество предложения FunPay.")
        предложения.append(
            РыночноеПредложение("FunPay", lot_id, товар, price, currency, int(amount.replace(" ", "")))
        )
    return собрать_снимок_рынка(товар, предложения)
