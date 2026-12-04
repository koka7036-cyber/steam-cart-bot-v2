from concurrent.futures import ThreadPoolExecutor

import pytest

from catalog_audit import append_catalog_event, load_catalog_events


def test_catalog_audit_round_trip(tmp_path):
    path = tmp_path / "audit.jsonl"
    append_catalog_event(path, "add", "p1", 42)
    append_catalog_event(path, "quantity_set", "p1", 42, {"quantity": 3})
    events = load_catalog_events(path)
    assert [item["event"] for item in events] == ["add", "quantity_set"]
    assert events[-1]["details"]["quantity"] == 3


def test_catalog_audit_keeps_unicode_line_separator_inside_json_string(tmp_path):
    path = tmp_path / "audit.jsonl"
    product_id = "p\u2028one"

    append_catalog_event(path, "add", product_id)

    events = load_catalog_events(path)
    assert len(events) == 1
    assert events[0]["product_id"] == product_id


def test_concurrent_catalog_audit_appends_do_not_lose_events(tmp_path):
    path = tmp_path / "audit.jsonl"
    product_ids = [f"p{index}" for index in range(40)]

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda product_id: append_catalog_event(path, "quantity_set", product_id), product_ids))

    events = load_catalog_events(path, limit=100)
    assert len(events) == len(product_ids)
    assert {item["product_id"] for item in events} == set(product_ids)


def test_failed_audit_replace_preserves_existing_history_and_cleans_temp_file(tmp_path, monkeypatch):
    import catalog_audit
    import pytest

    path = tmp_path / "audit.jsonl"
    append_catalog_event(path, "add", "p1", 42)
    original = path.read_bytes()

    def fail_replace(*_args):
        raise PermissionError("synthetic replace failure")

    monkeypatch.setattr(catalog_audit.os, "replace", fail_replace)
    with pytest.raises(PermissionError):
        append_catalog_event(path, "update", "p1", 42)

    assert path.read_bytes() == original
    assert list(tmp_path.glob(".audit.jsonl.*")) == []


def test_transient_audit_replace_permission_error_is_retried(tmp_path, monkeypatch):
    import catalog_audit

    path = tmp_path / "audit.jsonl"
    original_replace = catalog_audit.os.replace
    attempts = 0

    def fail_once(source, target):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise PermissionError("temporary Windows sharing violation")
        return original_replace(source, target)

    monkeypatch.setattr(catalog_audit.os, "replace", fail_once)

    catalog_audit.append_catalog_event(path, "add", "p1")

    assert attempts == 2
    assert [item["product_id"] for item in load_catalog_events(path)] == ["p1"]
    assert list(tmp_path.glob(".audit.jsonl.*")) == []


def test_catalog_audit_corruption_fails_closed(tmp_path):
    path = tmp_path / "audit.jsonl"
    path.write_text("not-json\n", encoding="utf-8")
    try:
        load_catalog_events(path)
    except ValueError:
        pass
    else:
        raise AssertionError("corruption must fail closed")


@pytest.mark.parametrize(
    "line",
    (
        b'{"event":"add","event":"remove","product_id":"p1"}',
        b'{"event":"add","product_id":"p1","details":{"quantity":1,"quantity":2}}',
    ),
)
@pytest.mark.parametrize("operation", ("read", "append"))
def test_catalog_audit_duplicate_json_keys_fail_closed_without_rewrite(tmp_path, line, operation):
    import pytest

    path = tmp_path / "audit.jsonl"
    path.write_bytes(line + b"\n")

    with pytest.raises(ValueError, match="catalog audit is corrupted"):
        if operation == "read":
            load_catalog_events(path)
        else:
            append_catalog_event(path, "quantity_set", "p1")

    assert path.read_bytes() == line + b"\n"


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


def test_catalog_audit_reader_rejects_oversized_file_without_full_read(tmp_path, monkeypatch):
    import pytest
    import catalog_audit

    path = tmp_path / "audit.jsonl"
    path.write_bytes(b" " * 11)
    monkeypatch.setattr(catalog_audit, "_AUDIT_MAX_BYTES", 10)

    with pytest.raises(ValueError, match="exceeds the supported size"):
        load_catalog_events(path)


def test_catalog_audit_append_preserves_existing_file_when_over_limit(tmp_path, monkeypatch):
    import pytest
    import catalog_audit

    path = tmp_path / "audit.jsonl"
    append_catalog_event(path, "add", "p1")
    original = path.read_bytes()
    monkeypatch.setattr(catalog_audit, "_AUDIT_MAX_BYTES", len(original) + 5)

    with pytest.raises(ValueError, match="exceeds the supported size"):
        append_catalog_event(path, "update", "p1", details={"note": "too large for remaining limit"})

    assert path.read_bytes() == original
