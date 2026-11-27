from decimal import Decimal

import pytest

from product_model import Product
from replenishment_preview import build_replenishment_preview


def product(product_id="cards", quantity=2):
    return Product(product_id, "cards", "Steam Cards", "local", "source", Decimal("10"), Decimal("20"), "RUB", quantity, "trade", "low")


def test_preview_reports_dry_run_replenishment():
    text = build_replenishment_preview(
        [product()],
        {"products": {"cards": {"minimum_quantity": 5, "target_quantity": 10, "maximum_quantity": 20}}},
    )
    assert "dry_run" in text
    assert "<code>cards</code>" in text
    assert "количество: 8" in text
    assert "заказ, оплата" in text


def test_preview_reports_no_replenishment_when_stock_is_above_minimum():
    text = build_replenishment_preview(
        [product(quantity=6)],
        {"products": {"cards": {"minimum_quantity": 5, "target_quantity": 10, "maximum_quantity": 20}}},
    )
    assert "не_требуется" in text
    assert "количество: 0" in text


def test_preview_does_not_invent_missing_thresholds():
    text = build_replenishment_preview([product()], {"products": {}})
    assert "Нет товаров" in text


def test_preview_rejects_invalid_limit():
    with pytest.raises(ValueError):
        build_replenishment_preview([], {"products": {}}, limit=0)