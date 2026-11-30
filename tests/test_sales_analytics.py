"""Tests for the stock and sales analytics helpers."""
from datetime import datetime
import os
from pathlib import Path

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot
import sales_analytics
from sales_analytics import summarize_sales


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


def test_sales_summary_formatter_renders_validated_summary_without_io():
    updated_at = ts(11, 0)
    summary = summarize_sales(
        {"voucher": {"platform": "funpay", "sets": 1, "used": False}},
        stock_sets=7,
        cache_updated_at=updated_at,
        now=ts(12, 0),
    )

    formatter = getattr(sales_analytics, "format_sales_summary", None)
    assert callable(formatter)
    text = formatter(summary, stock_known=True, cache_updated_at=updated_at)

    assert "Доступно полных сетов: **7**" in text
    assert "Возраст кэша: 60 мин." in text
    assert "Низкий остаток" in text
    assert "Неиспользованные коды: **1** — по 1 сету: **1**" in text


def test_sales_screen_counts_only_stock_after_reservation_filter(monkeypatch):
    raw_cache = {"games": {"game": {str(i): [str(i)] for i in range(5)}}, "updated_at": ts()}
    calls = []

    def load_json(filename, default):
        if filename == bot.CACHE_FILE:
            return raw_cache
        return {"admin_id": None, "vouchers": {}}

    def filter_stock(cache):
        calls.append(cache)
        return {"games": {}, "updated_at": cache["updated_at"]}

    monkeypatch.setattr(bot, "load_json", load_json)
    monkeypatch.setattr(bot, "apply_reserved_assets_to_cache", filter_stock)

    text = bot.build_sales_analytics_text()

    assert calls == [raw_cache]
    assert "Доступно полных сетов: **0**" in text
    assert "Полных сетов в кэше" not in text


def test_sales_screen_reports_corrupt_stock_as_unknown(monkeypatch):
    duplicate_cache = {"games": {"game": {"a": ["1"], "b": ["1"]}}, "updated_at": ts()}
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: duplicate_cache if filename == bot.CACHE_FILE else {"admin_id": None, "vouchers": {}},
    )
    monkeypatch.setattr(bot, "apply_reserved_assets_to_cache", lambda cache: bot.filter_reserved_assets(cache, {}, {}, []))

    text = bot.build_sales_analytics_text()

    assert "Доступный остаток неизвестен" in text
    assert "Критический остаток" not in text


@pytest.mark.parametrize("cache", [
    {"games": None},
    {"games": {"game": {"card": "not-a-list"}}},
    {"games": {"game": {"card": ["invalid-id"]}}},
    {"games": {"game": {"a": ["1"], "b": ["1"]}}},
])
def test_set_count_rejects_corrupt_or_duplicate_asset_ids(cache):
    with pytest.raises(ValueError):
        bot.count_available_sets(cache)


def test_reservation_projection_rejects_corrupt_raw_cache_before_filter(monkeypatch):
    cache = {"games": {"game": {"Card 1": ["1"], "Card 2": ["1"]}}}
    calls = []
    monkeypatch.setattr(
        bot,
        "apply_reserved_assets_to_cache",
        lambda value, **kwargs: calls.append(value) or {"games": {}},
    )

    with pytest.raises(ValueError):
        bot._count_available_sets_after_reservation_filter(cache)

    assert calls == []


def test_reservation_projection_counts_after_filtering_valid_raw_cache(monkeypatch):
    cache = {"games": {"game": {f"Card {index}": [str(index)] for index in range(5)}}}
    filtered = {"games": {"game": {f"Card {index}": [] for index in range(4)}}}
    calls = []
    monkeypatch.setattr(
        bot,
        "apply_reserved_assets_to_cache",
        lambda value, **kwargs: calls.append(value) or filtered,
    )

    available, details = bot._count_available_sets_after_reservation_filter(cache)

    assert (available, details) == (0, [])
    assert calls == [cache]
