from decimal import Decimal

import pytest

from catalog_wizard import CatalogWizardDraft


def complete_values():
    return ["id-1", "digital", "Name", "local", "source-1", "5", "9", "rub", "2", "manual", "low"]


def test_wizard_builds_product_with_validation():
    draft = CatalogWizardDraft()
    product = None
    for value in complete_values():
        prompt, product = draft.advance(value)
    assert product is not None
    assert product.currency == "RUB"
    assert product.purchase_price == Decimal("5")
    assert product.quantity == 2


def test_wizard_rejects_invalid_numeric_field_without_advancing():
    draft = CatalogWizardDraft()
    for value in complete_values()[:5]:
        draft.advance(value)
    with pytest.raises(ValueError):
        draft.advance("not-a-price")
    assert draft.stage == 5


@pytest.mark.parametrize(
    "value",
    ("1e1001", "1e-1001", "12345678901234567890123456789"),
)
def test_wizard_rejects_prices_outside_product_monetary_range_without_advancing(value):
    draft = CatalogWizardDraft()
    for previous in complete_values()[:5]:
        draft.advance(previous)

    with pytest.raises(ValueError, match="корректное неотрицательное число"):
        draft.advance(value)

    assert draft.stage == 5
    assert "purchase_price" not in draft.values


def test_wizard_rejects_empty_field():
    with pytest.raises(ValueError):
        CatalogWizardDraft().advance("   ")
