from decimal import Decimal

import pytest

from product_model import Product
from storefront_preview import build_product_detail, build_storefront_preview


def product(quantity=2):
    return Product("id-1", "digital", "Test <item>", "local", "source-1", Decimal("5"), Decimal("9"), "RUB", quantity, "manual", "low")


def test_empty_storefront_is_safe():
    text = build_storefront_preview([])
    assert "доступных товаров нет" in text
    assert "оплата и выдача" not in text


def test_storefront_shows_public_fields_only():
    text = build_storefront_preview([product()])
    assert "Test &lt;item&gt;" in text
    assert "9 RUB" in text
    assert "5" not in text
    assert "реальный склад отдельно не подтверждается" in text


def test_out_of_stock_is_explicit():
    assert "по локальной записи временно нет" in build_storefront_preview([product(0)])


def test_search_filters_by_name_or_category():
    assert "Test &lt;item&gt;" in build_storefront_preview([product()], query="test")
    assert "ничего не найдено" in build_storefront_preview([product()], query="missing")


def test_product_detail_hides_purchase_cost_and_source():
    text = build_product_detail(product())
    assert "Test &lt;item&gt;" in text
    assert "9 RUB" in text
    assert "5" not in text
    assert "local" not in text
    assert "Реальный склад отдельно не подтверждается" in text


def test_public_storefront_redacts_registered_secrets_from_product_and_query():
    from log_redaction import register_secret

    secret = "Synthetic-Storefront-Private-Value"
    register_secret("test_storefront_private_value", secret)
    try:
        item = Product(
            "safe-id", secret, secret, "local", "source-1", Decimal("5"),
            Decimal("9"), "RUB", 1, secret, "low",
        )
        outputs = (
            build_product_detail(item),
            build_storefront_preview([item]),
            build_storefront_preview([], query=secret),
        )
    finally:
        register_secret("test_storefront_private_value", "")

    assert all(secret not in output for output in outputs)
    assert all("[REDACTED]" in output for output in outputs)


def test_storefront_buttons_redact_labels_and_omit_secret_product_ids():
    import os

    os.environ.setdefault("TG_TOKEN", "123456:TEST")
    import bot
    from log_redaction import register_secret

    secret = "Synthetic-Storefront-Private-Value"
    register_secret("test_storefront_callback_value", secret)
    try:
        hidden = Product(
            secret, "digital", "Hidden", "local", "source-1", Decimal("5"),
            Decimal("9"), "RUB", 1, "manual", "low",
        )
        visible = Product(
            "safe-id", "digital", secret, "local", "source-1", Decimal("5"),
            Decimal("9"), "RUB", 1, "manual", "low",
        )
        markup = bot._storefront_inline_markup([hidden, visible])
    finally:
        register_secret("test_storefront_callback_value", "")

    buttons = [button for row in markup.keyboard for button in row]
    assert len(buttons) == 1
    assert buttons[0].callback_data == "shop:safe-id"
    assert secret not in buttons[0].text


def test_public_previews_fail_closed_when_product_fields_are_oversized():
    oversized = Product("id-1", "digital", "x" * 4000, "local", "source-1", 5, 9, "RUB", 2, "manual", "low")
    for text in (build_product_detail(oversized), build_storefront_preview([oversized])):
        assert len(text) <= 3500
        assert "слишком велик" in text


def test_storefront_search_fails_closed_when_query_echo_is_oversized():
    text = build_storefront_preview([], query="x" * 4000)
    assert len(text) <= 3500
    assert "слишком велик" in text


@pytest.mark.parametrize("limit", [True, 1.5, 0, -1])
def test_storefront_rejects_non_positive_integer_limits(limit):
    with pytest.raises(ValueError, match="limit must be a positive integer"):
        build_storefront_preview([product()], limit=limit)


@pytest.mark.parametrize("query", [1, True, object()])
def test_storefront_rejects_non_string_queries(query):
    with pytest.raises(ValueError, match="query must be a string or None"):
        build_storefront_preview([product()], query=query)
