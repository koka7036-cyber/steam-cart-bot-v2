from decimal import Decimal

import pytest

from market_history import ЗаписьИсторииРынка, загрузить_историю, сохранить_снимок
from market_model import РыночноеПредложение, собрать_снимок_рынка


def entry(product="item", price="10", ts=100):
    snapshot = собрать_снимок_рынка(product, [РыночноеПредложение("FunPay", str(ts), product, price, "RUB")])
    return ЗаписьИсторииРынка(ts, snapshot)


def test_история_сохраняет_и_загружает_снимки(tmp_path):
    path = tmp_path / "history.json"
    сохранить_снимок(path, entry(price="10"))
    history = сохранить_снимок(path, entry(price="12", ts=200))
    loaded = загрузить_историю(path, "item")
    assert len(history.снимки) == 2
    assert loaded.последний.минимальная_цена == Decimal("12")
    assert loaded.изменение_за_период.изменение_минимальной_цены == Decimal("2")


def test_история_ограничивает_размер_и_не_смешивает_товары(tmp_path):
    path = tmp_path / "history.json"
    for i in range(3):
        сохранить_снимок(path, entry(price=i + 1, ts=i + 1), максимум=2)
    assert len(загрузить_историю(path, "item").снимки) == 2
    assert загрузить_историю(path, "other") is None


def test_повреждённая_история_останавливает_загрузку(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(ValueError, match="повреждена"):
        загрузить_историю(path, "item")
