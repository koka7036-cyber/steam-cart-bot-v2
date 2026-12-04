from decimal import Decimal

import pytest

from purchase_preview_text import (
    MAX_PURCHASE_CANDIDATE_BYTES,
    MAX_PURCHASE_CANDIDATES,
    build_purchase_preview,
    load_purchase_candidates,
)


def candidate(**overrides):
    value = {
        "product_id": "cards-1", "quantity": 2, "max_price": "12", "sale_price": "20",
        "sale_currency": "RUB", "source": "local", "offer_id": "offer-1", "price": "10", "currency": "RUB", "available": 2,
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
    assert "Валюта: <b>RUB</b>" in text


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


@pytest.mark.parametrize(
    "contents",
    (
        b'[{"product_id":"x","product_id":"y"}]',
        b'[{"product_id":"x","metadata":{"seller":"a","seller":"b"}}]',
    ),
)
def test_loader_rejects_duplicate_candidate_keys_without_rewrite(tmp_path, contents):
    path = tmp_path / "candidates.json"
    path.write_bytes(contents)

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_purchase_candidates(path)

    assert path.read_bytes() == contents


def test_loader_bounds_file_size_and_candidate_count(tmp_path):
    path = tmp_path / "candidates.json"
    path.write_bytes(b" " * (MAX_PURCHASE_CANDIDATE_BYTES + 1))
    with pytest.raises(ValueError, match="supported size"):
        load_purchase_candidates(path)

    path.write_text("[" + ",".join("{}" for _ in range(MAX_PURCHASE_CANDIDATES + 1)) + "]", encoding="utf-8")
    with pytest.raises(ValueError, match="candidate count"):
        load_purchase_candidates(path)


def test_direct_purchase_preview_bounds_candidate_count():
    text = build_purchase_preview([candidate()] * (MAX_PURCHASE_CANDIDATES + 1))
    assert "безопасный лимит" in text


def test_purchase_preview_rejects_fractional_or_boolean_quantities():
    import pytest
    for value in (True, 1.5):
        with pytest.raises(ValueError, match="invalid"):
            build_purchase_preview([candidate(quantity=value)])
    with pytest.raises(ValueError, match="invalid"):
        build_purchase_preview([candidate(available=True)])


def test_purchase_preview_rejects_mixed_products_and_row_settings():
    import pytest
    other = candidate(offer_id="offer-2", product_id="different-product")
    with pytest.raises(ValueError, match="invalid"):
        build_purchase_preview([candidate(), other])


def test_purchase_preview_rejects_duplicate_source_offer_pair():
    import pytest

    duplicate = candidate()
    duplicate["available"] = 5
    with pytest.raises(ValueError, match="invalid"):
        build_purchase_preview([candidate(), duplicate])


def test_purchase_preview_requires_real_source_and_offer_ids():
    import pytest

    for field, value in (("source", None), ("offer_id", None), ("source", " "), ("offer_id", "")):
        with pytest.raises(ValueError, match="invalid"):
            build_purchase_preview([candidate(**{field: value})])
    other = candidate(offer_id="offer-2", quantity=3)
    with pytest.raises(ValueError, match="invalid"):
        build_purchase_preview([candidate(), other])


def test_purchase_preview_does_not_infer_sale_currency_from_first_offer():
    import pytest
    value = candidate()
    del value["sale_currency"]
    with pytest.raises(ValueError, match="invalid"):
        build_purchase_preview([value])


def test_purchase_preview_redacts_registered_secret_after_currency_normalization():
    from log_redaction import register_secret

    secret = "Synthetic-Purchase-Private-Value"
    register_secret("test_purchase_preview_private_value", secret)
    try:
        text = build_purchase_preview([
            candidate(
                product_id=secret,
                sale_currency=secret.lower(),
                currency=secret.lower(),
            )
        ])
    finally:
        register_secret("test_purchase_preview_private_value", "")

    assert secret not in text
    assert secret.upper() not in text
    assert "[REDACTED]" in text
