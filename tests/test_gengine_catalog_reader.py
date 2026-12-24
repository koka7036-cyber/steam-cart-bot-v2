"""Контрактные тесты G-Engine на синтетических снимках без сети."""
from copy import deepcopy
from decimal import Decimal

import pytest

from services.gengine_catalog_reader import декодировать_каталог_gengine, декодировать_страницу_gengine


def product(pid=1, denom=10, listing=100):
    return {"id": pid, "slug": f"key-{pid}", "name": f"Ключ {pid}", "denominations": [
        {"id": denom, "amount": "100.25", "unit": "USD", "activation_required": False,
         "listings": [{"id": listing, "price": "13.585", "stock": 7,
                       "delivery_seconds": 30, "stability": "98.5"}]}]}


def page(items, total=None, offset=0):
    return {"items": items, "total": len(items) if total is None else total, "offset": offset, "limit": 25}


def test_decode_preserves_identity_precision_and_metrics():
    offer, = декодировать_страницу_gengine(page([product()]), валюта="RUB")
    assert (offer.товар_id, offer.номинал_id, offer.предложение_id) == (1, 10, 100)
    assert offer.номинал == Decimal("100.25")
    assert offer.цена == Decimal("13.585")
    assert offer.стабильность == Decimal("98.5") and offer.срок_секунд == 30
    item = offer.как_товар_поставщика()
    assert item.идентификатор_товара == "1:10:100"
    assert item.валюта == "RUB" and item.доступно == 7


def test_unknown_values_and_activation_are_never_inferred():
    raw = product()
    denom = raw["denominations"][0]
    denom["activation_required"] = True
    denom["listings"][0].update(price=None, stock=None, delivery_seconds=None, stability=None)
    offer, = декодировать_страницу_gengine(page([raw]), валюта="USD")
    assert offer.цена is offer.остаток is offer.стабильность is None
    assert offer.требуется_активация
    with pytest.raises(ValueError):
        offer.как_товар_поставщика()
    denom["activation_required"] = False
    offer, = декодировать_страницу_gengine(page([raw]), валюта="USD")
    with pytest.raises(ValueError):
        offer.как_товар_поставщика()
    denom["listings"][0]["price"] = "1.25"
    offer, = декодировать_страницу_gengine(page([raw]), валюта="USD")
    assert offer.как_товар_поставщика().доступно is None


@pytest.mark.parametrize("currency", ["", None, "rub", "RUB ", "ROUB", 123])
def test_currency_is_required_and_not_guessed(currency):
    with pytest.raises(ValueError):
        декодировать_страницу_gengine(page([product()]), валюта=currency)


@pytest.mark.parametrize(("field", "value"), [
    ("price", 13.5), ("price", "NaN"), ("price", "-1"), ("price", "1e9"),
    ("stock", True), ("stock", -1), ("delivery_seconds", -1), ("stability", "NaN"),
    ("id", False), ("id", 0),
])
def test_malformed_listing_is_rejected(field, value):
    raw = product()
    raw["denominations"][0]["listings"][0][field] = value
    with pytest.raises(ValueError):
        декодировать_страницу_gengine(page([raw]), валюта="RUB")


def test_complete_pages_preserve_multiple_offers_and_reject_gaps_or_duplicates():
    first = page([product()], total=2)
    second = page([product(2, 20, 200)], total=2, offset=1)
    offers = декодировать_каталог_gengine([first, second], валюта="RUB")
    assert [o.предложение_id for o in offers] == [100, 200]
    for pages in ([first], [second, first], [first, first], [first, dict(second, total=3)],
                  [first, page([product(2, 20, 100)], total=2, offset=1)],
                  [dict(first, offset=None), second]):
        with pytest.raises(ValueError):
            декодировать_каталог_gengine(pages, валюта="RUB")
    assert декодировать_каталог_gengine([page([])], валюта="RUB") == ()
    with pytest.raises(ValueError):
        декодировать_каталог_gengine([], валюта="RUB")


def test_duplicate_ids_and_unconfirmed_structure_fail_closed():
    raw = product()
    duplicate = deepcopy(raw["denominations"][0]["listings"][0])
    raw["denominations"][0]["listings"].append(duplicate)
    for payload in (page([raw]), page([product(), product()]), {"items": [product()]},
                    {"items": [dict(product(), denominations=None)], "total": 1}):
        with pytest.raises(ValueError):
            декодировать_страницу_gengine(payload, валюта="RUB")


def test_duplicate_empty_denominations_across_pages_are_rejected():
    first, second = product(), product(2, 10, 200)
    first["denominations"][0]["listings"] = []
    second["denominations"][0]["listings"] = []
    with pytest.raises(ValueError):
        декодировать_каталог_gengine([page([first], 2), page([second], 2, 1)], валюта="RUB")
