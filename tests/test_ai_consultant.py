from decimal import Decimal

from ai_consultant import проанализировать
from market_model import РыночноеПредложение, собрать_снимок_рынка
from system_status import КомпонентСостояния, Состояние, собрать_снимок


def status(state=Состояние.ОК):
    error = "offline" if state == Состояние.ОШИБКА else ""
    return собрать_снимок([КомпонентСостояния("FunPay", state, ошибка=error)])


def test_consultant_does_not_invent_market_data():
    result = проанализировать(status())
    assert result.достаточно_данных is False
    assert result.только_рекомендации is True
    assert any("Недостаточно данных" in item.текст for item in result.рекомендации)


def test_consultant_compares_known_price_without_changing_it():
    market = собрать_снимок_рынка("card", [РыночноеПредложение("fp", "1", "card", Decimal("100"), "rub")])
    result = проанализировать(status(), market, собственная_цена=Decimal("120"), собственная_валюта="RUB")
    assert result.достаточно_данных is True
    assert any("выше минимальной" in item.текст for item in result.рекомендации)


def test_consultant_does_not_compare_prices_without_matching_currency():
    market = собрать_снимок_рынка("card", [РыночноеПредложение("fp", "1", "card", 100, "USD")])

    result = проанализировать(status(), market, собственная_цена=120, собственная_валюта="RUB")

    assert not any("выше минимальной" in item.текст or "ниже минимальной" in item.текст for item in result.рекомендации)
    assert any("валюта собственной цены" in item.текст for item in result.рекомендации)


def test_consultant_requires_currency_before_price_comparison():
    market = собрать_снимок_рынка("card", [РыночноеПредложение("fp", "1", "card", 100, "RUB")])

    result = проанализировать(status(), market, собственная_цена=120)

    assert any("валюта собственной цены" in item.текст for item in result.рекомендации)


def test_consultant_rejects_non_finite_own_price():
    import pytest

    market = собрать_снимок_рынка("card", [РыночноеПредложение("fp", "1", "card", 100, "RUB")])
    with pytest.raises(ValueError, match="конечным неотрицательным числом"):
        проанализировать(status(), market, собственная_цена="Infinity", собственная_валюта="RUB")


def test_error_status_has_highest_priority():
    result = проанализировать(status(Состояние.ОШИБКА))
    assert result.рекомендации[0].приоритет == 100
