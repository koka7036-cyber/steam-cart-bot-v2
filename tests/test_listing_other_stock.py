from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import product as combinations

from listing_snapshots import ListingSnapshot
from product_model import Product
from services.listing_other_stock import read_other_listing_demand
from services.listing_stock_sync import plan_listing_stock
from services.sqlite_trading_read_model import ОстаткиТовараЯдра

NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def item(**kwargs):
    base = Product("p", "Категория", "Товар", "manual", "p", Decimal("1"), Decimal("2"),
                   "RUB", 20, "manual", "low", funpay_lot_id="123", funpay_units_per_item=2,
                   playerok_item_id="abc", playerok_units_per_item=3, catalog_active=True)
    return replace(base, **kwargs)


def rows():
    return [{"product_id": "p", "platform": "FunPay", "binding": "123", "lots": 10}]


def snapshot(quantity=4, **kwargs):
    return replace(ListingSnapshot("Playerok", NOW, True, ({"id": "abc", "quantity": quantity},)), **kwargs)


def stock(n):
    return [ОстаткиТовараЯдра("p", n, 0, 0, 0)]


def test_other_listing_is_deducted_in_units():
    demand = read_other_listing_demand(rows(), [item()], [snapshot()], now=NOW)
    assert demand == {"p": 12}
    plan = plan_listing_stock(rows(), [item()], stock(20), other_demand=demand)[0]
    assert (plan["lots"], plan["other_units"]) == (4, 12)


def test_incomplete_stale_missing_or_ambiguous_evidence_blocks():
    for snapshots in ([], [snapshot(complete=False)], [snapshot(captured_at=NOW - timedelta(days=2))],
                      [snapshot(captured_at=NOW + timedelta(seconds=1))], [snapshot(None)],
                      [snapshot(listings=({"id": "abc", "quantity": 1}, {"id": "abc", "quantity": 2}))]):
        demand = read_other_listing_demand(rows(), [item()], snapshots, now=NOW)
        assert demand == {"p": None}
        assert plan_listing_stock(rows(), [item()], stock(20), other_demand=demand)[0]["lots"] is None
    absent = snapshot(listings=())
    assert read_other_listing_demand(rows(), [item()], [absent], now=NOW) == {"p": 0}
    duplicate = replace(item(), product_id="other")
    assert read_other_listing_demand(rows(), [item(), duplicate], [snapshot()], now=NOW) == {"p": None}


def test_steam_budget_is_conservative_for_every_owner_distribution():
    p = item(funpay_units_per_item=None, funpay_sets_per_item=5,
             playerok_units_per_item=None, playerok_sets_per_item=1)
    for pool in combinations(range(6), repeat=3):
        for outside in range(sum(pool) + 1):
            plan = plan_listing_stock(rows(), [p], stock(100), steam_sets={"p": pool},
                                      other_demand={"p": outside})[0]
            for consumed in combinations(*(range(n + 1) for n in pool)):
                if sum(consumed) == outside:
                    actual = sum((n - used) // 5 for n, used in zip(pool, consumed))
                    assert plan["lots"] <= actual


def test_mixed_units_are_not_converted():
    p = item(funpay_units_per_item=None, funpay_sets_per_item=1)
    assert read_other_listing_demand(rows(), [p], [snapshot()], now=NOW) == {"p": None}


def test_fresh_bound_observation_can_replace_a_complete_snapshot():
    observed = snapshot(2, complete=False)
    key = ("Playerok", "abc")
    assert read_other_listing_demand(rows(), [item()], [], observations={key: observed}, now=NOW) == {"p": 6}
    unknown = snapshot(None, complete=False, captured_at=NOW + timedelta(seconds=1))
    assert read_other_listing_demand(rows(), [item()], [snapshot()], observations={key: unknown},
                                    now=NOW + timedelta(seconds=1)) == {"p": None}
    absent = snapshot(complete=False, listings=())
    assert read_other_listing_demand(rows(), [item()], [], observations={key: absent}, now=NOW) == {"p": None}
