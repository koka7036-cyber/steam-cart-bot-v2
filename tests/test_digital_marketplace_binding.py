"""Проверки универсальной привязки без хранилища и торговых операций."""
from dataclasses import replace

import pytest

from product_model import Product
from services.digital_marketplace_binding import (
    ПодтверждённаяПокупка,
    проецировать_цифровую_покупку,
)
from services.trading_core import СостояниеЗаказа


def product(**changes):
    values = dict(
        product_id="key-1", category="keys", name="Ключ", source="local",
        source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
        quantity=7, delivery_method="key", risk_level="low", catalog_active=True,
        funpay_lot_id="123", funpay_units_per_item=3,
        playerok_item_id="item-123", playerok_units_per_item=4,
    )
    return Product(**(values | changes))


@pytest.mark.parametrize(("platform", "lot", "units"), [
    ("FunPay", "123", 9), ("Playerok", "item-123", 12),
])
def test_exact_digital_binding_projects_paid_order_without_mutation(platform, lot, units):
    item = product()
    purchase = ПодтверждённаяПокупка(platform, "ABCD1234", lot, 3, True)
    order = проецировать_цифровую_покупку(purchase, (item,))
    assert order.площадка == platform
    assert order.идентификатор == "ABCD1234"
    assert order.товар_id == "key-1"
    assert order.количество == units
    assert order.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert order.ключ_идемпотентности == f"{platform}:ABCD1234"
    assert item.quantity == 7


@pytest.mark.parametrize("changes", [
    {"площадка": "Other"}, {"заказ_id": "../ABCD"}, {"заказ_id": "abcd"},
    {"лот_id": "00123"}, {"лот_id": None}, {"продаж": True}, {"продаж": 0},
    {"продаж": 10001}, {"оплата_подтверждена": False}, {"оплата_подтверждена": 1},
])
def test_invalid_purchase_is_rejected(changes):
    purchase = ПодтверждённаяПокупка("FunPay", "ABCD1234", "123", 1, True)
    with pytest.raises(ValueError):
        проецировать_цифровую_покупку(replace(purchase, **changes), (product(),))


def test_conflicts_legacy_inactive_and_steam_are_rejected():
    purchase = ПодтверждённаяПокупка("FunPay", "ABCD1234", "123", 1, True)
    item = product()
    legacy = product(funpay_units_per_item=None, funpay_sets_per_item=5)
    for catalog in (
        (), (item, replace(item, product_id="key-2")), (legacy,),
        (replace(item, catalog_active=False),), (replace(item, catalog_active=None),),
        (replace(item, delivery_method="steam_trade"),),
        (replace(item, delivery_method="unknown"),), (item, object()), None,
    ):
        with pytest.raises(ValueError):
            проецировать_цифровую_покупку(purchase, catalog)


def test_quantity_limit_and_untyped_input():
    purchase = ПодтверждённаяПокупка("FunPay", "ABCD1234", "123", 10000, True)
    with pytest.raises(ValueError):
        проецировать_цифровую_покупку(purchase, (product(funpay_units_per_item=101),))
    with pytest.raises(ValueError):
        проецировать_цифровую_покупку({"площадка": "FunPay"}, (product(),))


def test_rejects_duplicate_product_identity_and_control_characters():
    purchase = ПодтверждённаяПокупка("FunPay", "ABCD1234", "123", 1, True)
    item = product()
    duplicate_id = product(funpay_lot_id="456")
    for catalog in ((item, duplicate_id), (product(product_id="bad\nid"),)):
        with pytest.raises(ValueError):
            проецировать_цифровую_покупку(purchase, catalog)
