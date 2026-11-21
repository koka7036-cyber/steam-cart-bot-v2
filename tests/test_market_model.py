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


def test_минимальная_цена_отклоняет_разные_валюты():
    снимок = собрать_снимок_рынка("product", [
        РыночноеПредложение("FunPay", "1", "product", Decimal("10"), "USD"),
        РыночноеПредложение("FunPay", "2", "product", Decimal("100"), "RUB"),
    ])

    with pytest.raises(ValueError, match="валют"):
        _ = снимок.минимальная_цена


def test_минимальная_цена_учитывает_регистр_и_пробелы_валюты():
    снимок = собрать_снимок_рынка("product", [
        РыночноеПредложение("FunPay", "1", "product", Decimal("10"), "rub"),
        РыночноеПредложение("FunPay", "2", "product", Decimal("5"), " RUB "),
    ])

    assert снимок.минимальная_цена == Decimal("5")
    assert собрать_снимок_рынка("product", []).минимальная_цена is None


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
