from decimal import Decimal
from types import SimpleNamespace

import pytest

from supplier_preview import build_supplier_catalog_preview


def item(identifier="p1", title="Card", available=2):
    return SimpleNamespace(идентификатор_товара=identifier, название=title, цена_единицы=Decimal("10.5"), валюта="rub", доступно=available)


def test_preview_shows_ids_and_read_only_notice():
    text = build_supplier_catalog_preview("api", [item()])
    assert "<code>p1</code>" in text
    assert "10.5 RUB" in text
    assert "закупка не выполнялась" in text


def test_preview_reports_empty_and_truncated_catalogs():
    assert "Каталог пуст" in build_supplier_catalog_preview("api", [])
    text = build_supplier_catalog_preview("api", [item(f"p{i}") for i in range(3)], limit=2)
    assert "… и ещё 1." in text


def test_preview_rejects_incomplete_item_and_bad_limit():
    with pytest.raises(ValueError):
        build_supplier_catalog_preview("api", [SimpleNamespace(название="x")])
    with pytest.raises(ValueError):
        build_supplier_catalog_preview("api", [], limit=0)
