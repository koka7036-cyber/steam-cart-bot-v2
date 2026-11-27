from decimal import Decimal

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
