import pytest

from funpay_orders import count_reserved_sets, filter_reserved_assets
from inventory_stock_adapter import stock_from_inventory_cache


def test_count_reserved_sets_follows_reservation_presence_not_terminal_status():
    orders = {
        "reserved": {
            "status": "reserved",
            "sets_total": 2,
            "reservation": {"asset_ids": ["1", "2"]},
        },
        "sent": {
            "status": "offer_sent",
            "sets_total": 3,
            "reservation": {"asset_ids": ["3", "4", "5"]},
        },
        "cancelled": {
            "status": "cancelled",
            "sets_total": 4,
            "reservation": {"asset_ids": ["6", "7", "8", "9"]},
        },
        "completed": {
            "status": "completed",
            "sets_total": 1,
            "reservation": None,
        },
    }

    assert count_reserved_sets(orders) == 9


def test_count_reserved_sets_accepts_full_funpay_ledger():
    ledger = {
        "orders": {
            "order-1": {
                "status": "delivery_uncertain",
                "sets_total": 1,
                "reservation": {"asset_ids": ["10"]},
            }
        },
        "refunds": {},
    }

    assert count_reserved_sets(ledger) == 1


@pytest.mark.parametrize(
    "reservation,sets_total",
    [({"asset_ids": ["1"]}, None), ({"asset_ids": ["1"]}, 0), ({"asset_ids": ["1"]}, True), ("corrupt", 1), ({}, 1), ({"asset_ids": ["x"]}, 1), ({"asset_ids": ["1", "1"]}, 1)],
)
def test_count_reserved_sets_fails_closed_on_malformed_reservation(reservation, sets_total):
    with pytest.raises(ValueError, match="Invalid FunPay reservation"):
        count_reserved_sets({"order-1": {"reservation": reservation, "sets_total": sets_total}})


def test_count_reserved_sets_rejects_cross_order_and_consumed_asset_reuse():
    shared = {"order-1": {"reservation": {"asset_ids": ["1"]}, "sets_total": 1},
              "order-2": {"reservation": {"asset_ids": ["1"]}, "sets_total": 1}}
    with pytest.raises(ValueError, match="Duplicate FunPay asset allocation"):
        count_reserved_sets(shared)
    with pytest.raises(ValueError, match="Duplicate FunPay asset allocation"):
        count_reserved_sets({"orders": {"order-1": shared["order-1"]}, "consumed_asset_ids": ["1"]})


def test_stock_adapter_preserves_reserved_quantity():
    snapshot = stock_from_inventory_cache(
        {"games": {}},
        lambda _cache: (7, []),
        reserved_quantity=3,
    )

    assert snapshot.available_quantity == 7
    assert snapshot.reserved_quantity == 3
    assert snapshot.total_tracked_quantity is None


@pytest.mark.parametrize(
    "orders,vouchers",
    [("corrupt-orders", {}), ({}, ["corrupt-vouchers"])],
)
def test_reservation_filter_fails_closed_on_malformed_state_container(orders, vouchers):
    cache = {"games": {"Game": {"Card A": ["101"], "Card B": ["102"]}}, "total_cards": 2}

    filtered = filter_reserved_assets(cache, orders=orders, vouchers=vouchers)

    assert filtered["games"] == {"Game": {"Card A": [], "Card B": []}}
    assert filtered["total_cards"] == 0
    assert cache["games"]["Game"] == {"Card A": ["101"], "Card B": ["102"]}


@pytest.mark.parametrize(
    "record",
    [{"reservation": None}, {"status": "future_unknown", "reservation": None}],
)
def test_reservation_filter_fails_closed_on_unknown_funpay_order_state(record):
    cache = {"games": {"Game": {"Card A": ["101"]}}, "total_cards": 1}

    filtered = filter_reserved_assets(cache, orders={"order": record}, vouchers={})

    assert filtered["games"] == {"Game": {"Card A": []}}
    assert filtered["total_cards"] == 0


@pytest.mark.parametrize(
    "orders,vouchers,consumed",
    [
        ({
            "one": {"status": "reserved", "reservation": {"asset_ids": ["101"]}},
            "two": {"status": "reserved", "reservation": {"asset_ids": ["101"]}},
        }, {}, []),
        ({"one": {"status": "reserved", "reservation": {"asset_ids": ["101"]}}},
         {"pin": {"delivery_state": "sending", "reserved_asset_ids": ["101"]}}, []),
        ({"one": {"status": "reserved", "reservation": {"asset_ids": ["101"]}}}, {}, ["101"]),
    ],
)
def test_reservation_filter_fails_closed_on_cross_allocation(orders, vouchers, consumed):
    cache = {"games": {"Game": {"Card A": ["101"], "Card B": ["102"]}}, "total_cards": 2}

    filtered = filter_reserved_assets(
        cache, orders=orders, vouchers=vouchers, consumed_asset_ids=consumed
    )

    assert filtered["games"] == {"Game": {"Card A": [], "Card B": []}}
    assert filtered["total_cards"] == 0


@pytest.mark.parametrize(
    "voucher",
    [
        {"used": True},
        {"used": "false"},
        {"used": True, "trade_offer_id": ""},
        {"delivery_state": "unexpected"},
        {"delivery_state": []},
    ],
)
def test_reservation_filter_hides_all_assets_when_voucher_state_is_unknown(voucher):
    cache = {"games": {"Game": {"Card A": ["101"], "Card B": ["102"]}}, "total_cards": 2}

    filtered = filter_reserved_assets(cache, orders={}, vouchers={"code": voucher})

    assert filtered["games"] == {"Game": {"Card A": [], "Card B": []}}
    assert filtered["total_cards"] == 0


def test_reservation_filter_keeps_assets_reserved_if_failed_voucher_still_has_reservation():
    cache = {"games": {"Game": {"Card A": ["101"], "Card B": ["102"]}}, "total_cards": 2}

    filtered = filter_reserved_assets(
        cache,
        orders={},
        vouchers={"code": {"delivery_state": "failed", "reserved_asset_ids": ["101"]}},
    )

    assert filtered["games"] == {"Game": {"Card A": [], "Card B": ["102"]}}
    assert filtered["total_cards"] == 1
