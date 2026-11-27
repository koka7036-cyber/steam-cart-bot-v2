"""Точечные тесты минимальной модели рыночного снимка."""

from decimal import Decimal

import pytest

from market_model import РыночноеПредложение, собрать_снимок_рынка


def test_снимок_рынка_считает_количество_и_минимальную_цену():
    предложения = [
        РыночноеПредложение("FunPay", "lot-1", "steam-card-1", Decimal("400"), "RUB"),
        РыночноеПредложение("FunPay", "lot-2", "steam-card-1", Decimal("350"), "RUB"),
    ]

    снимок = собрать_снимок_рынка("steam-card-1", предложения)

    assert снимок.количество_предложений == 2
    assert снимок.минимальная_цена == Decimal("350")


def test_снимок_рынка_не_смешивает_разные_товары():
    предложения = [
        РыночноеПредложение("FunPay", "lot-1", "steam-card-1", Decimal("400"), "RUB"),
        РыночноеПредложение("FunPay", "lot-2", "steam-card-2", Decimal("350"), "RUB"),
    ]

    with pytest.raises(ValueError, match="только один товар"):
        собрать_снимок_рынка("steam-card-1", предложения)


def test_предложение_отбрасывает_некорректную_цену():
    with pytest.raises(ValueError, match="не может быть отрицательной"):
        РыночноеПредложение(
            "FunPay", "lot-1", "steam-card-1", Decimal("-1"), "RUB"
        )


def test_предложение_нормализует_цену_и_валюту():
    предложение = РыночноеПредложение("FunPay", "lot", "item", "10.50", "rub")
    assert предложение.цена == Decimal("10.50")
    assert предложение.валюта == "RUB"


def test_предложение_отбрасывает_некорректное_количество_и_рейтинг():
    with pytest.raises(ValueError):
        РыночноеПредложение("FunPay", "lot", "item", 1, "RUB", True)
    with pytest.raises(ValueError):
        РыночноеПредложение("FunPay", "lot", "item", 1, "RUB", 1, "seller", "not-a-rating")
