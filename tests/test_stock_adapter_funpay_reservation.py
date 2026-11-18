from funpay_orders import count_reserved_sets
from inventory_stock_adapter import stock_from_inventory_cache


def test_count_reserved_sets_uses_active_funpay_reservations():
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

    assert count_reserved_sets(orders) == 5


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


def test_stock_adapter_preserves_reserved_quantity():
    snapshot = stock_from_inventory_cache(
        {"games": {}},
        lambda _cache: (7, []),
        reserved_quantity=3,
    )

    assert snapshot.available_quantity == 7
    assert snapshot.reserved_quantity == 3
    assert snapshot.total_tracked_quantity is None
