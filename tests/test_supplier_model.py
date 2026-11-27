from decimal import Decimal

from profit_model import РасходыТовара
from supplier_model import (
    КаталогПоставщика,
    КандидатПоставщика,
    ТоварПоставщика,
    СостояниеКаталога,
    объединить_каталоги,
    получить_каталог_безопасно,
    сравнить_поставщиков,
)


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

def test_read_only_каталог_нормализует_валюту_и_ищет_товар():
    item = ТоварПоставщика("api-a", "product-1", "Card set", "10.50", "rub", 3)
    catalog = КаталогПоставщика("api-a", (item,))
    assert catalog.каталог()[0].валюта == "RUB"
    assert catalog.найти("product-1") == (item,)
    assert catalog.найти("missing") == ()


def test_read_only_каталог_отклоняет_дубли():
    import pytest
    item = ТоварПоставщика("api-a", "product-1", "Card set", 10, "RUB", 1)
    with pytest.raises(ValueError):
        КаталогПоставщика("api-a", (item, item))


def test_объединение_каталогов_не_скрывает_дубли():
    import pytest
    first = ТоварПоставщика("a", "same", "A", 10, "RUB", 1)
    second = ТоварПоставщика("b", "same", "B", 11, "RUB", 1)
    assert len(объединить_каталоги([КаталогПоставщика("a", (first,)), КаталогПоставщика("b", (second,))])) == 2
    with pytest.raises(ValueError):
        объединить_каталоги([КаталогПоставщика("a", (first,)), КаталогПоставщика("a", (first,))])


def test_адаптер_возвращает_явную_ошибку_а_не_пустой_каталог():
    class Broken:
        def каталог(self):
            raise TimeoutError("supplier timeout")

    result = получить_каталог_безопасно(Broken())
    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert "TimeoutError" in result.ошибка
