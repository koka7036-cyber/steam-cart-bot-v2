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


def test_кандидат_нормализует_числа_и_отклоняет_bool_количество():
    item = КандидатПоставщика("seller", "10.5", 2, "1.0", "0.9", "0.1", "0.2")
    assert item.цена_единицы == Decimal("10.5")
    assert item.успешность == Decimal("0.9")
    import pytest
    with pytest.raises(ValueError):
        КандидатПоставщика("seller", 10, True, 1, 1, 0, 0)


def test_сравнение_запрещает_дублирование_закупочной_цены():
    import pytest
    with pytest.raises(ValueError):
        сравнить_поставщиков([candidate("seller", "10")], РасходыТовара(1), Decimal(20), 1)
