from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json

import pytest

from listing_snapshots import load_listing_snapshots, parse_listing_snapshots, reconcile_listing_preview

NOW = datetime(2026, 12, 15, 8, tzinfo=timezone.utc)


def document(*, age=0, complete=True, rows=None):
    return {"version": 1, "platforms": [{"platform": "FunPay", "captured_at": (NOW - timedelta(hours=age)).isoformat(),
        "complete": complete, "listings": rows if rows is not None else [{"id": "123", "title": "Карточки",
        "category": "cat", "description": "Описание", "price": "10.00", "currency": "RUB", "quantity": 2}]}]}


def preview(binding="123", title="Карточки"):
    return {"dry_run": True, "rows": [{"platform": "FunPay", "product_id": "p1", "binding": binding,
        "title": title, "category": "cat", "description": "Описание", "price": "10", "currency": "RUB", "lots": 2}]}


def check(source, doc):
    return reconcile_listing_preview(source, parse_listing_snapshots(doc), now=NOW)["rows"][0]["snapshot_check"]


def test_exact_binding_compares_fields_without_mutation():
    source = preview()
    assert check(source, document())["state"] == "совпадает со снимком"
    assert "snapshot_check" not in source["rows"][0]
    source["rows"][0]["price"] = "12"
    result = check(source, document())
    assert result["state"] == "есть отличия" and result["differences"] == ["price"]


def test_title_match_is_only_a_candidate_and_missing_binding_never_rebinds():
    result = check(preview(None, "  КАРТОЧКИ "), document())
    assert result["state"] == "возможный дубликат" and result["candidates"] == ["123"]
    assert check(preview("999"), document())["state"] == "лот отсутствует в полном снимке"
    assert check(preview("999"), document(complete=False))["state"] == "снимок неполный"
    assert check(preview(None, "Другой"), document(complete=False))["state"] == "снимок неполный"
    assert check(preview(None, "Другой"), document())["state"] == "совпадений в снимке нет"


@pytest.mark.parametrize("age", [25, -1])
def test_old_and_future_snapshots_do_not_confirm(age):
    assert "время" in check(preview(), document(age=age))["state"]


def test_missing_snapshot_and_invalid_files(tmp_path):
    path = tmp_path / "listing_snapshots.json"
    assert load_listing_snapshots(path) is None
    assert reconcile_listing_preview(preview(), None, now=NOW)["rows"][0]["snapshot_check"]["state"] == "нет снимка"
    path.write_text('{"version":1,"version":1,"platforms":[]}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_listing_snapshots(path)
    path.write_text(json.dumps(document()), encoding="utf-8")
    assert len(load_listing_snapshots(path)) == 1
    path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
    with pytest.raises(ValueError):
        load_listing_snapshots(path)


def test_duplicate_ids_naive_time_and_invalid_prices_rejected():
    doc = document()
    doc["platforms"][0]["listings"] *= 2
    with pytest.raises(ValueError):
        parse_listing_snapshots(doc)
    doc = document()
    doc["platforms"][0]["captured_at"] = "2026-12-15T08:00:00"
    with pytest.raises(ValueError):
        parse_listing_snapshots(doc)
    doc = document()
    doc["platforms"][0]["listings"][0]["price"] = "NaN"
    with pytest.raises(ValueError):
        parse_listing_snapshots(doc)
