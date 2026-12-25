"""Проверки сведений о товаре и ответов покупателю."""
from dataclasses import replace
from decimal import Decimal
import json

import pytest

from product_catalog import catalog_record, load_catalog, save_catalog
from product_faq import preview_product_faq
from product_model import BuyerDetails, Product


def product(details=None):
    return Product(
        "p1", "keys", "Test", "local", "source-1",
        Decimal("10"), Decimal("20"), "RUB", 2, "manual", "low",
        buyer_details=details,
    )


def test_legacy_record_and_empty_details_keep_original_catalog_shape(tmp_path):
    original = product()
    expected = {
        "product_id": "p1", "category": "keys", "name": "Test",
        "source": "local", "source_product_id": "source-1",
        "purchase_price": "10", "sale_price": "20", "currency": "RUB",
        "quantity": 2, "delivery_method": "manual", "risk_level": "low",
        "funpay_lot_id": None, "funpay_sets_per_item": None,
        "playerok_item_id": None, "playerok_sets_per_item": None,
    }
    assert catalog_record(original) == expected
    assert catalog_record(product(BuyerDetails(description_ru="  "))) == expected
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps([expected]), encoding="utf-8")
    assert load_catalog(path) == (original,)


def test_details_roundtrip_and_replacement_preserve_fields(tmp_path):
    details = BuyerDetails(description_ru="  Описание  ", activation_en="First\r\nSecond",
                           warranty_ru="7 дней", region_en="EU")
    assert details.description_ru == "Описание"
    assert details.activation_en == "First\nSecond"
    item = product(details)
    path = tmp_path / "catalog.json"
    save_catalog(path, (item,))
    assert load_catalog(path) == (item,)
    assert Product(**catalog_record(item)) == item
    assert replace(item, quantity=1).buyer_details == details


@pytest.mark.parametrize("value", [3, True, [], {}, "x" * 2001, "bad\x00", "bad\u202e", "bad\ud800", "bad\t"])
def test_details_reject_invalid_values(value):
    with pytest.raises(ValueError):
        BuyerDetails(description_ru=value)


def test_details_reject_unknown_fields_and_invalid_container(tmp_path):
    for value in ({"unknown": "x"}, [], "text", 7):
        with pytest.raises(ValueError):
            product(value)
    record = catalog_record(product())
    record["buyer_details"] = {"description_ru": 42}
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps([record]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(path)


@pytest.mark.parametrize(("question", "language", "expected"), [
    ("Описание товара?", "ru", "Описание товара: Полное издание"),
    ("How do I activate it?", "en", "Activation instructions: Use the client"),
    ("Какая гарантия?", "ru", "Условия гарантии: 7 дней"),
    ("Which regions are supported?", "en", "Region restrictions: EU only"),
])
def test_exact_questions_use_only_requested_language(question, language, expected):
    item = product(BuyerDetails(description_ru="Полное издание", activation_en="Use the client",
                                warranty_ru="7 дней", region_en="EU only"))
    answer = preview_product_faq(item, question, language)
    assert answer.answer == expected
    assert not answer.handoff_required
    assert answer.reason == "catalog_buyer_details"


def test_no_cross_language_fallback():
    item = product(BuyerDetails(warranty_ru="7 дней"))
    answer = preview_product_faq(item, "What is the warranty?", "en")
    assert answer.answer is None and answer.handoff_required


@pytest.mark.parametrize("question", [
    "Какая гарантия и сколько стоит товар?",
    "Как активировать товар и есть ли скидка?",
    "Какие региональные ограничения? Работает в России?",
    "Is there a warranty and what is the price?",
    "How do I activate it in Russia?",
    "What is the price with warranty?",
])
def test_compound_or_specific_questions_require_operator(question):
    item = product(BuyerDetails(warranty_ru="7 дней", activation_en="Use the client", region_ru="ЕС"))
    result = preview_product_faq(item, question)
    assert result.answer is None and result.handoff_required
