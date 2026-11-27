from decimal import Decimal

from market_history import ЗаписьИсторииРынка, сохранить_снимок
from market_model import РыночноеПредложение, собрать_снимок_рынка
from market_preview import build_market_preview
from product_model import Product


def product():
    return Product("cards", "cards", "Steam Cards", "local", "source", Decimal("10"), Decimal("20"), "RUB", 2, "trade", "low")


def entry(price, timestamp, offer_id):
    snapshot = собрать_снимок_рынка("cards", [РыночноеПредложение("FunPay", offer_id, "cards", price, "RUB", 2)])
    return ЗаписьИсторииРынка(timestamp, snapshot)


def test_preview_renders_saved_market_history(tmp_path):
    path = tmp_path / "market.json"
    сохранить_снимок(path, entry("10", 100, "old"))
    сохранить_снимок(path, entry("12", 200, "new"))
    text = build_market_preview([product()], path)
    assert "минимум 12 RUB" in text
    assert "направление: вверх" in text
    assert "сетевой сканер" in text


def test_preview_reports_missing_history(tmp_path):
    text = build_market_preview([product()], tmp_path / "missing.json")
    assert "снимков рынка" in text