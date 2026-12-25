"""Проверка отображения остатков без резерва и внешних запросов."""
from unittest.mock import Mock

import pytest

from product_model import Product
from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.digital_order_review import DigitalOrderReview
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


def review(stock_reader=None, *, purchase=None):
    product = Product(
        product_id="key-1", category="keys", name="Ключ", source="local",
        source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
        quantity=7, delivery_method="key", risk_level="low", catalog_active=True,
        funpay_lot_id="123", funpay_units_per_item=3,
    )
    purchase = purchase or ПодтверждённаяПокупка("FunPay", "ABCD", "123", 2, True)
    return DigitalOrderReview(
        lambda *_: {"status": "awaiting_input"}, lambda *_: None, lambda: (product,),
        read_funpay=lambda _: РезультатПроверкиFunPay(purchase, None),
        read_stock=stock_reader,
    )


def test_without_stock_reader_preserves_existing_result():
    assert review().preview("FunPay", "ABCD") == {
        "готово": True, "товар_id": "key-1", "количество": 6,
    }


@pytest.mark.parametrize(("available", "enough"), [(6, True), (7, True), (5, False), (0, False)])
def test_verified_order_compares_exact_units_with_available_stock(available, enough):
    reader = Mock(return_value=ОстаткиТовараЯдра("key-1", available, 2, 9, 1))
    result = review(reader).preview("FunPay", "ABCD")
    assert result == {
        "готово": True, "товар_id": "key-1", "количество": 6,
        "склад": {"доступно": available, "зарезервировано": 2,
                 "ручная_проверка": 1, "достаточно": enough},
    }
    reader.assert_called_once_with("key-1")


@pytest.mark.parametrize("stock", [
    None, {"товар_id": "key-1", "доступно": 20},
    ОстаткиТовараЯдра("other", 20, 0, 0, 0),
])
def test_unavailable_or_mismatched_stock_is_unknown(stock):
    reader = Mock(return_value=stock)
    result = review(reader).preview("FunPay", "ABCD")
    assert result == {"готово": True, "товар_id": "key-1", "количество": 6, "склад": None}
    reader.assert_called_once_with("key-1")


def test_stock_read_failure_does_not_invalidate_verified_order():
    reader = Mock(side_effect=RuntimeError("недоступно"))
    result = review(reader).preview("FunPay", "ABCD")
    assert result == {"готово": True, "товар_id": "key-1", "количество": 6, "склад": None}


@pytest.mark.parametrize("purchase", [
    ПодтверждённаяПокупка("FunPay", "EFGH", "123", 2, True),
    ПодтверждённаяПокупка("FunPay", "ABCD", "456", 2, True),
    ПодтверждённаяПокупка("FunPay", "ABCD", "123", 2, False),
])
def test_unverified_order_never_reads_stock(purchase):
    reader = Mock()
    assert review(reader, purchase=purchase).preview("FunPay", "ABCD")["готово"] is False
    reader.assert_not_called()
