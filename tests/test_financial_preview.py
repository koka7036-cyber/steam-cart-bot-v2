from decimal import Decimal

import pytest

from financial_preview import build_financial_preview, load_financial_records


def row(revenue="100", cost="60", commission="10"):
    return {"confirmed": True, "revenue": revenue, "cost": cost, "commission": commission, "supplier": "local"}


def test_preview_renders_explicit_financial_values():
    text = build_financial_preview([row()])
    assert "Выручка: <b>100</b>" in text
    assert "Прибыль: <b>30</b>" in text


def test_preview_blocks_incomplete_financial_values():
    text = build_financial_preview([row(), {"confirmed": True, "revenue": "100"}])
    assert "Расчёт заблокирован" in text
    assert "30" not in text


def test_missing_financial_file_is_empty(tmp_path):
    assert load_financial_records(tmp_path / "missing.json") == ()


def test_corrupt_financial_file_fails_closed(tmp_path):
    path = tmp_path / "financial.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_financial_records(path)