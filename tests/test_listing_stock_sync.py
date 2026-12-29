from dataclasses import replace
from decimal import Decimal

import pytest

from product_model import Product
from services.listing_stock_sync import plan_listing_stock
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


def product(**kwargs):
    base = Product("p", "Категория", "Товар", "manual", "p", Decimal("1"), Decimal("2"),
                   "RUB", 999, "manual", "low", funpay_lot_id="123", funpay_units_per_item=1,
                   playerok_item_id="abc", playerok_units_per_item=5, catalog_active=True)
    return replace(base, **kwargs)


def rows(fp=10, po=10):
    return [{"product_id": "p", "platform": "FunPay", "binding": "123", "lots": fp},
            {"product_id": "p", "platform": "Playerok", "binding": "abc", "lots": po}]


def stock(n):
    return [ОстаткиТовараЯдра("p", n, 4, 8, 2)]


def test_shared_stock_accounts_for_pack_sizes_and_caps():
    plan = plan_listing_stock(rows(), [product()], stock(17))
    assert [(p["lots"], p["units_per_lot"]) for p in plan] == [(7, 1), (2, 5)]
    assert sum(p["lots"] * p["units_per_lot"] for p in plan) == 17
    plan = plan_listing_stock(rows(fp=1, po=2), [product()], stock(100))
    assert [p["lots"] for p in plan] == [1, 2]


def test_zero_and_small_stock_never_overallocate():
    for available in range(25):
        plan = plan_listing_stock(rows(), [product()], stock(available))
        assert sum(p["lots"] * p["units_per_lot"] for p in plan) <= available
    assert [p["lots"] for p in plan_listing_stock(rows(), [product()], stock(0))] == [0, 0]


def test_unknown_binding_blocks_the_whole_product():
    requests = rows()
    requests[1]["binding"] = "other"
    plan = plan_listing_stock(requests, [product()], stock(20))
    assert all(p["lots"] is None for p in plan)
    assert plan[0]["state"] == "другая строка товара не подтверждена"
    assert all(p["lots"] is None for p in plan_listing_stock(rows(), [product()], []))
    assert all(p["lots"] is None for p in plan_listing_stock(rows(), [product(catalog_active=None)], stock(5)))


def test_duplicate_binding_or_request_is_not_allocated():
    other = replace(product(), product_id="other")
    assert all(p["lots"] is None for p in plan_listing_stock(rows(), [product(), other], stock(20)))
    assert all(p["lots"] is None for p in plan_listing_stock(rows() + rows()[:1], [product()], stock(20)))
    with pytest.raises(ValueError):
        plan_listing_stock(rows(), [product()], stock(20) * 2)


def test_digital_units_and_large_caps():
    p = product(funpay_units_per_item=3)
    plan = plan_listing_stock(rows(fp=100000, po=100000), [p], stock(800003))
    assert [p["units_per_lot"] for p in plan] == [3, 5]
    assert sum(p["lots"] * p["units_per_lot"] for p in plan) <= 800003


def test_steam_cards_are_not_counted_as_complete_sets():
    p = product(funpay_units_per_item=None, funpay_sets_per_item=1)
    plan = plan_listing_stock(rows(), [p], stock(100))
    assert plan[0]["state"] == "нужна отдельная проверка полных Steam-наборов"
    assert all(item["lots"] is None for item in plan)


def test_steam_orders_cannot_span_accounts():
    p = product(funpay_units_per_item=None, funpay_sets_per_item=5,
                playerok_units_per_item=None, playerok_sets_per_item=5)
    plan = plan_listing_stock(rows(), [p], stock(100), steam_sets={"p": (3, 3)})
    assert [item["lots"] for item in plan] == [0, 0]
    plan = plan_listing_stock(rows(), [p], stock(100), steam_sets={"p": (5, 5)})
    assert [item["lots"] for item in plan] == [1, 1]
    assert all(item["unit"] == "наборов" for item in plan)


def test_mixed_steam_and_digital_units_block_distribution():
    p = product(funpay_units_per_item=None, funpay_sets_per_item=1)
    plan = plan_listing_stock(rows(), [p], stock(5), steam_sets={"p": (5,)})
    assert all(item["lots"] is None for item in plan)
