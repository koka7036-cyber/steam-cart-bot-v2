"""Проверки периода финансового отчёта администратора."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from financial_expenses import build_store_expense_summary
from financial_preview import build_financial_dashboard_period_snapshot
from services.admin_report_period import select_admin_financial_period


NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


def order(stamp=None, **changes):
    return {"confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
            "currency": "RUB", "occurred_at": stamp, **changes}


def ledger(entries=None, **changes):
    return {"version": 1, "scope": "unallocated", "complete": True, "currency": "RUB",
            "entries": entries if entries is not None else [
                {"id": "a", "confirmed": True, "amount": "7.5", "occurred_at": "2026-12-15T12:00:00Z"},
                {"id": "b", "confirmed": True, "amount": "2.5", "occurred_at": "2026-10-01T12:00:00Z"},
            ], **changes}


@pytest.mark.parametrize("period", ["all", "7d", "30d", "90d"])
def test_period_matches_dashboard_and_expense_summary_without_mutation(period):
    orders = [order("2026-12-15T12:00:00Z"), order("2026-10-01T12:00:00Z"),
              order("2026-12-09T15:00:00+03:00"), order(None, confirmed=False)]
    expenses = ledger()
    original = deepcopy((orders, expenses))
    result = select_admin_financial_period(orders, expenses, period, now=NOW)
    assert (result.records_status, result.ledger_status) == ("готово", "готово")
    expected = build_financial_dashboard_period_snapshot(orders, period, now=NOW)
    actual = build_financial_dashboard_period_snapshot(result.records, "all", now=NOW)
    assert actual["заказов"] == expected["заказов"]
    assert actual["выручка"] == expected["выручка"]
    assert build_store_expense_summary(result.ledger, "all", now=NOW) == build_store_expense_summary(expenses, period, now=NOW)
    assert (orders, expenses) == original


@pytest.mark.parametrize("stamp", [None, "", "2026-12-15", "bad", "2026-12-17T00:00:00Z", 123])
def test_bad_confirmed_date_blocks_only_orders_for_bounded_period(stamp):
    result = select_admin_financial_period([order("2026-12-15T12:00:00Z"), order(stamp)], ledger(), "7d", now=NOW)
    assert result.records is None and result.records_status == "нужна_проверка"
    assert result.ledger is not None and result.ledger_status == "готово"


def test_legacy_all_time_orders_and_unconfirmed_bad_dates():
    all_time = select_admin_financial_period([order(None), order(None, confirmed=False)], None, "all", now=NOW)
    assert len(all_time.records) == 1 and all_time.records_status == "готово"
    assert all_time.ledger is None and all_time.ledger_status == "недоступно"
    bounded = select_admin_financial_period([order(None, confirmed=False)], None, "7d", now=NOW)
    assert bounded.records == () and bounded.records_status == "готово"


def test_ledger_validated_before_filtering_even_outside_period():
    expenses = ledger()
    expenses["entries"][1]["occurred_at"] = "2026-10-01"
    result = select_admin_financial_period([order("2026-12-15T12:00:00Z")], expenses, "7d", now=NOW)
    assert result.records_status == "готово"
    assert result.ledger is None and result.ledger_status == "нужна_проверка"


def test_inclusive_utc_boundary_and_future_expenses():
    boundary = NOW - timedelta(days=7)
    orders = [order(boundary.isoformat()), order((boundary - timedelta(microseconds=1)).isoformat())]
    expenses = ledger([{"id": "a", "confirmed": True, "amount": "1", "occurred_at": "2026-12-09T15:00:00+03:00"},
                       {"id": "b", "confirmed": True, "amount": "2", "occurred_at": "2026-12-09T11:59:59Z"}])
    result = select_admin_financial_period(orders, expenses, "7d", now=NOW)
    assert len(result.records) == 1 and [e["id"] for e in result.ledger["entries"]] == ["a"]
    expenses["entries"][1]["occurred_at"] = "2026-12-16T12:00:01Z"
    result = select_admin_financial_period(orders, expenses, "7d", now=NOW)
    assert result.ledger is None and result.ledger_status == "нужна_проверка"


def test_invalid_sources_and_parameters_are_explicit():
    result = select_admin_financial_period([None], ledger(complete=False), "all", now=NOW)
    assert result.records is None and result.records_status == "нужна_проверка"
    assert result.ledger is None and result.ledger_status == "нужна_проверка"
    assert select_admin_financial_period(None, None, "all", now=NOW).records_status == "недоступно"
    for period in ("bad", "", None):
        with pytest.raises(ValueError):
            select_admin_financial_period([], None, period, now=NOW)
    with pytest.raises(ValueError):
        select_admin_financial_period([], None, "7d", now=NOW.replace(tzinfo=None))
