import pytest

from supplier_preview import build_supplier_comparison, load_supplier_candidates


def candidate(name="cheap", price="10", available=2, lead_hours="1", success="1", returns="0", risk="0"):
    return {"supplier": name, "price": price, "available": available, "lead_hours": lead_hours, "success": success, "returns": returns, "risk": risk, "sale_price": "20", "required_quantity": 1}


def test_comparison_renders_nondominated_supplier():
    text = build_supplier_comparison([candidate()])
    assert "cheap" in text
    assert "прибыль 10" in text
    assert "Read-only" in text


def test_unavailable_candidate_is_excluded():
    text = build_supplier_comparison([candidate(available=0)])
    assert "Нет доступных кандидатов" in text


def test_missing_file_is_empty(tmp_path):
    assert load_supplier_candidates(tmp_path / "missing.json") == ()


def test_corrupt_file_fails_closed(tmp_path):
    path = tmp_path / "candidates.json"
    path.write_text("bad", encoding="utf-8")
    with pytest.raises(ValueError):
        load_supplier_candidates(path)

from decimal import Decimal
from types import SimpleNamespace

from supplier_preview import build_supplier_catalog_preview


def supplier_item(identifier="p1", title="Card", available=2):
    return SimpleNamespace(идентификатор_товара=identifier, название=title, цена_единицы=Decimal("10.5"), валюта="rub", доступно=available)


def test_catalog_preview_shows_ids_and_read_only_notice():
    text = build_supplier_catalog_preview("api", [supplier_item()])
    assert "<code>p1</code>" in text
    assert "10.5 RUB" in text
    assert "закупка не выполнялась" in text


def test_catalog_preview_reports_empty_and_truncated_catalogs():
    assert "Каталог пуст" in build_supplier_catalog_preview("api", [])
    text = build_supplier_catalog_preview("api", [supplier_item(f"p{i}") for i in range(3)], limit=2)
    assert "… и ещё 1." in text


def test_catalog_preview_rejects_incomplete_item_and_bad_limit():
    with pytest.raises(ValueError):
        build_supplier_catalog_preview("api", [SimpleNamespace(название="x")])
    with pytest.raises(ValueError):
        build_supplier_catalog_preview("api", [], limit=0)
