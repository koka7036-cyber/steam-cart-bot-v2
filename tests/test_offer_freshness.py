from datetime import datetime, timedelta, timezone, tzinfo
from decimal import Decimal

import pytest

from market_model import РыночноеПредложение
from offer_freshness import СвежестьПредложения, оценить_свежесть_предложения


def _предложение():
    return РыночноеПредложение("FunPay", "1", "product", Decimal("10"), "RUB")


@pytest.mark.parametrize(
    ("возраст", "состояние"),
    [
        (timedelta(0), СвежестьПредложения.В_ПРЕДЕЛЕ_ВОЗРАСТА),
        (timedelta(minutes=5), СвежестьПредложения.В_ПРЕДЕЛЕ_ВОЗРАСТА),
        (timedelta(minutes=5, microseconds=1), СвежестьПредложения.УСТАРЕЛО),
    ],
)
def test_граница_возраста(возраст, состояние):
    сейчас = datetime(2026, 1, 1, tzinfo=timezone.utc)
    предложение = _предложение()
    результат = оценить_свежесть_предложения(
        предложение, время_получения=сейчас - возраст, время_оценки=сейчас,
        максимальный_возраст=timedelta(minutes=5),
    )
    assert результат.предложение == предложение
    assert результат.возраст == возраст
    assert результат.состояние == состояние


def test_неизвестное_время_не_считается_свежим():
    результат = оценить_свежесть_предложения(
        _предложение(), время_получения=None,
        время_оценки=datetime(2026, 1, 1, tzinfo=timezone.utc),
        максимальный_возраст=timedelta(minutes=5),
    )
    assert результат.состояние == СвежестьПредложения.НЕИЗВЕСТНА
    assert результат.возраст is None


def test_переход_на_зимнее_время_учитывает_реальное_прошедшее_время():
    class СменныйПояс(tzinfo):
        def utcoffset(self, значение):
            return timedelta(hours=-5 if значение.fold else -4)

    пояс = СменныйПояс()
    получено = datetime(2026, 11, 1, 1, 30, tzinfo=пояс, fold=0)
    оценка = datetime(2026, 11, 1, 1, 30, tzinfo=пояс, fold=1)
    результат = оценить_свежесть_предложения(
        _предложение(), время_получения=получено, время_оценки=оценка,
        максимальный_возраст=timedelta(minutes=30),
    )
    assert результат.возраст == timedelta(hours=1)
    assert результат.состояние == СвежестьПредложения.УСТАРЕЛО


@pytest.mark.parametrize(
    "изменения",
    [
        {"время_получения": datetime(2026, 1, 1)},
        {"время_оценки": datetime(2026, 1, 1)},
        {"время_оценки": None},
        {"время_получения": datetime(2026, 1, 2, tzinfo=timezone.utc)},
        {"максимальный_возраст": timedelta(microseconds=-1)},
        {"максимальный_возраст": 300},
    ],
)
def test_некорректные_времена_и_порог_отклоняются(изменения):
    параметры = {
        "время_получения": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "время_оценки": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "максимальный_возраст": timedelta(minutes=5),
    }
    параметры.update(изменения)
    with pytest.raises(ValueError):
        оценить_свежесть_предложения(_предложение(), **параметры)
