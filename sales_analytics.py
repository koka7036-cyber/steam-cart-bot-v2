"""Pure analytics helpers for CardBot stock and voucher health reports."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import time


PLATFORMS = ("funpay", "playerok")
LOW_STOCK_THRESHOLD = 10
CRITICAL_STOCK_THRESHOLD = 5
STALE_CACHE_SECONDS = 6 * 60 * 60


def sales_quantity_for_period(
    sales: Iterable[tuple[datetime, int]],
    *,
    start: datetime,
    end: datetime,
) -> int:
    """Sum supplied confirmed sale units in [start, end).

    The caller supplies complete, deduplicated confirmed sales for one product;
    sent trade offers alone do not establish a sale. No records are fetched.
    """
    for name, value in (("start", start), ("end", end)):
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError(f"{name} must be a timezone-aware datetime")
    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc)
    if start_utc >= end_utc:
        raise ValueError("start must be earlier than end")
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")

    total = 0
    for sale in sales:
        if not isinstance(sale, tuple) or len(sale) != 2:
            raise ValueError("each sale must be a (timestamp, quantity) tuple")
        timestamp, quantity = sale
        if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
            raise ValueError("sale timestamp must be a timezone-aware datetime")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("sale quantity must be a positive integer")
        if start_utc <= timestamp.astimezone(timezone.utc) < end_utc:
            total += quantity
    return total


def sales_rate_per_day(
    sales: Iterable[tuple[datetime, int]],
    *,
    start: datetime,
    end: datetime,
) -> float:
    """Return confirmed units per 24 hours for the supplied interval [start, end).

    The caller is responsible for the completeness and deduplication of sales.
    This describes the supplied period, not a forecast.
    """
    quantity = sales_quantity_for_period(sales, start=start, end=end)
    elapsed = end.astimezone(timezone.utc) - start.astimezone(timezone.utc)
    return quantity / elapsed.total_seconds() * 86400


def forecast_sales_units(
    sales: Iterable[tuple[datetime, int]],
    *,
    history_start: datetime,
    history_end: datetime,
    forecast_start: datetime,
    forecast_end: datetime,
) -> float:
    """Project units at the observed rate for a later interval [start, end).

    The caller supplies complete, deduplicated historical sales for one product
    and ensures the forecast interval is in the future. This unrounded estimate
    is not a purchase recommendation or authorization.
    """
    rate = sales_rate_per_day(sales, start=history_start, end=history_end)
    for name, value in (("forecast_start", forecast_start), ("forecast_end", forecast_end)):
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError(f"{name} must be a timezone-aware datetime")
    start_utc = forecast_start.astimezone(timezone.utc)
    end_utc = forecast_end.astimezone(timezone.utc)
    if start_utc >= end_utc:
        raise ValueError("forecast_start must be earlier than forecast_end")
    if start_utc < history_end.astimezone(timezone.utc):
        raise ValueError("forecast must not overlap the historical period")
    return rate * ((end_utc - start_utc).total_seconds() / 86400)


def purchase_frequency_per_day(
    sales: Iterable[tuple[datetime, int]],
    *,
    start: datetime,
    end: datetime,
) -> float:
    """Return confirmed purchases per 24 hours for the interval [start, end).

    Each record represents one purchase, regardless of its quantity. The caller
    supplies complete, deduplicated records for one product.
    """
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    sales_quantity_for_period(records, start=start, end=end)
    return sales_rate_per_day(
        ((timestamp, 1) for timestamp, _ in records), start=start, end=end
    )


@dataclass(frozen=True)
class PurchaseFrequencyChange:
    previous_per_day: float
    current_per_day: float
    absolute_per_day: float
    relative_change: float | None


def purchase_frequency_change(
    sales: Iterable[tuple[datetime, int]],
    *,
    previous_start: datetime,
    previous_end: datetime,
    current_start: datetime,
    current_end: datetime,
) -> PurchaseFrequencyChange:
    """Compare equal-duration, non-overlapping periods of confirmed purchases.

    Relative change is a fraction of the previous frequency, or None when
    that frequency is zero. Completeness and deduplication are caller supplied;
    this is a historical comparison, not a forecast.
    """
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    previous = purchase_frequency_per_day(
        records, start=previous_start, end=previous_end
    )
    current = purchase_frequency_per_day(
        records, start=current_start, end=current_end
    )
    previous_start_utc = previous_start.astimezone(timezone.utc)
    previous_end_utc = previous_end.astimezone(timezone.utc)
    current_start_utc = current_start.astimezone(timezone.utc)
    current_end_utc = current_end.astimezone(timezone.utc)
    if previous_end_utc > current_start_utc:
        raise ValueError("periods must be chronological and non-overlapping")
    if previous_end_utc - previous_start_utc != current_end_utc - current_start_utc:
        raise ValueError("periods must have equal durations")
    absolute = current - previous
    return PurchaseFrequencyChange(
        previous_per_day=previous,
        current_per_day=current,
        absolute_per_day=absolute,
        relative_change=absolute / previous if previous else None,
    )


def monthly_sales_rates(
    sales: Iterable[tuple[datetime, int]], *, year: int
) -> tuple[float, ...]:
    """Return January-to-December confirmed units per 24 hours, using UTC months.

    The caller supplies complete, deduplicated sales for one product. This
    descriptive profile does not establish a recurring seasonal pattern.
    """
    if not isinstance(year, int) or isinstance(year, bool) or not 1 <= year <= 9998:
        raise ValueError("year must be an integer from 1 to 9998")
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    rates = []
    for month in range(1, 13):
        start = datetime(year, month, 1, tzinfo=timezone.utc)
        end = (
            datetime(year + 1, 1, 1, tzinfo=timezone.utc)
            if month == 12
            else datetime(year, month + 1, 1, tzinfo=timezone.utc)
        )
        rates.append(sales_rate_per_day(records, start=start, end=end))
    return tuple(rates)


def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_timestamp(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) and result > 0 else None


def summarize_sales(vouchers, stock_sets, cache_updated_at, now=None):
    """Summarize successful trade offers and current code pools without inventing revenue.

    The existing used flag is set after Steam returns a trade-offer ID. It means
    an offer was sent, not that the buyer has accepted it. Historical vouchers
    without used_at remain in all-time totals but are excluded from today's
    metrics so the report does not fabricate timestamps.
    """
    current_ts = float(time.time() if now is None else now)
    today_start = datetime.fromtimestamp(current_ts).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()

    def empty_stats():
        return {
            "generated_codes": 0,
            "generated_today": 0,
            "unused_codes": 0,
            "unused_1_set": 0,
            "unused_5_sets": 0,
            "offers_sent": 0,
            "sets_sent": 0,
            "offers_sent_today": 0,
            "sets_sent_today": 0,
        }

    by_platform = {platform: empty_stats() for platform in PLATFORMS}
    by_platform["other"] = empty_stats()

    if not isinstance(vouchers, dict):
        vouchers = {}

    for voucher in vouchers.values():
        if not isinstance(voucher, dict):
            continue

        platform = str(voucher.get("platform", "funpay") or "funpay").lower()
        if platform not in by_platform:
            platform = "other"
        stats = by_platform[platform]
        sets_count = _safe_int(voucher.get("sets"), 0)
        created_at = _safe_timestamp(voucher.get("created_at"))
        used_at = _safe_timestamp(voucher.get("used_at"))
        is_used = voucher.get("used") is True

        stats["generated_codes"] += 1
        if created_at is not None and today_start <= created_at <= current_ts:
            stats["generated_today"] += 1

        if not is_used:
            stats["unused_codes"] += 1
            if sets_count == 1:
                stats["unused_1_set"] += 1
            elif sets_count == 5:
                stats["unused_5_sets"] += 1
            continue

        stats["offers_sent"] += 1
        stats["sets_sent"] += max(0, sets_count)
        if used_at is not None and today_start <= used_at <= current_ts:
            stats["offers_sent_today"] += 1
            stats["sets_sent_today"] += max(0, sets_count)

    stock_sets = max(0, _safe_int(stock_sets, 0))
    cache_ts = _safe_timestamp(cache_updated_at)
    cache_age_seconds = (
        max(0, int(current_ts - cache_ts)) if cache_ts is not None else None
    )

    if stock_sets < CRITICAL_STOCK_THRESHOLD:
        stock_state = "critical"
    elif stock_sets < LOW_STOCK_THRESHOLD:
        stock_state = "low"
    else:
        stock_state = "ok"

    return {
        "by_platform": by_platform,
        "stock_sets": stock_sets,
        "stock_state": stock_state,
        "cache_age_seconds": cache_age_seconds,
        "cache_stale": (
            cache_age_seconds is None or cache_age_seconds > STALE_CACHE_SECONDS
        ),
        "low_stock_threshold": LOW_STOCK_THRESHOLD,
        "critical_stock_threshold": CRITICAL_STOCK_THRESHOLD,
        "stale_cache_seconds": STALE_CACHE_SECONDS,
    }
