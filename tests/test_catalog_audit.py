from catalog_audit import append_catalog_event, load_catalog_events


def test_catalog_audit_round_trip(tmp_path):
    path = tmp_path / "audit.jsonl"
    append_catalog_event(path, "add", "p1", 42)
    append_catalog_event(path, "quantity_set", "p1", 42, {"quantity": 3})
    events = load_catalog_events(path)
    assert [item["event"] for item in events] == ["add", "quantity_set"]
    assert events[-1]["details"]["quantity"] == 3


def test_catalog_audit_corruption_fails_closed(tmp_path):
    path = tmp_path / "audit.jsonl"
    path.write_text("not-json\n", encoding="utf-8")
    try:
        load_catalog_events(path)
    except ValueError:
        pass
    else:
        raise AssertionError("corruption must fail closed")


def test_catalog_audit_enforces_retention_limit(tmp_path, monkeypatch):
    import catalog_audit
    monkeypatch.setattr(catalog_audit, "AUDIT_RETENTION_LIMIT", 3)
    path = tmp_path / "audit.jsonl"
    for index in range(5):
        catalog_audit.append_catalog_event(path, "add", f"p{index}")
    events = catalog_audit.load_catalog_events(path, limit=10)
    assert [item["product_id"] for item in events] == ["p2", "p3", "p4"]


def test_catalog_audit_rejects_oversized_details_without_truncating_history(tmp_path):
    import pytest
    import catalog_audit
    path = tmp_path / "audit.jsonl"
    catalog_audit.append_catalog_event(path, "add", "p1")
    before = path.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        catalog_audit.append_catalog_event(path, "update", "p1", details={"blob": "x" * 3000})
    assert path.read_text(encoding="utf-8") == before
