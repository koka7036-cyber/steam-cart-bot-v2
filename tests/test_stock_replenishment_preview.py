from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from market_model import РыночноеПредложение
from stock_replenishment_preview import calculate_replenishment_quantity, preview_replenishment
from stock_thresholds import StockThresholds


THRESHOLDS = StockThresholds(5, 10, 20)


@pytest.mark.parametrize(
    ("available", "pending", "expected"),
    [
        (2, 0, 8),
        (2, 2, 6),
        (3, 2, 5),
        (2, 4, 0),
        (2, 8, 0),
        (2, 12, 0),
    ],
)
def test_replenishment_uses_effective_stock(available, pending, expected):
    assert calculate_replenishment_quantity(
        available_quantity=available,
        pending_quantity=pending,
        thresholds=THRESHOLDS,
    ) == expected


@pytest.mark.parametrize(
    ("available", "pending", "thresholds"),
    [
        (None, 0, THRESHOLDS),
        (-1, 0, THRESHOLDS),
        (True, 0, THRESHOLDS),
        (0, None, THRESHOLDS),
        (0, -1, THRESHOLDS),
        (0, 1.5, THRESHOLDS),
        (0, 0, None),
    ],
)
def test_replenishment_rejects_unknown_or_invalid_inputs(available, pending, thresholds):
    with pytest.raises(ValueError):
        calculate_replenishment_quantity(
            available_quantity=available,
            pending_quantity=pending,
            thresholds=thresholds,
        )


def test_equal_minimum_and_target_needs_no_replenishment():
    assert calculate_replenishment_quantity(
        available_quantity=5,
        pending_quantity=0,
        thresholds=StockThresholds(5, 5, 5),
    ) == 0


def _preview(**changes):
    values = {
        "available_quantity": 2,
        "pending_quantity": 2,
        "thresholds": THRESHOLDS,
        "offer": РыночноеПредложение(
            источник="FunPay",
            идентификатор_предложения="offer-1",
            идентификатор_товара="product-1",
            цена=Decimal("12.35"),
            валюта="RUB",
            количество=6,
        ),
        "product_id": "product-1",
        "expected_source": "FunPay",
        "budget": Decimal("74.10"),
        "budget_currency": "RUB",
        "sale_price": Decimal("20"),
        "sale_currency": "RUB",
        "exchange_rate": Decimal("1"),
        "other_costs": Decimal("1"),
        "risk_reserve": Decimal("0.50"),
        "commission_rate": Decimal("0.10"),
        "marketplace_commission_rate": Decimal("0"),
        "price_step": Decimal("0.01"),
        "minimum_profit": Decimal("2"),
        "last_checked_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "checked_at": datetime(2026, 1, 1, 1, tzinfo=timezone.utc),
        "check_interval": timedelta(hours=1),
    }
    values.update(changes)
    return preview_replenishment(**values)


@pytest.mark.parametrize(
    ("budget", "sufficient", "remaining"),
    [
        (Decimal("74.10"), True, Decimal("0")),
        (Decimal("74.09"), False, Decimal("-0.01")),
    ],
)
def test_preview_checks_budget_for_calculated_quantity(budget, sufficient, remaining):
    result = _preview(budget=budget)

    assert result.quantity == 6
    assert result.budget_estimate is not None
    assert result.budget_estimate.количество == 6
    assert result.budget_estimate.стоимость == Decimal("74.10")
    assert result.budget_estimate.остаток_бюджета == remaining
    assert result.budget_estimate.бюджет_достаточен is sufficient
    assert result.blocked is not sufficient


def test_preview_does_not_evaluate_estimates_when_replenishment_is_not_needed():
    result = _preview(
        available_quantity=8, sale_price=None, last_checked_at=None, expected_source=None
    )

    assert result.quantity == 0
    assert result.budget_estimate is None
    assert result.profitability_estimate is None
    assert result.check_due is None
    assert result.source_matches is None
    assert result.blocked is None


@pytest.mark.parametrize(
    "changes",
    [
        {"budget": Decimal("NaN")},
        {"budget_currency": "USD"},
        {"product_id": "different"},
        {"pending_quantity": 0},
    ],
)
def test_preview_rejects_invalid_budget_or_incompatible_offer(changes):
    with pytest.raises(ValueError):
        _preview(**changes)


@pytest.mark.parametrize(
    ("sale_price", "meets_minimum"),
    [
        (Decimal("17.61"), False),
        (Decimal("17.62"), True),
        (Decimal("18.00"), True),
    ],
)
def test_preview_blocks_below_minimum_profitable_price(sale_price, meets_minimum):
    result = _preview(sale_price=sale_price)

    assert result.profitability_estimate is not None
    assert result.profitability_estimate.minimum_sale_price == Decimal("17.62")
    assert result.profitability_estimate.meets_minimum_profit is meets_minimum
    assert result.blocked is not meets_minimum


@pytest.mark.parametrize(
    "changes",
    [
        {"sale_price": Decimal("NaN")},
        {"sale_price": Decimal("-1")},
        {"sale_price": 20.0},
        {"sale_price": Decimal("20.001")},
        {"minimum_profit": Decimal("-1")},
        {"sale_currency": ""},
        {"sale_currency": "USD", "exchange_rate": Decimal("0")},
    ],
)
def test_preview_rejects_invalid_profitability_inputs(changes):
    with pytest.raises(ValueError):
        _preview(**changes)


def test_preview_converts_offer_price_to_sale_currency():
    result = _preview(
        sale_currency="USD",
        exchange_rate=Decimal("2"),
        sale_price=Decimal("31.34"),
    )

    assert result.profitability_estimate is not None
    assert result.profitability_estimate.minimum_sale_price == Decimal("31.34")
    assert result.blocked is False


@pytest.mark.parametrize(
    ("elapsed", "due"),
    [
        (timedelta(minutes=59, seconds=59), False),
        (timedelta(hours=1), True),
        (timedelta(hours=2), True),
    ],
)
def test_preview_blocks_until_check_interval_has_elapsed(elapsed, due):
    last_checked = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = _preview(last_checked_at=last_checked, checked_at=last_checked + elapsed)

    assert result.check_due is due
    assert result.blocked is not due


def test_preview_compares_check_times_as_instants():
    result = _preview(
        last_checked_at=datetime(2026, 1, 1, 2, tzinfo=timezone(timedelta(hours=2))),
        checked_at=datetime(2026, 1, 1, 1, tzinfo=timezone.utc),
    )
    assert result.check_due is True


@pytest.mark.parametrize(
    "changes",
    [
        {"last_checked_at": None},
        {"last_checked_at": datetime(2026, 1, 1)},
        {"checked_at": None},
        {"checked_at": datetime(2025, 12, 31, tzinfo=timezone.utc)},
        {"check_interval": None},
        {"check_interval": timedelta(0)},
        {"check_interval": timedelta(seconds=-1)},
    ],
)
def test_preview_rejects_unknown_or_invalid_check_timing(changes):
    with pytest.raises(ValueError):
        _preview(**changes)


@pytest.mark.parametrize(
    ("source", "matches"),
    [("FunPay", True), ("Other", False), ("funpay", False)],
)
def test_preview_checks_expected_source(source, matches):
    result = _preview(expected_source=source)

    assert result.source_matches is matches
    assert result.blocked is not matches


@pytest.mark.parametrize("source", [None, "", " ", " FunPay ", 1])
def test_preview_rejects_unknown_or_invalid_expected_source(source):
    with pytest.raises(ValueError, match="expected_source"):
        _preview(expected_source=source)
