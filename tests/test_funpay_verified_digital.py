"""Проверки границы доверия цифрового заказа FunPay без сети."""
from dataclasses import dataclass, replace
from enum import Enum

import pytest

from product_model import Product
from services.digital_marketplace_binding import проецировать_цифровую_покупку
from services.funpay_verified_digital import (
    СвязьЗаказаСЛотомFunPay,
    проверить_цифровой_заказ_funpay,
)


class Status(Enum):
    PAID = 0
    CLOSED = 1
    REFUNDED = 2


@dataclass
class Order:
    id: str = "ABCD1234"
    seller_id: int = 42
    status: Status = Status.PAID
    amount: int = 3


LINK = СвязьЗаказаСЛотомFunPay("ABCD1234", 42, "12345", 3)


def check(order=None, **options):
    args = dict(
        продавец_id=42, тип_полного_заказа=Order, оплаченный_статус=Status.PAID,
        источник_связи=lambda order_id, seller_id: LINK,
    )
    args.update(options)
    return проверить_цифровой_заказ_funpay("ABCD1234", Order() if order is None else order, **args)


def test_confirmed_order_projects_units_without_delivery():
    result = check()
    assert result.причина is None
    product = Product("key", "games", "Ключ", "local", "keys", 1, 2, "RUB", 9, "key", "low",
                      funpay_lot_id="12345", funpay_units_per_item=2, catalog_active=True)
    order = проецировать_цифровую_покупку(result.покупка, (product,))
    assert order.количество == 6 and order.товар_id == "key"
    assert order.ключ_идемпотентности == "FunPay:ABCD1234"


def test_candidate_fields_never_replace_independent_source():
    order = Order()
    order.lot_id = "12345"
    result = check(order, источник_связи=None)
    assert result.покупка is None and result.причина == "link_source_missing"
    result = check(order, источник_связи=lambda *_: {"lot_id": "12345"})
    assert result.причина == "link_invalid"
    assert check(order, источник_связи=lambda *_: None).причина == "link_missing"


@pytest.mark.parametrize(("order", "reason"), [
    ({"id": "ABCD1234", "status": "PAID"}, "order_invalid"),
    (Order(id="OTHER123"), "order_mismatch"),
    (Order(seller_id=21), "seller_mismatch"),
    (Order(seller_id=True), "seller_mismatch"),
    (Order(status=Status.CLOSED), "payment_unconfirmed"),
    (Order(status=Status.REFUNDED), "payment_unconfirmed"),
    (Order(amount=True), "quantity_invalid"),
    (Order(amount=0), "quantity_invalid"),
    (Order(amount=10001), "quantity_invalid"),
    (Order(amount="3"), "quantity_invalid"),
])
def test_unconfirmed_sdk_order_never_queries_link(order, reason):
    calls = []
    result = check(order, источник_связи=lambda *args: calls.append(args))
    assert result.причина == reason and result.покупка is None
    assert not calls and result.описание


@pytest.mark.parametrize(("link", "reason"), [
    (replace(LINK, заказ_id="OTHER123"), "link_mismatch"),
    (replace(LINK, продавец_id=43), "link_mismatch"),
    (replace(LINK, продаж=2), "quantity_mismatch"),
    (replace(LINK, лот_id="012345"), "link_invalid"),
    (replace(LINK, лот_id="https://example.com"), "link_invalid"),
    (replace(LINK, продаж=True), "link_invalid"),
    (replace(LINK, продавец_id=True), "link_invalid"),
])
def test_link_must_match_exact_order_seller_and_quantity(link, reason):
    result = check(источник_связи=lambda *_: link)
    assert result.причина == reason and result.покупка is None


def test_source_error_is_sanitized_and_lookup_bound_to_order():
    calls = []

    def source(order_id, seller_id):
        calls.append((order_id, seller_id))
        raise RuntimeError("private source details")

    result = check(источник_связи=source)
    assert calls == [("ABCD1234", 42)]
    assert result.причина == "link_unavailable"
    assert "private" not in result.описание


def test_bad_sdk_configuration_is_rejected():
    assert check(оплаченный_статус=Status.CLOSED).причина == "sdk_contract_invalid"
    assert check(тип_полного_заказа=None).причина == "sdk_contract_invalid"
    assert check(оплаченный_статус="PAID").причина == "sdk_contract_invalid"
