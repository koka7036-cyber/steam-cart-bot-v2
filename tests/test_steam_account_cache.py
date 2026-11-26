import copy
import ast
import json
import logging
import os
import random
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from asset_release_transactions import (
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from shared_storage_lock import InterProcessFileLock
from steam_inventory import complete_inventory_catalog
from funpay_orders import FunPayOrderLedgerError, _validate_funpay_order_ledger, restore_reserved_assets
from offline_recovery import create_backup, verify_backup
from steam_accounts import account_cache_name, bind_legacy_reservations, cache_binding_error, normalize_steam_id


STEAM_A = "76561198000000001"
STEAM_B = "76561198000000002"


def _bot_function(name, namespace):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    node = next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == name)
    isolated = ast.Module(body=[node], type_ignores=[])
    exec(compile(isolated, "bot.py", "exec"), namespace)
    return namespace[name]


def test_refresh_switching_a_b_a_persists_separate_caches(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"funpay_orders.json"}, lock=lock, allow_account_caches=True
    )
    a = {"account_id": "A", "steam_id": STEAM_A, "cookie": "not-a-real-cookie"}
    b = {"account_id": "B", "steam_id": STEAM_B, "cookie": "not-a-real-cookie"}
    active = [a]
    pages = [[{"assetid": "1", "classid": "1", "instanceid": "0"}]]
    descriptions = {
        "1_0": {"name": "card", "tradable": 1, "tags": [
            {"internal_name": "item_class_2"},
            {"internal_name": "cardborder_0"},
        ]}
    }

    def path(account):
        return str(tmp_path / account_cache_name(account["account_id"], account["steam_id"]))

    def load(filename, default):
        try:
            return json.loads(Path(filename).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default

    def save(filename, data):
        journal.commit(uuid.uuid4().hex, {Path(filename).name: data})

    namespace = {
        "require_production_operation": lambda *_args: None,
        "get_verified_steam_session": lambda: (active[0], None),
        "get_active_steam_account": lambda: active[0],
        "normalize_steam_id": normalize_steam_id,
        "inventory_cache_path": path,
        "cache_binding_error": cache_binding_error,
        "load_json": load,
        "save_json": save,
        "collect_inventory_pages": lambda _fetch: (pages[0], descriptions),
        "complete_inventory_catalog": complete_inventory_catalog,
        "SteamInventoryRateLimitError": type("RateLimit", (Exception,), {}),
        "SteamInventoryPaginationError": type("Pagination", (Exception,), {}),
        "funpay_orders_lock": lock,
        "delivery_lock": lock,
        "load_funpay_orders": lambda: {"orders": {}},
        "load_voucher_reservations": lambda: {},
        "apply_reserved_assets_to_cache": lambda cache, **_kwargs: cache,
        "INVENTORY_REFRESH_DIAGNOSTICS": {},
        "random": random, "time": time, "logging": logging,
        "requests": SimpleNamespace(),
    }
    refresh = _bot_function("update_inventory_cache", namespace)
    assert refresh()[1] is None
    original_a = Path(path(a)).read_bytes()
    active[0] = b
    pages[0] = [{"assetid": "2", "classid": "1", "instanceid": "0"}]
    assert refresh()[1] is None
    original_b = Path(path(b)).read_bytes()
    active[0] = a
    assert Path(path(a)).read_bytes() == original_a
    assert Path(path(b)).read_bytes() == original_b
    assert json.loads(original_a)["steam_account"] == {"account_id": "A", "steam_id": STEAM_A}
    assert json.loads(original_b)["steam_account"] == {"account_id": "B", "steam_id": STEAM_B}


def test_legacy_reservations_are_bound_without_changing_other_fields():
    ledger = {"orders": {"order-1": {
        "status": "reserved", "reservation": {
            "asset_ids": ["123"], "asset_locations": [{"asset_id": "123"}],
        },
    }}}
    database = {"vouchers": {"code": {"reserved_asset_ids": ["456"], "used": False}}}
    original_ledger, original_database = copy.deepcopy((ledger, database))
    account = {"account_id": "cisternamnesty", "asf_bot": "cisternamnesty", "steam_id": STEAM_A}

    updated_ledger, updated_database, changed = bind_legacy_reservations(
        ledger, database, account
    )

    assert changed
    assert ledger == original_ledger and database == original_database
    reservation = updated_ledger["orders"]["order-1"]["reservation"]
    assert reservation == {
        **original_ledger["orders"]["order-1"]["reservation"],
        "account_id": "cisternamnesty", "steam_id": STEAM_A,
    }
    assert updated_ledger["orders"]["order-1"]["status"] == "reserved"
    assert updated_database["vouchers"]["code"] == {
        **original_database["vouchers"]["code"],
        "steam_account": {"account_id": "cisternamnesty", "steam_id": STEAM_A},
    }
    assert not bind_legacy_reservations(updated_ledger, updated_database, account)[2]


def test_legacy_binding_requires_confirmed_cisternamnesty_steam_id():
    with pytest.raises(ValueError):
        bind_legacy_reservations(
            {"orders": {}}, {"vouchers": {}},
            {"account_id": "cisternamnesty", "asf_bot": "cisternamnesty", "steam_id": ""},
        )


def test_legacy_migration_commits_order_and_voucher_together(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"funpay_orders.json", "vouchers.json"}, lock=lock
    )
    ledger = {"orders": {"order-1": {
        "status": "reserved", "reservation": {"asset_ids": ["123"]}
    }}}
    database = {"vouchers": {"code": {"reserved_asset_ids": ["456"]}}}
    journal.commit(uuid.uuid4().hex, {"funpay_orders.json": ledger, "vouchers.json": database})
    namespace = {
        "load_funpay_orders": lambda: ledger,
        "load_voucher_database": lambda: database,
        "load_steam_accounts_state": lambda: {"accounts": {}},
        "normalize_steam_id": normalize_steam_id,
        "bind_legacy_reservations": bind_legacy_reservations,
        "ASSET_RELEASE_JOURNAL": journal,
        "FP_ORDERS_FILE": str(tmp_path / "funpay_orders.json"),
        "DB_FILE": str(tmp_path / "vouchers.json"),
        "os": os, "uuid": uuid,
    }
    migrate = _bot_function("migrate_legacy_steam_reservations", namespace)
    with lock:
        migrate({"cisternamnesty": {"steam_id": STEAM_A}})
    saved_ledger = json.loads((tmp_path / "funpay_orders.json").read_text(encoding="utf-8"))
    saved_database = json.loads((tmp_path / "vouchers.json").read_text(encoding="utf-8"))
    assert saved_ledger["orders"]["order-1"]["reservation"] == {
        "asset_ids": ["123"], "account_id": "cisternamnesty", "steam_id": STEAM_A
    }
    assert saved_ledger["orders"]["order-1"]["status"] == "reserved"
    assert saved_database["vouchers"]["code"]["reserved_asset_ids"] == ["456"]
    assert saved_database["vouchers"]["code"]["steam_account"] == {
        "account_id": "cisternamnesty", "steam_id": STEAM_A
    }


def test_cache_binding_rejects_another_account_or_steam_id():
    account = {"account_id": "A", "steam_id": STEAM_A}
    assert cache_binding_error(
        {"steam_account": {"account_id": "B", "steam_id": STEAM_A}}, account, True
    )
    assert cache_binding_error(
        {"steam_account": {"account_id": "A", "steam_id": STEAM_B}}, account, True
    )
    assert cache_binding_error(
        {"steam_account": {"account_id": "A", "steam_id": STEAM_A}}, account, True
    ) is None


def test_legacy_mode_uses_only_a_verified_bound_cache():
    legacy = {"account_id": "legacy", "steam_id": STEAM_A}
    cache = {"steam_account": dict(legacy), "games": {"game": {"card": ["101"]}}}
    namespace = {
        "get_verified_steam_session": lambda **_kwargs: (legacy, None),
        "get_active_steam_account": lambda: legacy,
        "normalize_steam_id": normalize_steam_id,
        "inventory_cache_path": lambda account: account_cache_name(**account),
        "load_json": lambda *_args: cache,
        "cache_binding_error": cache_binding_error,
    }
    load = _bot_function("_load_verified_inventory_cache_locked", namespace)
    assert load()[0] == cache
    cache["steam_account"]["steam_id"] = STEAM_B
    assert load()[0] is None
    assert "SteamID" in load()[2]


def test_account_cache_wal_recovery_preserves_other_account(tmp_path, monkeypatch):
    a = account_cache_name("A", STEAM_A)
    b = account_cache_name("B", STEAM_B)
    assert a != b
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"funpay_orders.json"}, lock=lock,
        allow_account_caches=True,
    )
    a_data = {"steam_account": {"account_id": "A", "steam_id": STEAM_A}, "games": {"a": {}}}
    b_data = {"steam_account": {"account_id": "B", "steam_id": STEAM_B}, "games": {"b": {}}}
    journal.commit(uuid.uuid4().hex, {a: a_data, b: b_data})
    a_bytes = (tmp_path / a).read_bytes()
    b_bytes = (tmp_path / b).read_bytes()
    replacement = {**a_data, "games": {"a": {"card": ["1"]}}}

    original_apply = journal._apply_pending
    monkeypatch.setattr(journal, "_apply_pending", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("interrupted")))
    with pytest.raises(OSError):
        journal.commit(uuid.uuid4().hex, {a: replacement})
    monkeypatch.setattr(journal, "_apply_pending", original_apply)

    assert (tmp_path / a).read_bytes() == a_bytes
    assert journal.recover_pending()
    assert json.loads((tmp_path / a).read_text(encoding="utf-8")) == replacement
    assert (tmp_path / b).read_bytes() == b_bytes


def test_reserve_and_restore_use_only_owner_cache(tmp_path):
    a = {"account_id": "A", "steam_id": STEAM_A}
    b = {"account_id": "B", "steam_id": STEAM_B}
    a_name = account_cache_name(**a)
    b_name = account_cache_name(**b)
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"funpay_orders.json"}, lock=lock, allow_account_caches=True
    )
    a_cache = {"steam_account": a, "games": {"game": {"card": ["101"]}}, "total_cards": 1}
    b_cache = {"steam_account": b, "games": {"game": {"card": ["202"]}}, "total_cards": 1}
    ledger = {"orders": {"order-1": {"sets_total": 1, "status": "awaiting_input"}}}
    journal.commit(uuid.uuid4().hex, {a_name: a_cache, b_name: b_cache, "funpay_orders.json": ledger})
    b_original = (tmp_path / b_name).read_bytes()
    staged = {**a_cache, "games": {"game": {"card": []}}, "total_cards": 0}
    location = {"game": "game", "card": "card", "asset_id": "101"}
    namespace = {
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "_validate_funpay_order_ledger": _validate_funpay_order_ledger,
        "delivery_lock": lock,
        "load_funpay_orders": lambda: ledger,
        "load_voucher_reservations": lambda: {},
        "pick_cards_for_sets": lambda *_args, **_kwargs: (["101"], (staged, ["game"], [location]), None),
        "ASSET_RELEASE_JOURNAL": journal,
        "FP_ORDERS_FILE": str(tmp_path / "funpay_orders.json"),
        "inventory_cache_path": lambda account: str(tmp_path / account_cache_name(**account)),
        "uuid": uuid, "time": time, "os": os,
    }
    reserve = _bot_function("reserve_funpay_order", namespace)
    record = ledger["orders"]["order-1"]
    assert reserve(record, ledger)[0]
    assert record["reservation"]["account_id"] == "A"
    assert record["reservation"]["steam_id"] == STEAM_A
    assert (tmp_path / b_name).read_bytes() == b_original
    reserved_a = json.loads((tmp_path / a_name).read_text(encoding="utf-8"))
    assert reserved_a["games"]["game"]["card"] == []

    restored = restore_reserved_assets(reserved_a, record["reservation"])
    assert restored["games"]["game"]["card"] == ["101"]
    journal.commit(uuid.uuid4().hex, {a_name: restored})
    assert (tmp_path / b_name).read_bytes() == b_original


def test_restoring_reservation_rejects_another_accounts_cache(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    reservation = {
        "account_id": "A", "steam_id": STEAM_A, "asset_ids": ["101"],
        "asset_locations": [{"game": "game", "card": "card", "asset_id": "101"}],
    }
    ledger = {"orders": {"order-1": {"reservation": reservation}}}
    cache = {
        "steam_account": {"account_id": "B", "steam_id": STEAM_B},
        "games": {"game": {"card": []}},
    }
    binding_namespace = {"get_active_steam_account": lambda: None, "LEGACY_ACCOUNT_ID": "legacy"}
    matches = _bot_function("reservation_matches_cache", binding_namespace)
    namespace = {
        "load_funpay_orders": lambda: ledger,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "logging": logging,
        "reserved_asset_owners": lambda *_args: {},
        "load_voucher_reservations": lambda: {},
        "delivery_lock": lock,
        "load_verified_inventory_cache": lambda: (cache, "cache-b.json", None),
        "reservation_matches_cache": matches,
        "restore_reserved_assets": restore_reserved_assets,
    }
    restore = _bot_function("_restore_reservation_to_cache_locked", namespace)
    assert restore(reservation, ledger, "order-1") is None
    cache["steam_account"] = {"account_id": "A", "steam_id": STEAM_A}
    assert restore(reservation, ledger, "order-1")["games"]["game"]["card"] == ["101"]


def test_account_switch_waits_for_reservation_lock(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".test.lock", timeout=3)
    state = {"active": "A", "accounts": {"A": {"asf_bot": "A", "display_name": "A", "steam_id": STEAM_A}}}
    reserved = []
    waiting = threading.Event()
    result = []
    namespace = {
        "is_valid_account_id": lambda value: value in {"A", "B"},
        "LEGACY_ACCOUNT_ID": "legacy",
        "list_steam_accounts": lambda: ([{"account_id": "B", "steam_id": STEAM_B}], None),
        "asf_bots_info": lambda: (waiting.set() or {}, None),
        "SHARED_DATA_LOCK": lock,
        "migrate_legacy_steam_reservations": lambda _bots: None,
        "load_steam_accounts_state": lambda: state,
        "_steam_account_switch_blocker": lambda *_args: "есть резерв" if reserved else None,
        "save_json": lambda *_args: None,
        "STEAM_ACCOUNTS_FILE": "accounts.json",
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
    }
    select = _bot_function("select_steam_account", namespace)
    with lock:
        worker = threading.Thread(target=lambda: result.append(select("B")))
        worker.start()
        assert waiting.wait(1)
        reserved.append("101")
    worker.join(timeout=3)
    assert not worker.is_alive()
    assert result and not result[0][0]
    assert state["active"] == "A"


def test_switch_to_reservation_owner_is_allowed_only_without_inflight_delivery(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    record = {
        "status": "reserved",
        "reservation": {"account_id": "cisternamnesty", "steam_id": STEAM_A, "asset_ids": ["101"]},
    }
    namespace = {
        "funpay_orders_lock": lock,
        "load_funpay_orders": lambda: {"orders": {"order-1": record}},
        "load_voucher_reservations": lambda: {},
        "reserved_asset_owners": lambda _orders, _vouchers: {"101": "order-1"},
        "delivery_transport_condition": threading.Condition(),
        "active_delivery_transports": 0,
        "normalize_steam_id": normalize_steam_id,
        "logging": logging,
    }
    blocker = _bot_function("_steam_account_switch_blocker", namespace)
    assert blocker("cisternamnesty", STEAM_A) is None
    assert blocker("other", STEAM_B)
    record["status"] = "sending"
    assert blocker("cisternamnesty", STEAM_A)


def test_account_cache_wal_does_not_allow_arbitrary_paths(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".test.lock")
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"funpay_orders.json"}, lock=lock,
        allow_account_caches=True,
    )
    with pytest.raises(AssetReleaseTransactionError):
        journal.commit(uuid.uuid4().hex, {"../inventory_cache_other.json": {}})


def test_offline_backup_includes_each_account_cache(tmp_path):
    root = tmp_path / "runtime"
    root.mkdir()
    lock = InterProcessFileLock(root / ".test.lock")
    names = [account_cache_name("A", STEAM_A), account_cache_name("B", STEAM_B)]
    for name in names:
        (root / name).write_text('{"games": {}}', encoding="utf-8")
    backup = tmp_path / "backup"

    result = create_backup(root, backup, lock=lock)

    assert result["valid"] and verify_backup(backup)["valid"]
    for name in names:
        assert (backup / name).read_bytes() == (root / name).read_bytes()
