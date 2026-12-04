from decimal import Decimal

import pytest

from market_history import ЗаписьИсторииРынка, сохранить_снимок
from market_model import РыночноеПредложение, собрать_снимок_рынка
from pricing_dashboard import build_pricing_dashboard_snapshot
from product_model import Product


def _product(product_id="p1", *, sale="60", currency="RUB"):
    return Product(
        product_id, "cards", "Набор карточек", "local", "source",
        Decimal("50"), Decimal(sale), currency, 2, "trade", "low",
    )


def test_safe_preview_applies_sale_and_supplier_fees_and_target_margin():
    result = build_pricing_dashboard_snapshot(
        [_product()], "missing-market-history.json", mode="safe",
        margin=Decimal("0.20"), sale_fee=Decimal("0.10"),
        supplier_fee=Decimal("2"), max_change_percent=Decimal("100"),
    )

    item = result["товары"][0]
    assert item["цена_сейчас"] == "60"
    assert Decimal(item["минимальная_цена"]) == Decimal("52") / Decimal("0.70")
    assert Decimal(item["предложенная_цена"]) == Decimal("52") / Decimal("0.70")
    assert Decimal(item["прибыль_после_комиссии"]) >= Decimal(item["предложенная_цена"]) * Decimal("0.20")
    assert item["статус"] == "dry_run"


def test_competitive_preview_uses_saved_minimum_without_private_market_ids(tmp_path):
    history_path = tmp_path / "market.json"
    snapshot = собрать_снимок_рынка("p1", [
        РыночноеПредложение("FunPay", "private-offer-id", "p1", 75, "RUB", 3, "private-seller-id"),
    ])
    сохранить_снимок(history_path, ЗаписьИсторииРынка(200, snapshot))

    result = build_pricing_dashboard_snapshot(
        [_product()], history_path, mode="competitive", margin="0.20",
        sale_fee="0.10", supplier_fee="2", max_change_percent="100",
    )

    item = result["товары"][0]
    assert item["минимум_рынка"] == "75"
    assert item["предложенная_цена"] == "75"
    assert item["статус"] == "dry_run"
    assert "private-offer-id" not in str(result)
    assert "private-seller-id" not in str(result)


@pytest.mark.parametrize("mode", ["unknown", "aggressive"])
def test_pricing_preview_rejects_modes_outside_dashboard_contract(mode):
    with pytest.raises(ValueError):
        build_pricing_dashboard_snapshot(
            [_product()], "missing-market-history.json", mode=mode,
            margin="0.2", sale_fee="0.1", supplier_fee="0", max_change_percent="100",
        )


def test_competitive_preview_stops_without_a_same_currency_saved_offer(tmp_path):
    history_path = tmp_path / "market.json"
    snapshot = собрать_снимок_рынка("p1", [
        РыночноеПредложение("FunPay", "offer", "p1", 75, "USD"),
    ])
    сохранить_снимок(history_path, ЗаписьИсторииРынка(200, snapshot))

    result = build_pricing_dashboard_snapshot(
        [_product()], history_path, mode="competitive", margin="0.2",
        sale_fee="0.1", supplier_fee="0", max_change_percent="100",
    )

    item = result["товары"][0]
    assert item["предложенная_цена"] is None
    assert item["статус"] == "остановить"
    assert "валюты отличаются" in item["причина"]


def test_competitive_preview_stops_when_history_has_no_offers(tmp_path):
    result = build_pricing_dashboard_snapshot(
        [_product()], tmp_path / "missing.json", mode="competitive", margin="0.2",
        sale_fee="0.1", supplier_fee="0", max_change_percent="100",
    )

    item = result["товары"][0]
    assert item["минимум_рынка"] is None
    assert item["предложенная_цена"] is None
    assert item["статус"] == "остановить"
    assert item["причина"] == "нет сохранённого рыночного предложения"


def test_pricing_preview_validates_rates_even_when_catalog_is_empty():
    with pytest.raises(ValueError):
        build_pricing_dashboard_snapshot(
            [], "missing.json", mode="safe", margin="0.2", sale_fee="1", supplier_fee="0",
            max_change_percent="100",
        )
    with pytest.raises(ValueError):
        build_pricing_dashboard_snapshot(
            [], "missing.json", mode="safe", margin="0.8", sale_fee="0.2",
            supplier_fee="0", max_change_percent="100",
        )


def test_safe_preview_stops_when_price_change_exceeds_scenario_limit():
    result = build_pricing_dashboard_snapshot(
        [_product()], "missing.json", mode="safe", margin="0.2", sale_fee="0.1",
        supplier_fee="2", max_change_percent="10",
    )

    item = result["товары"][0]
    assert item["предложенная_цена"] is None
    assert item["статус"] == "остановить"
    assert item["причина"] == "Изменение превышает заданный предел."
