"""Проверки раздельных финансовых отчётов без пересчёта валют."""
from datetime import datetime, timezone

import pytest

from financial_preview import build_financial_dashboard_period_snapshot as snapshot

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def row(currency, revenue="100", **changes):
    return {"confirmed": True, "currency": currency, "revenue": revenue, "cost": "60",
            "commission": "10", "refunds": "0", "expenses": "0",
            "occurred_at": "2026-12-24T12:00:00Z", "product": "Товар", **changes}


@pytest.mark.parametrize("period", ["all", "7d"])
def test_mixed_currencies_are_separate_and_never_converted(period):
    records = [row("RUB"), row("USD", "200"), row("USD", "50", confirmed=False)]
    combined = snapshot(records, period, now=NOW)
    assert combined["статус"] == "нужна_проверка"
    assert combined["выручка"] is None
    assert combined["доступные_валюты"] == ["RUB", "USD"]
    rub = snapshot(records, period, now=NOW, currency="RUB")
    usd = snapshot(records, period, now=NOW, currency="USD")
    assert rub["статус"] == usd["статус"] == "готово"
    assert rub["валюта"] == "RUB" and rub["выручка"] == "100"
    assert usd["валюта"] == "USD" and usd["выручка"] == "200"
    assert usd["чистая_прибыль"] == "130"
    assert usd["группы"]["товары"][0]["выручка"] == "200"
    assert usd["доступные_валюты"] == ["RUB", "USD"]
    if period == "7d":
        assert usd["динамика"] == [{"дата": "2026-12-24", "заказов": 1,
                                    "выручка": "200", "прибыль": "130"}]


def test_available_currencies_are_for_period_before_selection():
    records = [row("RUB"), row("USD", occurred_at="2026-11-01T00:00:00Z")]
    result = snapshot(records, "7d", now=NOW, currency="USD")
    assert result["статус"] == "пусто"
    assert result["доступные_валюты"] == ["RUB"]
    assert result["динамика"] == []
    assert snapshot(records, "all")["доступные_валюты"] == ["RUB", "USD"]


@pytest.mark.parametrize("bad_currency", [None, "", "RUB!", 123])
@pytest.mark.parametrize("period", ["all", "7d"])
def test_unknown_currency_anywhere_blocks_even_selected_report(bad_currency, period):
    records = [row("RUB"), row(bad_currency, occurred_at="2026-11-01T00:00:00Z")]
    result = snapshot(records, period, now=NOW, currency="RUB")
    assert result["статус"] == "нужна_проверка"
    assert result["выручка"] is None and result["доступные_валюты"] == []
    assert snapshot(records, period, now=NOW)["статус"] == "нужна_проверка"


@pytest.mark.parametrize("currency", ["rub", "XXX!", "", 123, "EUR"])
def test_invalid_or_unknown_selection_rejected(currency):
    with pytest.raises(ValueError):
        snapshot([row("RUB")], "all", currency=currency)


def test_all_confirmed_dates_checked_before_currency_filter():
    records = [row("RUB"), row("USD", occurred_at=None)]
    result = snapshot(records, "7d", now=NOW, currency="RUB")
    assert result["статус"] == "нужна_проверка"
    assert result["выручка"] is None


def test_incomplete_amount_in_selected_currency_blocks_its_report():
    records = [row("RUB"), row("USD", cost=None)]
    assert snapshot(records, "all", currency="RUB")["статус"] == "готово"
    assert snapshot(records, "all", currency="USD")["статус"] == "нужна_проверка"


def test_unconfirmed_rows_do_not_supply_currencies():
    result = snapshot([row("RUB"), row(None, confirmed=False)], "all")
    assert result["статус"] == "готово" and result["доступные_валюты"] == ["RUB"]
