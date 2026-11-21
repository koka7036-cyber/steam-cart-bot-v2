from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from market_model import РыночноеПредложение
from purchase_preview import ДанныеПродавца
from supplier_delivery_preview import СостояниеСрокаПоставки, оценить_срок_поставки


def _предложение():
    return РыночноеПредложение("FunPay", "123", "product", Decimal("10"), "RUB")


def _продавец():
    return ДанныеПродавца("FunPay", "123", "seller", None)


@pytest.mark.parametrize(
    ("срок", "состояние"),
    [
        (timedelta(0), СостояниеСрокаПоставки.В_ПРЕДЕЛЕ),
        (timedelta(hours=1), СостояниеСрокаПоставки.В_ПРЕДЕЛЕ),
        (timedelta(hours=1, microseconds=1), СостояниеСрокаПоставки.ПРЕВЫШЕН),
        (None, СостояниеСрокаПоставки.НЕИЗВЕСТЕН),
    ],
)
def test_срок_и_неизвестные_данные(срок, состояние):
    предложение = _предложение()
    результат = оценить_срок_поставки(
        предложение, _продавец(), заявленный_срок=срок, максимальный_срок=timedelta(hours=1)
    )
    assert результат.предложение == предложение
    assert результат.идентификатор_продавца == "seller"
    assert результат.заявленный_срок == срок
    assert результат.состояние is состояние


@pytest.mark.parametrize(
    "изменения",
    [
        {"источник": "other"},
        {"идентификатор_предложения": "other"},
        {"идентификатор_продавца": ""},
        {"идентификатор_продавца": " seller"},
    ],
)
def test_несопоставимого_продавца_нельзя_оценить(изменения):
    продавец = replace(_продавец(), **изменения)
    with pytest.raises(ValueError):
        оценить_срок_поставки(
            _предложение(), продавец, заявленный_срок=timedelta(0), максимальный_срок=timedelta(0)
        )


@pytest.mark.parametrize(
    ("срок", "максимум"),
    [
        (timedelta(seconds=-1), timedelta(0)),
        (timedelta(0), timedelta(seconds=-1)),
        (10, timedelta(0)),
        (None, None),
    ],
)
def test_некорректные_значения_отклоняются(срок, максимум):
    with pytest.raises(ValueError):
        оценить_срок_поставки(
            _предложение(), _продавец(), заявленный_срок=срок, максимальный_срок=максимум
        )
