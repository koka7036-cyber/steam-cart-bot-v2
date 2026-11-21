"""Tests for the stock and sales analytics helpers."""
from datetime import datetime, timedelta, timezone

import pytest

from sales_analytics import (
    forecast_sales_units,
    monthly_sales_rates,
    purchase_frequency_change,
    purchase_frequency_per_day,
    sales_quantity_for_period,
    sales_rate_per_day,
    summarize_sales,
)


def ts(hour=12, minute=0):
    today = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
    return today.timestamp()


def test_counts_unused_code_pools_per_platform():
    summary = summarize_sales(
        {
            "a": {"platform": "funpay", "sets": 1, "used": False},
            "b": {"platform": "funpay", "sets": 5, "used": False},
            "c": {"platform": "playerok", "sets": 5, "used": False},
        },
        stock_sets=30,
        cache_updated_at=ts(),
        now=ts(12, 30),
    )
    assert summary["by_platform"]["funpay"]["unused_codes"] == 2
    assert summary["by_platform"]["funpay"]["unused_1_set"] == 1
    assert summary["by_platform"]["funpay"]["unused_5_sets"] == 1
    assert summary["by_platform"]["playerok"]["unused_5_sets"] == 1


def test_used_vouchers_count_as_offers_sent_not_revenue():
    summary = summarize_sales(
        {
            "old": {"platform": "funpay", "sets": 5, "used": True},
            "one": {"platform": "playerok", "sets": 1, "used": True},
        },
        stock_sets=12,
        cache_updated_at=ts(),
        now=ts(12, 30),
    )
    assert summary["by_platform"]["funpay"]["offers_sent"] == 1
    assert summary["by_platform"]["funpay"]["sets_sent"] == 5
    assert summary["by_platform"]["playerok"]["offers_sent"] == 1
    assert summary["by_platform"]["playerok"]["sets_sent"] == 1


def test_today_metrics_include_only_records_with_new_timestamps():
    now = ts(12, 30)
    summary = summarize_sales(
        {
            "legacy": {"platform": "funpay", "sets": 5, "used": True},
            "today": {
                "platform": "funpay",
                "sets": 1,
                "used": True,
                "created_at": ts(10),
                "used_at": ts(11),
            },
            "unused": {
                "platform": "funpay",
                "sets": 5,
                "used": False,
                "created_at": ts(9),
            },
        },
        stock_sets=15,
        cache_updated_at=ts(12),
        now=now,
    )
    stats = summary["by_platform"]["funpay"]
    assert stats["offers_sent"] == 2
    assert stats["sets_sent"] == 6
    assert stats["generated_today"] == 2
    assert stats["offers_sent_today"] == 1
    assert stats["sets_sent_today"] == 1


def test_stock_health_thresholds():
    now = ts(12, 30)
    fresh = ts(12)
    assert summarize_sales({}, 30, fresh, now)["stock_state"] == "ok"
    assert summarize_sales({}, 9, fresh, now)["stock_state"] == "low"
    assert summarize_sales({}, 4, fresh, now)["stock_state"] == "critical"


def test_cache_is_stale_when_missing_or_older_than_six_hours():
    now = ts(12, 30)
    assert summarize_sales({}, 30, None, now)["cache_stale"] is True
    assert summarize_sales({}, 30, now - 7 * 60 * 60, now)["cache_stale"] is True
    assert summarize_sales({}, 30, now - 60, now)["cache_stale"] is False


def test_bad_records_and_unknown_platform_do_not_crash():
    summary = summarize_sales(
        {
            "bad": None,
            "unknown": {"platform": "other-platform", "sets": "bad", "used": True},
        },
        stock_sets="bad",
        cache_updated_at="bad",
        now=ts(12, 30),
    )
    assert summary["stock_sets"] == 0
    assert summary["cache_stale"] is True
    assert summary["by_platform"]["other"]["offers_sent"] == 1
    assert summary["by_platform"]["other"]["sets_sent"] == 0


def test_sales_quantity_counts_units_in_half_open_period():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    sales = [
        (start - timedelta(microseconds=1), 10),
        (start, 2),
        (datetime(2026, 1, 1, 14, tzinfo=timezone(timedelta(hours=2))), 3),
        (end, 20),
    ]

    assert sales_quantity_for_period(iter(sales), start=start, end=end) == 5
    assert sales_quantity_for_period([], start=start, end=end) == 0


@pytest.mark.parametrize(
    "sales",
    [
        None,
        [(datetime(2026, 1, 1), 1)],
        [(datetime(2025, 1, 1, tzinfo=timezone.utc), None)],
        [(datetime(2026, 1, 1, tzinfo=timezone.utc), True)],
        [(datetime(2026, 1, 1, tzinfo=timezone.utc), 0)],
        [("malformed",)],
    ],
)
def test_sales_quantity_rejects_unknown_or_invalid_sales(sales):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        sales_quantity_for_period(sales, start=start, end=start + timedelta(days=1))


def test_sales_quantity_rejects_invalid_period():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        sales_quantity_for_period([], start=start.replace(tzinfo=None), end=start)
    with pytest.raises(ValueError):
        sales_quantity_for_period([], start=start, end=start)


def test_sales_rate_uses_actual_period_and_confirmed_units():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(hours=12)
    sales = [(start, 2), (start + timedelta(hours=1), 3), (end, 99)]

    assert sales_rate_per_day(iter(sales), start=start, end=end) == 10.0
    assert sales_rate_per_day([], start=start, end=end) == 0.0
    assert sales_rate_per_day([(start, 1)], start=start, end=start + timedelta(days=2)) == 0.5


def test_sales_rate_uses_elapsed_time_across_timezones():
    start = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=2)))
    end = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)

    assert sales_rate_per_day([(start, 2)], start=start, end=end) == 4.0


@pytest.mark.parametrize("hours", [0, -1])
def test_sales_rate_rejects_nonpositive_period(hours):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        sales_rate_per_day([], start=start, end=start + timedelta(hours=hours))


def test_sales_rate_rejects_invalid_sale():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        sales_rate_per_day([(start, None)], start=start, end=start + timedelta(days=1))


def test_monthly_sales_rates_use_utc_months_and_leap_year():
    sales = [
        (datetime(2024, 2, 1, tzinfo=timezone.utc), 28),
        (datetime(2024, 3, 1, 1, tzinfo=timezone(timedelta(hours=2))), 1),
        (datetime(2024, 3, 1, tzinfo=timezone.utc), 62),
        (datetime(2025, 1, 1, tzinfo=timezone.utc), 100),
    ]

    rates = monthly_sales_rates(iter(sales), year=2024)

    assert len(rates) == 12
    assert rates[0] == 0
    assert rates[1] == pytest.approx(1)
    assert rates[2] == pytest.approx(2)
    assert rates[3:] == (0,) * 9


@pytest.mark.parametrize("year", [None, True, 0, 9999, 2024.0])
def test_monthly_sales_rates_reject_invalid_year(year):
    with pytest.raises(ValueError, match="year"):
        monthly_sales_rates([], year=year)


def test_monthly_sales_rates_reject_unknown_or_invalid_sales():
    with pytest.raises(ValueError):
        monthly_sales_rates(None, year=2024)
    with pytest.raises(ValueError):
        monthly_sales_rates([(datetime(2023, 1, 1, tzinfo=timezone.utc), 0)], year=2024)


def test_purchase_frequency_counts_purchases_not_units():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(hours=12)
    sales = [
        (start - timedelta(seconds=1), 1),
        (start, 5),
        (start + timedelta(hours=1), 3),
        (end, 1),
    ]

    assert purchase_frequency_per_day(iter(sales), start=start, end=end) == 4.0
    assert purchase_frequency_per_day([], start=start, end=end) == 0.0


def test_purchase_frequency_uses_elapsed_time_across_timezones():
    start = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=2)))
    end = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)

    assert purchase_frequency_per_day([(start, 5)], start=start, end=end) == 2.0


@pytest.mark.parametrize("hours", [0, -1])
def test_purchase_frequency_rejects_nonpositive_period(hours):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        purchase_frequency_per_day([], start=start, end=start + timedelta(hours=hours))


def test_purchase_frequency_rejects_invalid_input():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    for sales in (None, [(start, 0)], [(start.replace(tzinfo=None), 1)]):
        with pytest.raises(ValueError):
            purchase_frequency_per_day(sales, start=start, end=end)
    with pytest.raises(ValueError):
        purchase_frequency_per_day([], start=start.replace(tzinfo=None), end=end)


@pytest.mark.parametrize(
    ("previous_count", "current_count", "absolute", "relative"),
    [(2, 4, 2.0, 1.0), (4, 2, -2.0, -0.5), (2, 2, 0.0, 0.0),
     (0, 2, 2.0, None), (0, 0, 0.0, None)],
)
def test_purchase_frequency_change(previous_count, current_count, absolute, relative):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    boundary = start + timedelta(days=1)
    end = boundary + timedelta(days=1)
    sales = [(start, 5)] * previous_count + [(boundary, 2)] * current_count
    sales.append((end, 1))

    result = purchase_frequency_change(
        iter(sales),
        previous_start=start,
        previous_end=boundary,
        current_start=boundary,
        current_end=end,
    )

    assert result.previous_per_day == previous_count
    assert result.current_per_day == current_count
    assert result.absolute_per_day == absolute
    assert result.relative_change == relative


def test_purchase_frequency_change_compares_elapsed_time_in_utc():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    boundary = (start + timedelta(hours=12)).astimezone(timezone(timedelta(hours=2)))
    result = purchase_frequency_change(
        [(start, 1), (boundary, 3), (boundary, 1)],
        previous_start=start,
        previous_end=boundary,
        current_start=boundary,
        current_end=start + timedelta(days=1),
    )
    assert result.absolute_per_day == 2.0
    assert result.relative_change == 1.0


@pytest.mark.parametrize("case", ["overlap", "reversed", "unequal", "zero", "naive"])
def test_purchase_frequency_change_rejects_incomparable_periods(case):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    previous_start = start
    previous_end = start + timedelta(days=1)
    current_start = previous_end
    current_end = start + timedelta(days=2)
    if case == "overlap":
        current_start -= timedelta(hours=1)
        current_end -= timedelta(hours=1)
    elif case == "reversed":
        current_start = start - timedelta(days=2)
        current_end = start - timedelta(days=1)
    elif case == "unequal":
        current_end += timedelta(hours=1)
    elif case == "zero":
        current_end = current_start
    else:
        previous_start = previous_start.replace(tzinfo=None)

    with pytest.raises(ValueError):
        purchase_frequency_change(
            [], previous_start=previous_start, previous_end=previous_end,
            current_start=current_start, current_end=current_end,
        )


def test_purchase_frequency_change_rejects_invalid_sales():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        purchase_frequency_change(
            [(start, 0)],
            previous_start=start,
            previous_end=start + timedelta(days=1),
            current_start=start + timedelta(days=1),
            current_end=start + timedelta(days=2),
        )


def test_forecast_sales_units_uses_historical_rate_and_future_duration():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history_end = start + timedelta(days=2)
    sales = [(start, 3), (history_end, 100)]

    assert forecast_sales_units(
        iter(sales),
        history_start=start,
        history_end=history_end,
        forecast_start=history_end,
        forecast_end=history_end + timedelta(days=1),
    ) == 1.5
    assert forecast_sales_units(
        [],
        history_start=start,
        history_end=history_end,
        forecast_start=history_end,
        forecast_end=history_end + timedelta(days=1),
    ) == 0.0


def test_forecast_sales_units_uses_elapsed_time_across_timezones():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history_end = start + timedelta(days=1)
    forecast_start = history_end.astimezone(timezone(timedelta(hours=2)))

    assert forecast_sales_units(
        [(start, 4)],
        history_start=start,
        history_end=history_end,
        forecast_start=forecast_start,
        forecast_end=history_end + timedelta(hours=12),
    ) == 2.0


@pytest.mark.parametrize("case", ["zero", "reversed", "overlap", "naive", "history", "sale"])
def test_forecast_sales_units_rejects_invalid_input(case):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history_end = start + timedelta(days=1)
    forecast_start = history_end
    forecast_end = forecast_start + timedelta(days=1)
    sales = [(start, 1)]
    if case == "zero":
        forecast_end = forecast_start
    elif case == "reversed":
        forecast_end = forecast_start - timedelta(hours=1)
    elif case == "overlap":
        forecast_start -= timedelta(hours=1)
    elif case == "naive":
        forecast_start = forecast_start.replace(tzinfo=None)
    elif case == "history":
        history_end = start
    else:
        sales = [(start, 0)]

    with pytest.raises(ValueError):
        forecast_sales_units(
            sales,
            history_start=start,
            history_end=history_end,
            forecast_start=forecast_start,
            forecast_end=forecast_end,
        )
