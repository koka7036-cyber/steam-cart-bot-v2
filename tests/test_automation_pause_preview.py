from dataclasses import replace
from decimal import Decimal

import pytest

from automation_pause_preview import (
    critical_error_pause_reason,
    market_anomaly_pause_reason,
    purchase_budget_pause_reason,
    supplier_error_pause_reason,
)
from market_model import РыночноеПредложение
from purchase_budget import оценить_бюджет_закупки


def _estimate(budget):
    offer = РыночноеПредложение("source", "offer", "product", Decimal("10.50"), "RUB", 2)
    return оценить_бюджет_закупки(
        offer,
        идентификатор_товара="product",
        количество=2,
        бюджет=budget,
        валюта_бюджета="RUB",
    )


def test_pause_reason_uses_existing_budget_estimate():
    assert purchase_budget_pause_reason(_estimate(Decimal("20.99"))) == "purchase_budget_insufficient"
    assert purchase_budget_pause_reason(_estimate(Decimal("21.00"))) is None
    assert purchase_budget_pause_reason(_estimate(Decimal("22.00"))) is None


def test_pause_reason_fails_closed_for_unknown_and_rejects_invalid_input():
    assert purchase_budget_pause_reason(None) == "purchase_budget_unknown"
    with pytest.raises(ValueError):
        purchase_budget_pause_reason(False)
    with pytest.raises(ValueError):
        purchase_budget_pause_reason(replace(_estimate(Decimal("21")), бюджет_достаточен=None))


def test_supplier_error_pause_reason_reports_known_and_unknown_status():
    assert supplier_error_pause_reason(True) == "supplier_error"
    assert supplier_error_pause_reason(False) is None
    assert supplier_error_pause_reason(None) == "supplier_error_unknown"


@pytest.mark.parametrize("status", [0, 1, "", "error"])
def test_supplier_error_pause_reason_rejects_invalid_status(status):
    with pytest.raises(ValueError):
        supplier_error_pause_reason(status)


def test_critical_error_pause_reason_reports_known_and_unknown_status():
    assert critical_error_pause_reason(True) == "critical_error"
    assert critical_error_pause_reason(False) is None
    assert critical_error_pause_reason(None) == "critical_error_unknown"


@pytest.mark.parametrize("status", [0, 1, "", "error"])
def test_critical_error_pause_reason_rejects_invalid_status(status):
    with pytest.raises(ValueError):
        critical_error_pause_reason(status)


def test_market_anomaly_pause_reason_reports_known_and_unknown_status():
    assert market_anomaly_pause_reason(True) == "market_anomaly"
    assert market_anomaly_pause_reason(False) is None
    assert market_anomaly_pause_reason(None) == "market_anomaly_unknown"


@pytest.mark.parametrize("status", [0, 1, "", "anomaly"])
def test_market_anomaly_pause_reason_rejects_invalid_status(status):
    with pytest.raises(ValueError):
        market_anomaly_pause_reason(status)
