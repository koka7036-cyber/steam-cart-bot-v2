"""Проверки полного финансового CSV без рабочих данных."""
import csv
from datetime import datetime, timezone
from io import StringIO

import pytest

from financial_preview import build_financial_dashboard_period_snapshot
from services.financial_report_export import build_financial_csv

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def record(**changes):
    return {"confirmed": True, "occurred_at": "2026-12-24T12:00:00Z",
            "currency": "RUB", "revenue": "100.25", "cost": "40",
            "commission": "10", "refunds": "2", "expenses": "3",
            "product": "Ключ", "category": "Игры", "platform": "FunPay", "supplier": "Поставщик",
            **changes}


def ledger(**changes):
    return {"version": 1, "scope": "unallocated", "complete": True, "currency": "RUB",
            "entries": [{"id": "expense-1", "confirmed": True, "occurred_at": "2026-12-24T12:00:00Z",
                         "amount": "7.25"}], **changes}


def rows(text):
    return list(csv.DictReader(StringIO(text, newline=""), delimiter=";"))


def test_full_groups_preserve_long_labels_and_dashboard_limit():
    records = [record(product=f"Товар {i:03d} " + "д" * 60) for i in range(130)]
    view = build_financial_dashboard_period_snapshot(records, "7d", now=NOW)
    assert view["группы_обрезаны"] and len(view["группы"]["товары"]) == 100
    text = build_financial_csv(records, ledger(), "7d", now=NOW)
    assert not text.startswith("\ufeff") and "\r\n" in text
    data = rows(text)
    products = [r for r in data if r["Раздел"] == "Товары"]
    assert len(products) == 130 and all(len(r["Группа"]) > 48 for r in products)
    assert data[0]["Заказы"] == "130" and data[0]["Выручка"] == "13032.5"
    assert data[0]["Чистая прибыль"] == "5882.5"
    assert products[0]["Себестоимость"] == "40"
    assert products[0]["Комиссии"] == "10"
    assert products[0]["Возвраты"] == "2"
    assert products[0]["Прочие расходы"] == "3"
    assert products[0]["Чистая прибыль"] == "45.25"
    assert "себестоимость" not in view["группы"]["товары"][0]
    assert data[-1]["Общие расходы магазина"] == "7.25"
    assert data[-1]["Чистая прибыль магазина"] == "5875.25"


def test_period_uses_same_utc_boundaries_and_excludes_unconfirmed():
    records = [record(occurred_at="2026-12-18T12:00:00Z"),
               record(occurred_at="2026-12-18T11:59:59Z"),
               record(occurred_at="2026-12-25T13:00:00+01:00"),
               record(confirmed=False, occurred_at=None)]
    data = rows(build_financial_csv(records, None, "7d", now=NOW))
    assert data[0]["Заказы"] == "2" and data[0]["Выручка"] == "200.5"
    assert data[-1]["Статус"] == "Не подтверждено"


def test_unknown_adjustments_are_blank_and_store_expenses_never_distributed():
    data = rows(build_financial_csv([record(refunds=None)], ledger(), "all", now=NOW))
    assert data[0]["Прибыль после комиссий"] == "50.25"
    assert data[0]["Возвраты"] == data[0]["Прочие расходы"] == data[0]["Чистая прибыль"] == ""
    assert all(r["Чистая прибыль"] == "" for r in data)
    assert data[-1]["Общие расходы магазина"] == "7.25"
    assert data[-1]["Чистая прибыль магазина"] == ""


def test_currency_mismatch_never_combines_totals():
    data = rows(build_financial_csv([record()], ledger(currency="USD"), "all", now=NOW))
    assert data[0]["Валюта"] == "RUB" and data[-1]["Валюта"] == "USD"
    assert data[-1]["Общие расходы магазина"] == "7.25"
    assert data[-1]["Чистая прибыль магазина"] == ""
    assert "отличается" in data[-1]["Статус"]


@pytest.mark.parametrize("records,period", [
    ([record(), record(currency="USD")], "all"), ([record(cost=None)], "all"),
    ([record(occurred_at=None)], "7d"), ([record(occurred_at="2026-12-26T00:00:00Z")], "7d"),
    ([record()], "invalid"), ([record(product="x" * 129)], "all"),
    ([record(revenue="9" * 129)], "all"), ([{}] * 10001, "all"), ([None], "all"),
])
def test_unconfirmed_or_invalid_report_is_rejected(records, period):
    with pytest.raises(ValueError):
        build_financial_csv(records, None, period, now=NOW)


@pytest.mark.parametrize("label", ["=SUM(1;2)", "+cmd", "-2+3", "@SUM(1)", "  =1+1", "\t=1"])
def test_formula_labels_are_escaped_without_altering_numeric_losses(label):
    data = rows(build_financial_csv([record(product=label, revenue="1", cost="2", commission="0")],
                                    None, "all", now=NOW))
    group = next(r for r in data if r["Раздел"] == "Товары")
    assert group["Группа"].startswith("'") and group["Прибыль после комиссий"] == "-1"


def test_csv_quotes_separators_and_empty_report():
    text = build_financial_csv([record(product='Ключ; "игра"')], None, "all", now=NOW)
    assert next(r for r in rows(text) if r["Раздел"] == "Товары")["Группа"] == 'Ключ; "игра"'
    empty = rows(build_financial_csv([], None, "all", now=NOW))
    assert empty[0]["Заказы"] == "0" and empty[0]["Статус"] == "Нет подтверждённых заказов"
    assert empty[0]["Выручка"] == empty[0]["Чистая прибыль"] == ""
    assert empty[-1]["Общие расходы магазина"] == ""


def test_invalid_ledger_and_naive_time_are_explicit():
    data = rows(build_financial_csv([record()], ledger(complete=False), "all", now=NOW))
    assert data[-1]["Статус"] == "Нужна проверка"
    assert data[-1]["Общие расходы магазина"] == data[-1]["Чистая прибыль магазина"] == ""
    with pytest.raises(ValueError):
        build_financial_csv([record()], None, "all", now=NOW.replace(tzinfo=None))

def test_currency_exports_do_not_mix_or_allocate_store_expenses():
    records = [record(), record(currency="USD", revenue="20", cost="5", commission="1", refunds="0", expenses="0")]
    rub = rows(build_financial_csv(records, ledger(), "7d", now=NOW, currency="RUB"))
    usd = rows(build_financial_csv(records, ledger(), "7d", now=NOW, currency="USD"))
    assert rub[0]["Валюта"] == "RUB" and rub[0]["Выручка"] == "100.25"
    assert usd[0]["Валюта"] == "USD" and usd[0]["Выручка"] == "20"
    assert rub[-1]["Чистая прибыль магазина"] == usd[-1]["Чистая прибыль магазина"] == ""
    assert "нескольких валют" in rub[-1]["Статус"]
    assert all(r["Валюта"] == "USD" for r in usd if r["Раздел"] == "Товары")
    with pytest.raises(ValueError):
        build_financial_csv(records, ledger(), "7d", now=NOW)
    with pytest.raises(ValueError):
        build_financial_csv([*records, record(currency=None)], ledger(), "7d", now=NOW, currency="RUB")
