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


def test_preview_discloses_configured_products_beyond_display_limit():
    products = [
        Product(f"p{index}", "cards", f"Card {index}", "local", "source", Decimal("10"), Decimal("20"), "RUB", 2, "trade", "low")
        for index in range(31)
    ]
    config = {
        "products": {
            "p30": {"minimum_quantity": 5, "target_quantity": 10, "maximum_quantity": 20}
        }
    }

    text = build_replenishment_preview(products, config)

    assert "Нет товаров с полными" not in text
    assert "Ещё 1 товаров с порогами не показаны" in text
    assert "лимит предпросмотра: 30" in text


def test_preview_rejects_invalid_limit():
    with pytest.raises(ValueError):
        build_replenishment_preview([], {"products": {}}, limit=0)


def test_preview_fails_closed_when_product_names_exceed_message_limit():
    oversized = Product("cards", "cards", "x" * 4000, "local", "source", 10, 20, "RUB", 2, "trade", "low")
    text = build_replenishment_preview(
        [oversized],
        {"products": {"cards": {"minimum_quantity": 5, "target_quantity": 10, "maximum_quantity": 20}}},
    )
    assert len(text) <= 3500
    assert "слишком велик" in text


def test_preview_redacts_registered_secret_from_product_name_and_id():
    from log_redaction import register_secret

    secret = "synthetic-stock-preview-secret"
    register_secret("test_replenishment_preview", secret)
    try:
        item = Product(secret, "cards", secret, "local", "source", 10, 20, "RUB", 2, "trade", "low")
        text = build_replenishment_preview(
            [item],
            {"products": {secret: {"minimum_quantity": 5, "target_quantity": 10, "maximum_quantity": 20}}},
        )
    finally:
        register_secret("test_replenishment_preview", "")

    assert secret not in text
    assert text.count("[REDACTED]") >= 2
