from dataclasses import replace
from decimal import Decimal

import pytest

from market_model import РыночноеПредложение
from purchase_preview import ДанныеПродавца, ПараметрыПрибыли, оценить_кандидата
from purchase_seller_filter import ФильтрПродавцов
from risk_control import РешениеРиска


def _arguments():
    return {
        "предложение": РыночноеПредложение("FunPay", "123", "product", Decimal("10"), "RUB", 3),
        "идентификатор_товара": "product",
        "количество": 2,
        "бюджет": Decimal("20"),
        "валюта_бюджета": "RUB",
        "данные_продавца": ДанныеПродавца("FunPay", "123", "seller", Decimal("4.5")),
        "фильтр_продавцов": ФильтрПродавцов(frozenset({"seller"}), frozenset(), Decimal("4.5")),
        "параметры_прибыли": ПараметрыПрибыли(
            Decimal("15"), "RUB", Decimal("1"), Decimal("1"), Decimal("1"),
            Decimal("0.1"), Decimal("0"), Decimal("0.01"), Decimal("1.5"),
        ),
        "оператор_авторизован": True,
        "состояние_известно": True,
    }


def test_preview_combines_budget_seller_profit_and_dry_run_risk():
    result = оценить_кандидата(**_arguments())
    assert result.бюджет.стоимость == Decimal("20")
    assert result.бюджет.бюджет_достаточен
    assert result.продавец.соответствует
    assert result.прибыль.profit == Decimal("1.5")
    assert result.риск_пробного_запуска.решение is РешениеРиска.РАЗРЕШИТЬ
    assert result.риск_пробного_запуска.причина == "пробный_запуск"


@pytest.mark.parametrize("failure", ["budget", "seller", "rating", "profit", "state", "operator"])
def test_preview_stops_if_any_required_check_fails(failure):
    args = _arguments()
    if failure == "budget":
        args["бюджет"] = Decimal("19.99")
    elif failure == "seller":
        args["фильтр_продавцов"] = ФильтрПродавцов(frozenset(), frozenset(), Decimal("4"))
    elif failure == "rating":
        args["данные_продавца"] = replace(args["данные_продавца"], рейтинг=None)
    elif failure == "profit":
        args["параметры_прибыли"] = replace(args["параметры_прибыли"], минимальная_прибыль=Decimal("1.51"))
    elif failure == "state":
        args["состояние_известно"] = False
    else:
        args["оператор_авторизован"] = False

    result = оценить_кандидата(**args)
    assert result.риск_пробного_запуска.решение is РешениеРиска.ОСТАНОВИТЬ


@pytest.mark.parametrize("field,value", [("источник", "other"), ("идентификатор_предложения", "456")])
def test_seller_must_be_explicitly_bound_to_the_same_offer(field, value):
    args = _arguments()
    args["данные_продавца"] = replace(args["данные_продавца"], **{field: value})
    with pytest.raises(ValueError, match="другому предложению"):
        оценить_кандидата(**args)


@pytest.mark.parametrize(
    "changes",
    [
        {"идентификатор_товара": "different"},
        {"валюта_бюджета": "USD"},
        {"количество": 4},
        {"состояние_известно": "yes"},
    ],
)
def test_invalid_or_incompatible_candidate_is_rejected(changes):
    args = _arguments()
    args.update(changes)
    with pytest.raises(ValueError):
        оценить_кандидата(**args)


def test_minimum_profit_must_be_explicit_and_finite():
    args = _arguments()
    args["параметры_прибыли"] = replace(args["параметры_прибыли"], минимальная_прибыль=Decimal("NaN"))
    with pytest.raises(ValueError, match="Минимальная прибыль"):
        оценить_кандидата(**args)
