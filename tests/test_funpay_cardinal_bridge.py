import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path
import uuid
from types import SimpleNamespace

import pytest

from integrations.funpay_cardinal.steam_cart_bridge import (
    BIND_TO_DELETE,
    BIND_TO_NEW_ORDER,
    build_order_event,
    CREDITS,
    DESCRIPTION,
    load_lot_mapping,
    mapped_sets_for_order,
    NAME,
    on_new_order,
    read_order_event,
    SETTINGS_PAGE,
    save_lot_mapping,
    set_lot_mapping,
    set_mapping_enabled,
    unique_lot_match,
    UUID,
    VERSION,
    write_order_event,
)
from product_model import Product


def lot(lot_id, description, *, server=None, side=None):
    return SimpleNamespace(id=lot_id, description=description, server=server, side=side)


def test_module_exposes_required_cardinal_plugin_metadata():
    assert NAME and VERSION and DESCRIPTION and CREDITS
    assert SETTINGS_PAGE is False
    assert BIND_TO_DELETE is None
    assert uuid.UUID(UUID).version == 4
    assert BIND_TO_NEW_ORDER == [on_new_order]


def test_cardinal_handler_requires_shared_data_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("CARDBOT_DATA_DIR", raising=False)
    category = type("Category", (), {"id": 12})()
    event = SimpleNamespace(
        order=SimpleNamespace(id="ABC123", description="", subcategory=category),
    )
    cardinal = SimpleNamespace(profile=SimpleNamespace(get_sorted_lots=lambda _depth: {}))
    with pytest.raises(ValueError, match="CARDBOT_DATA_DIR"):
        on_new_order(cardinal, event)
    assert not (tmp_path / "funpay_cardinal_inbox").exists()


def test_cardinal_handler_does_not_write_during_store_snapshot(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    from runtime.process_guards import acquire_store_snapshot_guard

    project = Path(__file__).resolve().parents[1]
    probe = (
        "from types import SimpleNamespace\n"
        "from integrations.funpay_cardinal.steam_cart_bridge import on_new_order\n"
        "event = SimpleNamespace(order=SimpleNamespace("
        "id='ABC123', description='', subcategory=SimpleNamespace(id=12)))\n"
        "cardinal = SimpleNamespace(profile=SimpleNamespace(get_sorted_lots=lambda _depth: {}))\n"
        "try:\n"
        "    on_new_order(cardinal, event)\n"
        "except RuntimeError as exc:\n"
        "    raise SystemExit(0 if 'резервного копирования' in str(exc) else 2)\n"
        "raise SystemExit(1)\n"
    )
    held = acquire_store_snapshot_guard(tmp_path)
    assert held is not None
    with held:
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=project,
            env={**os.environ, "CARDBOT_DATA_DIR": str(tmp_path)},
            capture_output=True, timeout=10, check=False,
        )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert not (tmp_path / "funpay_cardinal_inbox").exists()


def test_unique_lot_match_requires_one_profile_candidate():
    candidates = [lot(101, "Card set 1", server="Game", side="Steam")]
    assert unique_lot_match("Game, Steam, Card set 1 (paid order)", candidates) == ("101", 1)


def test_lot_match_rejects_missing_and_ambiguous_descriptions():
    one = lot(101, "Card set", server="Game", side="Steam")
    two = lot(102, "Card set", server="Game", side="Steam")
    assert unique_lot_match("unrelated order", [one]) == (None, 0)
    assert unique_lot_match("Game, Steam, Card set", [one, two]) == (None, 2)


@pytest.mark.parametrize("order_id", ("../secret", "", "а123", "x" * 25))
def test_order_event_rejects_invalid_order_ids(order_id):
    with pytest.raises(ValueError):
        build_order_event(order_id, 12, 101, 1)


def test_order_event_normalizes_lot_id_and_rejects_zero():
    event = build_order_event("ABC123", 12, "000101", 1, created_at=123)
    assert event["lot_id"] == "101"
    with pytest.raises(ValueError, match="lot id"):
        build_order_event("ABC123", 12, "0", 1, created_at=123)


def test_event_spool_round_trip_and_is_idempotent(tmp_path):
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    path = write_order_event(tmp_path, event)
    assert path.name == "ABC123.json"
    assert read_order_event(tmp_path, "abc123") == event
    assert write_order_event(tmp_path, event) == path


def test_event_spool_rejects_conflicting_replay_without_overwrite(tmp_path):
    first = build_order_event("ABC123", 12, 101, 1, created_at=123)
    conflicting = build_order_event("ABC123", 12, 102, 1, created_at=124)
    write_order_event(tmp_path, first)

    with pytest.raises(ValueError, match="conflicting"):
        write_order_event(tmp_path, conflicting)
    assert read_order_event(tmp_path, "ABC123") == first


def test_event_spool_concurrent_conflicting_replays_keep_one_immutable_event(tmp_path):
    events = (
        build_order_event("ABC123", 12, 101, 1, created_at=123),
        build_order_event("ABC123", 12, 102, 1, created_at=124),
    )
    barrier = Barrier(2, timeout=15)

    def write(event):
        barrier.wait()
        try:
            return write_order_event(tmp_path, event)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            results = tuple(pool.map(write, events))
        finally:
            barrier.abort()

    assert sum(result is not None for result in results) == 1
    assert read_order_event(tmp_path, "ABC123") in events


def test_event_spool_rejects_corrupt_or_mismatched_payload(tmp_path):
    event_path = tmp_path / "ABC123.json"
    event_path.write_text('{"schema_version":1,"order_id":"OTHER1"}', encoding="utf-8")
    with pytest.raises(ValueError):
        read_order_event(tmp_path, "ABC123")

    event_path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
    with pytest.raises(ValueError):
        read_order_event(tmp_path, "ABC123")


def test_event_spool_rejects_oversized_file_before_json_parsing(tmp_path):
    event_path = tmp_path / "ABC123.json"
    event_path.write_bytes(b" " * (4096 + 1))

    with pytest.raises(ValueError, match="event file exceeds"):
        read_order_event(tmp_path, "ABC123")


@pytest.mark.parametrize("field", ("schema_version", "subcategory_id", "candidate_count", "created_at"))
def test_event_spool_rejects_boolean_values_for_integer_fields(tmp_path, field):
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    event[field] = True
    (tmp_path / "ABC123.json").write_text(json.dumps(event), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid event schema"):
        read_order_event(tmp_path, "ABC123")


@pytest.mark.parametrize("field", ("schema_version", "subcategory_id", "candidate_count", "created_at"))
def test_event_spool_writer_rejects_boolean_integer_fields_before_creating_file(tmp_path, field):
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    event[field] = True

    with pytest.raises(ValueError, match="invalid event schema"):
        write_order_event(tmp_path, event)

    assert list(tmp_path.iterdir()) == []


def test_event_spool_writer_rejects_serialized_payload_over_reader_limit(tmp_path):
    event = build_order_event("ABC123", 12, 101, 1, created_at=10**4090)

    with pytest.raises(ValueError, match="event file exceeds"):
        write_order_event(tmp_path, event)

    assert list(tmp_path.iterdir()) == []


def test_cardinal_handler_writes_only_unique_candidate_and_never_calls_network(tmp_path, monkeypatch):
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(tmp_path))
    class Category:
        id = 12

    category = Category()
    candidates = [lot(101, "Card set 1", server="Game", side="Steam")]
    cardinal = SimpleNamespace(profile=SimpleNamespace(get_sorted_lots=lambda _depth: {category: {1: candidates[0]}}))
    event = SimpleNamespace(order=SimpleNamespace(
        id="ABC123", description="Game, Steam, Card set 1", subcategory=category,
    ), lot_id=101)

    on_new_order(cardinal, event)

    saved = read_order_event(tmp_path / "funpay_cardinal_inbox", "ABC123")
    assert saved["lot_id"] == "101"
    assert saved["candidate_count"] == 1


def test_cardinal_handler_does_not_infer_lot_from_order_description(tmp_path, monkeypatch):
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(tmp_path))
    class Category:
        id = 12

    category = Category()
    candidate = lot(101, "Card set 1", server="Game", side="Steam")
    cardinal = SimpleNamespace(profile=SimpleNamespace(
        get_sorted_lots=lambda _depth: {category: {1: candidate}},
    ))
    event = SimpleNamespace(order=SimpleNamespace(
        id="ABC123", description="Game, Steam, Card set 1", subcategory=category,
    ))

    on_new_order(cardinal, event)

    saved = read_order_event(tmp_path / "funpay_cardinal_inbox", "ABC123")
    assert saved["lot_id"] is None
    assert saved["candidate_count"] == 0


@pytest.mark.parametrize(("lot_id", "shortcut_id"), [("invalid", 101), (101, 0), (False, None)])
def test_cardinal_handler_keeps_order_when_explicit_lot_is_invalid(
    tmp_path, monkeypatch, lot_id, shortcut_id,
):
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(tmp_path))
    category = SimpleNamespace(id=12)
    event = SimpleNamespace(
        order=SimpleNamespace(id="ABC123", subcategory=category),
        lot_id=lot_id,
        lot_shortcut=SimpleNamespace(id=shortcut_id),
    )

    on_new_order(SimpleNamespace(), event)

    saved = read_order_event(tmp_path / "funpay_cardinal_inbox", "ABC123")
    assert saved["lot_id"] is None
    assert saved["candidate_count"] == 0


def test_cardinal_handler_rejects_conflicting_explicit_lot_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(tmp_path))
    class Category:
        id = 12

    category = Category()
    candidate = lot(101, "Card set", server="Game", side="Steam")
    cardinal = SimpleNamespace(profile=SimpleNamespace(
        get_sorted_lots=lambda _depth: {category: {1: candidate}},
    ))
    event = SimpleNamespace(
        order=SimpleNamespace(id="ABC123", description="Game, Steam, Card set", subcategory=category),
        lot_id=101,
        lot_shortcut=lot(102, "Different lot"),
    )
    on_new_order(cardinal, event)
    saved = read_order_event(tmp_path / "funpay_cardinal_inbox", "ABC123")
    assert saved["lot_id"] is None
    assert saved["candidate_count"] == 0


def test_cardinal_handler_keeps_order_if_profile_lot_has_invalid_id(tmp_path, monkeypatch):
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(tmp_path))
    category = type("Category", (), {"id": 12})()
    candidate = lot("invalid", "Card set")
    cardinal = SimpleNamespace(profile=SimpleNamespace(
        get_sorted_lots=lambda _depth: {category: {1: candidate}},
    ))
    event = SimpleNamespace(
        order=SimpleNamespace(id="ABC123", description="Card set", subcategory=category),
        lot_id=101,
    )

    on_new_order(cardinal, event)

    saved = read_order_event(tmp_path / "funpay_cardinal_inbox", "ABC123")
    assert saved["lot_id"] is None
    assert saved["candidate_count"] == 0


def test_cardinal_handler_rejects_lot_id_not_matching_unique_local_candidate(tmp_path, monkeypatch):
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(tmp_path))
    class Category:
        id = 12

    category = Category()
    candidate = lot(102, "Card set 1", server="Game", side="Steam")
    cardinal = SimpleNamespace(profile=SimpleNamespace(
        get_sorted_lots=lambda _depth: {category: {1: candidate}},
    ))
    event = SimpleNamespace(
        order=SimpleNamespace(
            id="ABC123", description="Game, Steam, Card set 1", subcategory=category,
        ),
        lot_id=101,
    )

    on_new_order(cardinal, event)

    saved = read_order_event(tmp_path / "funpay_cardinal_inbox", "ABC123")
    assert saved["lot_id"] is None
    assert saved["candidate_count"] == 0


def test_lot_mapping_is_disabled_by_default_and_requires_valid_mapping_to_enable(tmp_path):
    path = tmp_path / "lot-map.json"
    config = load_lot_mapping(path)
    assert config == {"schema_version": 1, "enabled": False, "lots": {}}

    with pytest.raises(ValueError, match="mapping"):
        set_mapping_enabled(config, True)
    config = set_lot_mapping(config, "101", 5)
    config = set_mapping_enabled(config, True)
    save_lot_mapping(path, config)
    assert load_lot_mapping(path) == config


@pytest.mark.parametrize("lot_id,sets", (("bad", 1), ("101", 0), ("101", 2), ("101", True)))
def test_lot_mapping_rejects_invalid_values(lot_id, sets):
    with pytest.raises(ValueError):
        set_lot_mapping({"schema_version": 1, "enabled": False, "lots": {}}, lot_id, sets)


def test_unverified_cardinal_lot_candidate_never_resolves_delivery_quantity():
    config = set_mapping_enabled(set_lot_mapping(
        {"schema_version": 1, "enabled": False, "lots": {}}, "101", 5
    ), True)
    record = {"status": "review", "manual_review_reason": "funpay_lot_unverified", "reservation": None,
              "funpay_order_number": "ABC123"}
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    # Cardinal derives event.lot_id from the order description. Until a
    # source-authored order-to-lot field is verified, even an exact local
    # candidate and enabled mapping must not authorize delivery quantity.
    assert mapped_sets_for_order("ABC123", record, event, config) is None
    assert mapped_sets_for_order("OTHER1", record, event, config) is None
    assert mapped_sets_for_order("ABC123", {**record, "reservation": {"asset_ids": [7]}}, event, config) is None
    assert mapped_sets_for_order("ABC123", {**record, "status": "delivery_uncertain"}, event, config) is None
    assert mapped_sets_for_order("ABC123", {**record, "funpay_order_number": "OTHER1"}, event, config) is None
    assert mapped_sets_for_order("ABC123", record, {**event, "candidate_count": 2, "lot_id": None}, config) is None


@pytest.mark.parametrize("field", ("schema_version", "candidate_count"))
def test_order_mapping_gates_reject_boolean_event_integers(field):
    from integrations.funpay_cardinal.steam_cart_bridge import preview_catalog_mapping_for_order

    config = set_mapping_enabled(set_lot_mapping(
        {"schema_version": 1, "enabled": False, "lots": {}}, "101", 5
    ), True)
    record = {"status": "review", "manual_review_reason": "funpay_lot_unverified",
              "funpay_order_number": "ABC123", "reservation": None,
              "sets_per_item": 5}
    product = Product("cards-5", "cards", "Five sets", "local", "source-5", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    event[field] = True

    assert mapped_sets_for_order("ABC123", record, event, config) is None
    assert preview_catalog_mapping_for_order("ABC123", record, event, (product,)) is None


def test_catalog_preview_matches_only_pending_order_and_explicit_local_binding():
    from integrations.funpay_cardinal.steam_cart_bridge import preview_catalog_mapping_for_order

    product = Product("cards-5", "cards", "Five sets", "local", "source-5", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None}
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    assert preview_catalog_mapping_for_order("ABC123", record, event, (product,)) == (
        "cards-5", 5,
    )
    assert record == {"status": "awaiting_input", "funpay_order_number": "ABC123",
                      "sets_per_item": 5, "reservation": None}


@pytest.mark.parametrize("changes", (
    {"funpay_order_number": "OTHER1"},
    {"sets_per_item": 1},
    {"reservation": {"asset_ids": [7]}},
    {"status": "delivery_uncertain"},
    {"steam_offer_id": "offer-1"},
    {"steam_trade_offer_id": "offer-2"},
))
def test_catalog_preview_rejects_non_pending_or_mismatched_records(changes):
    from integrations.funpay_cardinal.steam_cart_bridge import preview_catalog_mapping_for_order

    product = Product("cards-5", "cards", "Five sets", "local", "source-5", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None, **changes}
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    assert preview_catalog_mapping_for_order("ABC123", record, event, (product,)) is None


@pytest.mark.parametrize(
    "event_changes",
    (
        {"lot_id": "202"},
        {"order_id": "OTHER1"},
        {"candidate_count": 2},
    ),
)
def test_catalog_preview_rejects_event_not_matching_order_and_explicit_binding(event_changes):
    from integrations.funpay_cardinal.steam_cart_bridge import preview_catalog_mapping_for_order

    product = Product("cards-5", "cards", "Five sets", "local", "source-5", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None}
    event = {**build_order_event("ABC123", 12, 101, 1, created_at=123), **event_changes}

    assert preview_catalog_mapping_for_order("ABC123", record, event, (product,)) is None
    assert record["status"] == "awaiting_input"
    assert record["reservation"] is None


def test_event_spool_treats_same_order_payload_with_new_timestamp_as_idempotent(tmp_path):
    first = build_order_event("ABC123", 12, 101, 1, created_at=123)
    replay = build_order_event("ABC123", 12, 101, 1, created_at=456)
    path = write_order_event(tmp_path, first)

    assert write_order_event(tmp_path, replay) == path
    assert read_order_event(tmp_path, "ABC123") == first


def test_event_spool_hard_link_failure_cleans_temp_and_preserves_existing_event(tmp_path, monkeypatch):
    first = build_order_event("ABC123", 12, 101, 1, created_at=123)
    replay = build_order_event("ABC123", 12, 101, 1, created_at=456)
    target = write_order_event(tmp_path, first)
    monkeypatch.setattr("integrations.funpay_cardinal.steam_cart_bridge.os.link",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("link unavailable")))

    with pytest.raises(OSError, match="link unavailable"):
        write_order_event(tmp_path, replay)

    assert read_order_event(tmp_path, "ABC123") == first
    assert sorted(path.name for path in tmp_path.iterdir()) == [target.name]

@pytest.mark.parametrize(("changes", "reason"), (
    ({"status": "completed"}, "order_not_pending"),
    ({"manual_review_reason": "payment_terms_mismatch"}, "order_requires_review"),
    ({"payment_terms_mismatch": True}, "order_requires_review"),
    ({"reservation": {}}, "delivery_exists"),
    ({"delivery_attempt_id": "attempt"}, "delivery_exists"),
    ({"sets_per_item": True}, "quantity_invalid"),
    ({"sets_per_item": 1}, "quantity_mismatch"),
))
def test_catalog_diagnostic_reports_blockers_without_changing_order(changes, reason):
    from integrations.funpay_cardinal.steam_cart_bridge import diagnose_catalog_mapping_for_order

    product = Product("cards-5", "cards", "Five sets", "local", "source-5", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None, **changes}
    original = record.copy()
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    assert diagnose_catalog_mapping_for_order("ABC123", record, event, (product,)) == (None, reason)
    assert record == original


def test_catalog_diagnostic_never_confirms_lot_identity():
    from integrations.funpay_cardinal.steam_cart_bridge import diagnose_catalog_mapping_for_order

    product = Product("cards-5", "cards", "Five sets", "local", "source-5", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123", "sets_per_item": 5}
    event = build_order_event("ABC123", 12, 101, 1, created_at=123)
    assert diagnose_catalog_mapping_for_order("ABC123", record, event, ()) == (None, "product_missing")
    assert diagnose_catalog_mapping_for_order("ABC123", record, event, (product, product)) == (None, "product_conflict")
    assert diagnose_catalog_mapping_for_order("ABC123", record, event, (product,)) == (("cards-5", 5), None)
