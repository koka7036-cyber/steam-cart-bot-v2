from decimal import Decimal

from purchase_preview_text import build_purchase_preview, load_purchase_candidates


def candidate(**overrides):
    value = {
        "product_id": "cards-1", "quantity": 2, "max_price": "12", "sale_price": "20",
        "source": "local", "offer_id": "offer-1", "price": "10", "currency": "RUB", "available": 2,
        "seller": "seller-a", "rating": "4.9",
    }
    value.update(overrides)
    return value


def test_empty_candidates_are_fail_closed():
    text = build_purchase_preview([])
    assert "Нет явно сохранённых предложений" in text
    assert "не выполнялись" in text


def test_preview_renders_dry_run_without_execution():
    text = build_purchase_preview([candidate()])
    assert "dry_run" in text
    assert "покупка, оплата и импорт на склад не выполнялись" in text


def test_preview_rejects_invalid_candidates():
    import pytest
    with pytest.raises(ValueError):
        build_purchase_preview([candidate(price="not-a-price")])


def test_loader_accepts_only_list_of_objects(tmp_path):
    path = tmp_path / "candidates.json"
    path.write_text('[{"product_id": "x"}]', encoding="utf-8")
    assert load_purchase_candidates(path)[0]["product_id"] == "x"
    path.write_text('{}', encoding="utf-8")
    import pytest
    with pytest.raises(ValueError):
        load_purchase_candidates(path)
