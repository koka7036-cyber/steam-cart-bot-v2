"""Проверка безопасной сверки пробных цен по точным привязкам."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from listing_snapshots import ListingSnapshot
from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product
from services.pricing_listing_reconciliation import reconcile_pricing_listings

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)


def product(**kwargs):
    return Product("p1", "keys", "Ключ", "local", "src", Decimal("50"),
                   Decimal("100"), "RUB", 1, "key", "low",
                   funpay_lot_id="123", funpay_units_per_item=1,
                   playerok_item_id="item-1", playerok_units_per_item=1, **kwargs)


def preview(products):
    return build_platform_pricing_preview(
        products, "unused", mode="safe", margin="0.2",
        sale_fees={"FunPay": "0.1", "Playerok": "0.1"},
        supplier_fee="0", max_change_percent="100", history_records=[])


def snapshot(platform="FunPay", identity="123", price="90", currency="RUB", at=NOW, complete=True):
    rows = () if identity is None else ({"id": identity, "price": Decimal(price) if price is not None else None,
                                        "currency": currency},)
    return ListingSnapshot(platform, at, complete, rows)


def checks(products, snapshots=(), observations=None, data=None):
    data = preview(products) if data is None else data
    result = reconcile_pricing_listings(data, products, snapshots, observations=observations, now=NOW)
    return [row["сверка_лота"] for row in result["строки"]]


def test_exact_id_and_delta_without_mutation():
    products = [product()]
    data = preview(products)
    result = reconcile_pricing_listings(data, products, (
        snapshot(), snapshot("Playerok", "item-1", "110")), now=NOW)
    assert "сверка_лота" not in data["строки"][0]
    for row, expected in zip(result["строки"], ("90", "110")):
        check = row["сверка_лота"]
        assert check["статус"] == "confirmed"
        assert check["цена_лота"] == expected
        assert Decimal(check["разница"]) == Decimal(row["предложенная_цена"]) - Decimal(expected)


@pytest.mark.parametrize(("snap", "status"), [
    (snapshot(identity="999"), "missing"),
    (snapshot(price=None), "missing"),
    (snapshot(currency="USD"), "currency_mismatch"),
    (snapshot(at=NOW - timedelta(hours=24, seconds=1)), "stale"),
    (snapshot(at=NOW + timedelta(seconds=1)), "future"),
    (snapshot(at=NOW.replace(tzinfo=None)), "invalid"),
    (snapshot(price="-1"), "missing"),
])
def test_unconfirmed_sources_do_not_supply_price_or_delta(snap, status):
    check = checks([product()], (snap,))[0]
    assert check["статус"] == status
    assert check["цена_лота"] is None and check["разница"] is None


def test_newer_negative_observation_invalidates_old_positive_snapshot():
    negative = snapshot(identity=None, at=NOW, complete=False)
    check = checks([product()], (snapshot(at=NOW - timedelta(minutes=5)),),
                   {("FunPay", "123"): negative})[0]
    assert check["статус"] == "missing" and check["цена_лота"] is None


def test_newer_observation_wins_and_equal_conflict_blocks():
    old = snapshot(at=NOW - timedelta(minutes=5))
    newer = snapshot(price="95", complete=False)
    assert checks([product()], (old,), {("FunPay", "123"): newer})[0]["цена_лота"] == "95"
    check = checks([product()], (snapshot(),), {("FunPay", "123"): newer})[0]
    assert check["статус"] == "ambiguous" and check["разница"] is None


def test_duplicate_binding_or_snapshot_id_never_selects_arbitrarily():
    p = product()
    duplicate = replace(p, product_id="p2")
    assert checks([p, duplicate], (snapshot(),))[0]["статус"] == "ambiguous"
    snap = snapshot()
    duplicate_rows = replace(snap, listings=snap.listings * 2)
    assert checks([p], (duplicate_rows,))[0]["статус"] == "ambiguous"


def test_invalid_observation_cannot_override_or_fall_back():
    wrong = snapshot(identity="999", complete=False)
    check = checks([product()], (snapshot(),), {("FunPay", "123"): wrong})[0]
    assert check["статус"] == "invalid" and check["цена_лота"] is None


@pytest.mark.parametrize("changes", [
    {"sale_price": Decimal("101")}, {"currency": "USD"}, {"name": "Другое название"},
])
def test_catalog_changed_after_preview(changes):
    original = product()
    data = preview([original])
    check = checks([replace(original, **changes)], (snapshot(),), data=data)[0]
    assert check["статус"] == "catalog_changed" and check["цена_лота"] is None


def test_unbound_and_stopped_rows_have_no_delta():
    p = replace(product(), funpay_lot_id=None, funpay_units_per_item=None)
    assert checks([p], (snapshot(),))[0]["статус"] == "unbound"
    data = preview([product()])
    data["строки"][0].update({"статус": "остановить", "предложенная_цена": None})
    check = checks([product()], (snapshot(),), data=data)[0]
    assert check["статус"] == "confirmed" and check["разница"] is None


def test_snapshot_age_boundary_and_partial_exact_match():
    check = checks([product()], (snapshot(at=NOW - timedelta(hours=24), complete=False),))[0]
    assert check["статус"] == "confirmed"
    assert checks([product()])[1]["статус"] == "missing"


def test_duplicate_sources_and_naive_clock_rejected():
    with pytest.raises(ValueError):
        reconcile_pricing_listings(preview([product()]), [product()], (snapshot(), snapshot()), now=NOW)
    with pytest.raises(ValueError):
        reconcile_pricing_listings(preview([product()]), [product()], now=NOW.replace(tzinfo=None))

@pytest.mark.parametrize("currency", ["US1", "rub", "РБР", "RUB ", None])
def test_currency_must_be_three_ascii_letters(currency):
    check = checks([product()], (snapshot(currency=currency),))[0]
    assert check["статус"] == "missing" and check["цена_лота"] is None


@pytest.mark.parametrize("price", ["1e1000", "1e-1000", "NaN", "Infinity"])
def test_extreme_or_nonfinite_listing_price_is_rejected(price):
    check = checks([product()], (snapshot(price=price),))[0]
    assert check["статус"] == "missing" and check["разница"] is None


def test_equal_timestamp_same_price_is_consistent_but_negative_is_not():
    same = snapshot(complete=False)
    assert checks([product()], (snapshot(),), {("FunPay", "123"): same})[0]["статус"] == "confirmed"
    negative = snapshot(identity=None, complete=False)
    check = checks([product()], (snapshot(),), {("FunPay", "123"): negative})[0]
    assert check["статус"] == "ambiguous" and check["цена_лота"] is None


def test_newer_future_observation_blocks_older_fresh_snapshot():
    future = snapshot(price="95", at=NOW + timedelta(seconds=1), complete=False)
    check = checks([product()], (snapshot(at=NOW - timedelta(minutes=1)),),
                   {("FunPay", "123"): future})[0]
    assert check["статус"] == "future" and check["цена_лота"] is None
