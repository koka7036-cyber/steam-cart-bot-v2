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