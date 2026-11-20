from decimal import Decimal, localcontext

import pytest

from market_model import РыночноеПредложение
from purchase_budget import оценить_бюджет_закупки


def _offer(**changes):
    values = {
        "источник": "FunPay",
        "идентификатор_предложения": "123",
        "идентификатор_товара": "product-1",
        "цена": Decimal("12.35"),
        "валюта": "RUB",
        "количество": 5,
    }
    values.update(changes)
    return РыночноеПредложение(**values)


def _estimate(offer=None, **changes):
    values = {
        "идентификатор_товара": "product-1",
        "количество": 3,
        "бюджет": Decimal("37.05"),
        "валюта_бюджета": "rub",
    }
    values.update(changes)
    return оценить_бюджет_закупки(offer or _offer(), **values)


def test_budget_estimate_uses_explicit_offer_and_exact_boundary():
    result = _estimate()
    assert result.идентификатор_товара == "product-1"
    assert result.идентификатор_предложения == "123"
    assert result.количество == 3
    assert result.валюта == "RUB"
    assert result.стоимость == Decimal("37.05")
    assert result.остаток_бюджета == Decimal("0")
    assert result.бюджет_достаточен is True


def test_insufficient_budget_is_explicit():
    result = _estimate(бюджет=Decimal("37.04"))
    assert result.остаток_бюджета == Decimal("-0.01")
    assert result.бюджет_достаточен is False


def test_decimal_precision_is_independent_of_caller_context():
    with localcontext() as context:
        context.prec = 3
        result = _estimate()
    assert result.стоимость == Decimal("37.05")
    assert result.бюджет_достаточен is True


@pytest.mark.parametrize(
    "changes",
    [
        {"идентификатор_товара": "different"},
        {"идентификатор_товара": ""},
        {"количество": 0},
        {"количество": True},
        {"количество": 6},
        {"бюджет": Decimal("-1")},
        {"бюджет": Decimal("NaN")},
        {"бюджет": Decimal("Infinity")},
        {"бюджет": 37.05},
        {"валюта_бюджета": "USD"},
        {"валюта_бюджета": ""},
    ],
)
def test_invalid_or_incompatible_inputs_are_rejected(changes):
    with pytest.raises(ValueError):
        _estimate(**changes)


def test_non_finite_offer_price_is_rejected():
    with pytest.raises(ValueError, match="Цена"):
        _estimate(_offer(цена=Decimal("Infinity")))
