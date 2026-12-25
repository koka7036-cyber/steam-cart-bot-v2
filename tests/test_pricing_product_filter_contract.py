"""Контракт точного фильтра товара в расчёте цен."""
from decimal import Decimal
from urllib.parse import urlencode

import pytest

from services.platform_pricing_http import parse_product_filter, parse_query

PARAMS = {"mode": "safe", "margin": "0.2", "supplier_fee": "0", "max_change": "100",
          "funpay_fee": "0.1", "playerok_fee": "0.2", "limit": "10"}
QUERY = urlencode(PARAMS)


def test_optional_filter_preserves_existing_query_contract():
    expected = (10, "safe", Decimal("0.2"), {"FunPay": Decimal("0.1"), "Playerok": Decimal("0.2")},
                Decimal("0"), Decimal("100"))
    assert parse_query(QUERY) == expected
    assert parse_product_filter(QUERY) is None
    filtered = urlencode({**PARAMS, "product_id": "Ключ/商品 №1 + 20%"})
    assert parse_query(filtered) == expected
    assert parse_product_filter(filtered) == "Ключ/商品 №1 + 20%"


def test_long_unicode_id_is_preserved_exactly():
    identity = "😀" * 128
    query = urlencode({**PARAMS, "product_id": identity})
    assert len(query) < 2048
    assert parse_product_filter(query) == identity


@pytest.mark.parametrize("identity", [
    "", " ", " padded", "padded ", "a\nb", "a\x00b", "a\x7fb", "a\u202eb",
    "a\u2028b", "a\u2029b", "x" * 129, "[REDACTED]", "api_key=abc", "password:abc",
])
def test_rejects_unsafe_product_ids(identity):
    query = urlencode({**PARAMS, "product_id": identity})
    for parser in (parse_query, parse_product_filter):
        with pytest.raises(ValueError):
            parser(query)


def test_rejects_known_secret(monkeypatch):
    monkeypatch.setenv("TG_TOKEN", "test-private-secret-value")
    with pytest.raises(ValueError):
        parse_product_filter(urlencode({**PARAMS, "product_id": "test-private-secret-value"}))


@pytest.mark.parametrize("suffix", [
    "&product_id=one&product_id=two", "&product_id=%FF", "&product_id=%", "&product_id=%0",
    "&product_id=%GG", "&product_id=тест", "&unknown=1", "&product_id=" + "a" * 2048,
])
def test_rejects_malformed_queries(suffix):
    with pytest.raises(ValueError):
        parse_product_filter(QUERY + suffix)


def test_filter_helper_validates_entire_scenario():
    with pytest.raises(ValueError):
        parse_product_filter("product_id=p1&mode=safe")
    with pytest.raises(ValueError):
        parse_product_filter(urlencode({**PARAMS, "margin": "1", "product_id": "p1"}))
