from decimal import Decimal

from profit_model import РасходыТовара
from supplier_model import КандидатПоставщика, сравнить_поставщиков


def candidate(name, price, available=10, speed="1", success="1", returns="0", risk="0"):
    return КандидатПоставщика(name, Decimal(price), available, Decimal(speed), Decimal(success), Decimal(returns), Decimal(risk))


def test_сравнение_исключает_недоступного_поставщика_и_помечает_доминируемого():
    candidates = [candidate("cheap", "10", speed="2"), candidate("fast", "12", speed="1"), candidate("none", "1", available=0)]
    result = сравнить_поставщиков(candidates, РасходыТовара(0), Decimal(20), 1)
    assert [x.кандидат.имя for x in result] == ["cheap", "fast"]
    assert all(not x.доминируется for x in result)


def test_явно_худший_поставщик_помечается_доминируемым():
    candidates = [candidate("better", "10", speed="1"), candidate("worse", "12", speed="2")]
    result = сравнить_поставщиков(candidates, РасходыТовара(0), Decimal(20), 1)
    assert result[0].доминируется is False
    assert result[1].доминируется is True


def test_сравнение_считает_прибыль_по_фактической_цене_поставщика():
    result = сравнить_поставщиков([candidate("seller", "10")], РасходыТовара(0), Decimal(20), 2)
    assert result[0].себестоимость == Decimal(20)
    assert result[0].прибыль == Decimal(20)
