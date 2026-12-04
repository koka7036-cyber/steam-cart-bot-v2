from decimal import Decimal
import pytest
from demand_model import проанализировать_спрос

NOW = 30 * 86400.0


def event(days_ago, quantity, confirmed=True):
    return {"timestamp": NOW - days_ago * 86400, "quantity": quantity, "confirmed": confirmed}


def test_спрос_считает_только_подтверждённые_события():
    result = проанализировать_спрос([event(1, 2), event(2, 3, False), event(3, 1)], NOW, 7, 7)
    assert result.текущий.подтверждённые_продажи == 2
    assert result.текущий.проданное_количество == 3
    assert result.прогноз_на_период == 3
    assert result.статус == "есть_данные"


def test_спрос_сравнивает_скорость_с_предыдущим_периодом():
    events = [event(1, 4), event(8, 2)]
    result = проанализировать_спрос(events, NOW, 7, 7)
    assert result.изменение_скорости_процентов == Decimal("100")


def test_спрос_возвращает_нет_данных_без_подтверждённых_продаж():
    result = проанализировать_спрос([event(1, 2, False), {"bad": True}], NOW)
    assert result.статус == "нет_подтверждённых_данных"
    assert result.прогноз_на_период is None


def test_спрос_отбрасывает_некорректное_количество_и_период():
    result = проанализировать_спрос([event(1, "bad"), event(2, 0)], NOW)
    assert result.текущий.проданное_количество == 0
    with pytest.raises(ValueError):
        проанализировать_спрос([], NOW, 0)
