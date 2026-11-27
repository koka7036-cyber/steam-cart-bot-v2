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
