import pytest

from funpay_orders import count_cancelled_orders, funpay_cold_start_blockers, filter_reserved_assets


def test_dashboard_counts_refunded_and_cancelled_orders_once():
    orders = [
        {"status": "cancelled"},
        {"status": "offer_sent", "funpay_refunded": True},
        {"status": "refunded"},
        {"status": "completed"},
        {"status": "retry_required"},
    ]
    assert count_cancelled_orders(orders) == 3


def test_dashboard_does_not_double_count_refund_flag_and_cancelled_status():
    assert count_cancelled_orders([{"status": "cancelled", "funpay_refunded": True}]) == 1


def test_cancelled_order_is_terminal_for_cold_start():
    assert funpay_cold_start_blockers({"order": {"status": "cancelled", "reservation": None}}) == []


@pytest.mark.parametrize("status", ("delivered", "refunded_cancelled"))
def test_closed_funpay_statuses_are_terminal_for_cold_start_without_reservation(status):
    assert funpay_cold_start_blockers({"order": {"status": status, "reservation": None}}) == []


@pytest.mark.parametrize("status", ("delivered", "refunded_cancelled"))
def test_closed_funpay_statuses_still_block_cold_start_with_reservation(status):
    assert funpay_cold_start_blockers({
        "order": {"status": status, "reservation": {"asset_ids": ["1"]}}
    }) == [("order", status)]


def test_cancelled_order_with_stale_reservation_stays_excluded_from_available_stock():
    cache = {"games": {"Game": {"Card": ["1", "2"]}}}
    orders = {"cancelled": {"status": "cancelled", "reservation": {"asset_ids": ["1"]}}}
    filtered = filter_reserved_assets(cache, orders=orders)
    assert filtered["games"]["Game"]["Card"] == ["2"]


@pytest.mark.parametrize("reservation", [{}, [], False, 0, ""])
def test_terminal_order_with_malformed_non_null_reservation_blocks_cold_start(reservation):
    orders = {"terminal": {"status": "delivered", "reservation": reservation}}

    assert funpay_cold_start_blockers(orders) == [("terminal", "delivered")]
