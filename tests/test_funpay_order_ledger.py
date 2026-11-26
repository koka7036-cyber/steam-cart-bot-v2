import multiprocessing
import ast
import copy
import json
import os
import threading
import uuid
from pathlib import Path
from unittest.mock import Mock

import pytest

from funpay_orders import (
    FunPayOrderLedgerError,
    load_funpay_order_ledger,
    load_voucher_reservations,
    load_voucher_database,
    filter_reserved_assets,
    _validate_funpay_order_ledger,
)
from asset_release_transactions import AssetReleaseTransactionError, AssetReleaseTransactionJournal
from shared_storage_lock import InterProcessFileLock


def _reserve_shared_asset_worker(data_dir, barrier, results, order_key):
    ledger_name = "funpay_orders.json"
    cache_name = "inventory_cache.json"
    lock = InterProcessFileLock(Path(data_dir) / ".shared-test.lock", timeout=8)
    journal = AssetReleaseTransactionJournal(
        data_dir, allowed_targets={ledger_name, cache_name}, lock=lock
    )
    barrier.wait()
    with lock:
        journal.recover_pending()
        ledger = json.loads((Path(data_dir) / ledger_name).read_text(encoding="utf-8"))
        cache = json.loads((Path(data_dir) / cache_name).read_text(encoding="utf-8"))
        if any(
            "1001" in {
                str(asset)
                for asset in (record.get("reservation") or {}).get("asset_ids", [])
            }
            for record in ledger["orders"].values()
        ):
            results.put("taken")
            return
        ledger["orders"][order_key] = {
            "status": "reserved",
            "reservation": {"asset_ids": ["1001"]},
        }
        cache["games"]["Game"]["Card"] = []
        cache["total_cards"] = 0
        journal.commit(
            uuid.uuid4().hex,
            {ledger_name: ledger, cache_name: cache},
        )
    results.put("reserved")


def _initialize_ledger_with_wal(ledger_path):
    lock = InterProcessFileLock(ledger_path.parent / ".initializer-test.lock", timeout=2)
    journal = AssetReleaseTransactionJournal(
        ledger_path.parent,
        allowed_targets={ledger_path.name},
        lock=lock,
    )
    return load_funpay_order_ledger(
        ledger_path,
        initialize=lambda initial: journal.commit(
            uuid.uuid4().hex,
            {ledger_path.name: initial},
        ),
    )


def _initialize_vouchers_with_wal(database_path):
    lock = InterProcessFileLock(database_path.parent / ".voucher-init.lock", timeout=3)
    journal = AssetReleaseTransactionJournal(
        database_path.parent,
        allowed_targets={database_path.name},
        lock=lock,
    )
    return load_voucher_reservations(
        database_path,
        initialize=lambda initial: journal.commit(
            uuid.uuid4().hex,
            {database_path.name: initial},
        ),
    )


def _commit_voucher_worker(data_dir, barrier, results, code):
    data_dir = Path(data_dir)
    lock = InterProcessFileLock(data_dir / ".voucher-concurrency.lock", timeout=8)
    journal = AssetReleaseTransactionJournal(
        data_dir, allowed_targets={"vouchers.json"}, lock=lock
    )
    barrier.wait()
    with lock:
        journal.recover_pending()
        database = json.loads((data_dir / "vouchers.json").read_text(encoding="utf-8"))
        cache = json.loads(
            (data_dir / "inventory_cache.json").read_text(encoding="utf-8")
        )
        available = filter_reserved_assets(
            cache, {}, database.get("vouchers", {})
        )
        selected = []
        for cards in available["games"].values():
            if len(cards) < 5:
                continue
            if any(not assets for assets in cards.values()):
                continue
            for assets in cards.values():
                selected.append(str(assets.pop(0)))
            break
        if len(selected) != 5:
            results.put(("no_stock", []))
            return
        database["vouchers"][code] = {
            "sets": 1,
            "used": False,
            "delivery_state": "sending",
            "reserved_asset_ids": selected,
        }
        journal.commit(
            uuid.uuid4().hex,
            {"vouchers.json": database},
        )
    results.put(("reserved", selected))


def _pause_after_voucher_replace(data_dir, replaced, keep_waiting):
    lock = InterProcessFileLock(Path(data_dir) / ".voucher-crash.lock", timeout=8)
    journal = AssetReleaseTransactionJournal(
        data_dir, allowed_targets={"vouchers.json"}, lock=lock
    )

    def wait_after_replace(_name):
        replaced.set()
        keep_waiting.wait(30)

    journal.commit(
        uuid.uuid4().hex,
        {
            "vouchers.json": {
                "admin_id": 42,
                "vouchers": {
                    "RESERVED": {
                        "sets": 1,
                        "used": False,
                        "delivery_state": "sending",
                        "reserved_asset_ids": ["11", "12", "13", "14", "15"],
                    }
                },
            }
        },
        after_file_replace=wait_after_replace,
    )


def test_loads_valid_funpay_order_ledger(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    expected = {
        "orders": {"fp-order-ABC123": {"status": "offer_sent"}},
        "refunds": {"ABC123": {"refunded_at": 123}},
    }
    ledger_path.write_text(json.dumps(expected), encoding="utf-8")

    assert load_funpay_order_ledger(ledger_path) == expected
    assert (tmp_path / ".funpay_orders.json.initialized").read_text(
        encoding="ascii"
    ) == "funpay-order-ledger-v1\n"


def test_missing_funpay_order_ledger_requires_wal_initializer(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"

    with pytest.raises(FunPayOrderLedgerError, match="WAL-инициализатора"):
        load_funpay_order_ledger(ledger_path)
    assert not ledger_path.exists()

    assert _initialize_ledger_with_wal(ledger_path) == {"orders": {}}
    assert json.loads(ledger_path.read_text(encoding="utf-8")) == {"orders": {}}
    assert (tmp_path / ".funpay_orders.json.initialized").is_file()


def test_bot_style_first_run_initialization_is_committed_through_wal(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    lock = InterProcessFileLock(tmp_path / ".test.lock", timeout=2)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"funpay_orders.json"}, lock=lock
    )

    loaded = load_funpay_order_ledger(
        ledger_path,
        initialize=lambda initial: journal.commit(
            "a" * 32, {"funpay_orders.json": initial}
        ),
    )

    assert loaded == {"orders": {}}
    assert journal.diagnose()["status"] == "completed"
    assert journal.diagnose()["files"][0]["state"] == "verified"
    assert (tmp_path / ".funpay_orders.json.initialized").is_file()


def test_missing_ledger_in_initialized_install_fails_closed(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    _initialize_ledger_with_wal(ledger_path)
    ledger_path.unlink()

    with pytest.raises(FunPayOrderLedgerError, match="инициализирован"):
        load_funpay_order_ledger(ledger_path)


def test_missing_ledger_with_legacy_runtime_data_is_not_first_run(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    legacy_file = tmp_path / "inventory_cache.json"
    legacy_file.write_text("{}", encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError, match="уже настроенной"):
        load_funpay_order_ledger(ledger_path, legacy_state_paths=(legacy_file,))

    assert not ledger_path.exists()
    assert not (tmp_path / ".funpay_orders.json.initialized").exists()


def test_valid_legacy_ledger_is_migrated_with_initialization_marker(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    expected = {"orders": {"old-order": {"status": "reserved"}}}
    ledger_path.write_text(json.dumps(expected), encoding="utf-8")

    assert load_funpay_order_ledger(ledger_path) == expected
    assert (tmp_path / ".funpay_orders.json.initialized").is_file()


def test_damaged_ledger_can_be_repaired_without_losing_initialization(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    _initialize_ledger_with_wal(ledger_path)
    ledger_path.write_text("{", encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError):
        load_funpay_order_ledger(ledger_path)

    expected = {"orders": {"fp-order-ABC123": {"status": "reserved"}}}
    ledger_path.write_text(json.dumps(expected), encoding="utf-8")
    assert load_funpay_order_ledger(ledger_path) == expected


def test_missing_voucher_database_requires_wal_initializer(tmp_path):
    database_path = tmp_path / "vouchers.json"

    with pytest.raises(FunPayOrderLedgerError, match="WAL-инициализатора"):
        load_voucher_reservations(database_path)
    assert not database_path.exists()

    assert _initialize_vouchers_with_wal(database_path) == {}
    assert json.loads(database_path.read_text(encoding="utf-8")) == {
        "admin_id": None,
        "vouchers": {},
    }
    assert (tmp_path / ".vouchers.json.initialized").is_file()


def test_deleted_voucher_database_fails_closed_after_initialization(tmp_path):
    database_path = tmp_path / "vouchers.json"
    _initialize_vouchers_with_wal(database_path)
    database_path.unlink()

    with pytest.raises(FunPayOrderLedgerError, match="инициализирована ранее"):
        load_voucher_reservations(database_path)


def test_missing_voucher_database_with_runtime_data_is_not_first_run(tmp_path):
    database_path = tmp_path / "vouchers.json"
    cache_path = tmp_path / "inventory_cache.json"
    cache_path.write_text("{}", encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError, match="уже настроенной"):
        load_voucher_reservations(database_path, legacy_state_paths=(cache_path,))

    assert not database_path.exists()


def test_valid_legacy_voucher_database_is_migrated(tmp_path):
    database_path = tmp_path / "vouchers.json"
    expected = {
        "admin_id": 123,
        "vouchers": {
            "CODE": {
                "delivery_state": "uncertain",
                "reserved_asset_ids": ["456"],
            }
        },
    }
    database_path.write_text(json.dumps(expected), encoding="utf-8")

    assert load_voucher_reservations(database_path) == expected["vouchers"]
    assert (tmp_path / ".vouchers.json.initialized").is_file()


@pytest.mark.parametrize("admin_id", [True, 0, -42, "42"])
def test_invalid_voucher_admin_id_fails_closed(tmp_path, admin_id):
    database_path = tmp_path / "vouchers.json"
    database_path.write_text(
        json.dumps({"admin_id": admin_id, "vouchers": {}}),
        encoding="utf-8",
    )

    with pytest.raises(FunPayOrderLedgerError, match="положительным Telegram user ID"):
        load_voucher_reservations(database_path)


def test_voucher_wal_recovers_reserved_assets_after_interrupted_commit(tmp_path):
    database_path = tmp_path / "vouchers.json"
    original = {
        "admin_id": 42,
        "vouchers": {
            "AVAILABLE": {"sets": 1, "used": False},
        },
    }
    database_path.write_text(json.dumps(original), encoding="utf-8")
    lock = InterProcessFileLock(tmp_path / ".voucher-recovery.lock", timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"vouchers.json"}, lock=lock
    )
    journal.commit(uuid.uuid4().hex, {"vouchers.json": original})
    reserved = {
        "admin_id": 42,
        "vouchers": {
            "AVAILABLE": {
                "sets": 1,
                "used": False,
                "delivery_state": "sending",
                "reserved_asset_ids": ["11", "12", "13", "14", "15"],
            },
        },
    }
    original_apply = journal._apply_pending
    journal._apply_pending = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        OSError("simulated interruption after intent")
    )
    try:
        with pytest.raises(OSError, match="simulated interruption"):
            journal.commit(uuid.uuid4().hex, {"vouchers.json": reserved})
    finally:
        journal._apply_pending = original_apply

    restarted = AssetReleaseTransactionJournal(
        tmp_path,
        allowed_targets={"vouchers.json"},
        lock=InterProcessFileLock(tmp_path / ".voucher-recovery.lock", timeout=3),
    )
    assert restarted.diagnose()["status"] == "recoverable"
    assert restarted.recover_pending()
    restored = load_voucher_reservations(database_path)
    assert restored["AVAILABLE"]["delivery_state"] == "sending"
    assert restored["AVAILABLE"]["reserved_asset_ids"] == ["11", "12", "13", "14", "15"]
    assert restarted.diagnose()["status"] == "completed"
    assert restarted.diagnose()["files"][0]["state"] == "verified"


def test_voucher_json_corruption_is_detected_and_never_rewritten_from_default(tmp_path):
    database_path = tmp_path / "vouchers.json"
    database_path.write_text(
        json.dumps(
            {
                "admin_id": 42,
                "vouchers": {
                    "USED": {
                        "sets": 1,
                        "used": False,
                        "delivery_state": "uncertain",
                        "reserved_asset_ids": ["11", "12", "13", "14", "15"],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    lock = InterProcessFileLock(tmp_path / ".voucher-corrupt.lock", timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"vouchers.json"}, lock=lock
    )
    journal.commit(
        uuid.uuid4().hex,
        {"vouchers.json": json.loads(database_path.read_text(encoding="utf-8"))},
    )
    database_path.write_text("{", encoding="utf-8")
    corrupted = database_path.read_bytes()

    assert journal.diagnose()["status"] == "integrity_mismatch"
    with pytest.raises(FunPayOrderLedgerError):
        load_voucher_reservations(database_path)
    assert database_path.read_bytes() == corrupted


def test_voucher_reservation_recovery_after_process_termination(tmp_path):
    database_path = tmp_path / "vouchers.json"
    database_path.write_text(
        json.dumps({"admin_id": 42, "vouchers": {}}), encoding="utf-8"
    )
    context = multiprocessing.get_context("spawn")
    replaced = context.Event()
    keep_waiting = context.Event()
    process = context.Process(
        target=_pause_after_voucher_replace,
        args=(str(tmp_path), replaced, keep_waiting),
    )
    process.start()
    assert replaced.wait(10)
    process.terminate()
    process.join(10)
    assert process.exitcode is not None

    lock = InterProcessFileLock(tmp_path / ".voucher-crash.lock", timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={"vouchers.json"}, lock=lock
    )
    assert journal.diagnose()["status"] == "recoverable"
    assert journal.recover_pending()
    reservations = load_voucher_reservations(database_path)
    assert reservations["RESERVED"]["delivery_state"] == "sending"
    assert reservations["RESERVED"]["reserved_asset_ids"] == [
        "11",
        "12",
        "13",
        "14",
        "15",
    ]


def test_two_processes_reserve_disjoint_voucher_assets_through_wal(tmp_path):
    (tmp_path / "inventory_cache.json").write_text(
        json.dumps(
            {
                "games": {
                    "Game": {
                        f"Card {index}": [
                            str(index * 2 + 1),
                            str(index * 2 + 2),
                        ]
                        for index in range(5)
                    }
                },
                "total_cards": 10,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "vouchers.json").write_text(
        json.dumps({"admin_id": 42, "vouchers": {}}), encoding="utf-8"
    )
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(
            target=_commit_voucher_worker,
            args=(str(tmp_path), barrier, results, f"CODE-{index}"),
        )
        for index in range(2)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("Concurrent voucher reservations deadlocked.")
        assert process.exitcode == 0

    outcomes = [results.get(timeout=3), results.get(timeout=3)]
    assert all(state == "reserved" for state, _ in outcomes)
    first, second = [set(assets) for _, assets in outcomes]
    assert len(first) == len(second) == 5
    assert first.isdisjoint(second)
    final_db = json.loads(
        (tmp_path / "vouchers.json").read_text(encoding="utf-8")
    )
    assert len(final_db["vouchers"]) == 2
    journal = AssetReleaseTransactionJournal(
        tmp_path,
        allowed_targets={"vouchers.json"},
        lock=InterProcessFileLock(
            tmp_path / ".voucher-concurrency.lock", timeout=3
        ),
    )
    assert journal.diagnose()["status"] == "completed"
    assert journal.diagnose()["files"][0]["state"] == "verified"


def test_bot_routes_voucher_writes_and_both_asset_selectors_through_wal_state():
    bot_source = (
        Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")
    assert "os.path.basename(DB_FILE)," in bot_source

    save_start = bot_source.index("def save_json(filename, data):")
    save_end = bot_source.index("\ndef ", save_start)
    save_json_source = bot_source[save_start:save_end]
    assert "os.path.normcase(os.path.abspath(DB_FILE)): os.path.basename(DB_FILE)" in save_json_source

    voucher_loader_start = bot_source.index("def load_voucher_database():")
    voucher_loader_end = bot_source.index("\ndef ", voucher_loader_start)
    voucher_loader = bot_source[voucher_loader_start:voucher_loader_end]
    assert "ASSET_RELEASE_JOURNAL.recover_pending()" in voucher_loader
    assert "initialize=lambda initial: ASSET_RELEASE_JOURNAL.commit(" in voucher_loader
    assert "os.path.basename(DB_FILE): initial" in voucher_loader

    selector_start = bot_source.index("def pick_cards_for_sets(")
    selector_end = bot_source.index("\ndef ", selector_start)
    selector = bot_source[selector_start:selector_end]
    assert "def pick_cards_for_sets(sets_needed, orders=None, vouchers=None):" in selector
    assert "cache_data, orders=orders, vouchers=vouchers" in selector
    assert "vouchers=load_voucher_reservations()" in bot_source
    assert "vouchers=current_db.get(\"vouchers\", {})" in bot_source


@pytest.mark.parametrize("contents", ["{", ""])
def test_corrupt_or_empty_funpay_order_ledger_fails_closed(tmp_path, contents):
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(contents, encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError):
        load_funpay_order_ledger(ledger_path)

    assert ledger_path.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    "contents",
    [
        '{"orders":{"existing":{"status":"reserved"}},"orders":{}}',
        '{"orders":{"existing":{"status":"reserved","status":"awaiting_input"}}}',
    ],
)
def test_duplicate_ledger_fields_cannot_hide_existing_orders(tmp_path, contents):
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(contents, encoding="utf-8")
    initializer = Mock()

    with pytest.raises(FunPayOrderLedgerError, match="повторяющиеся"):
        load_funpay_order_ledger(ledger_path, initialize=initializer)

    initializer.assert_not_called()
    assert ledger_path.read_text(encoding="utf-8") == contents


def test_existing_unreadable_ledger_is_not_initialized_as_missing(tmp_path, monkeypatch):
    ledger_path = tmp_path / "funpay_orders.json"
    initializer = Mock()
    monkeypatch.setattr(Path, "open", Mock(side_effect=FileNotFoundError))
    monkeypatch.setattr(Path, "lstat", Mock(return_value=object()))

    with pytest.raises(FunPayOrderLedgerError, match="существует, но недоступен"):
        load_funpay_order_ledger(ledger_path, initialize=initializer)

    initializer.assert_not_called()


def _isolated_reserve_funpay_order(ledger_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8-sig"
    )
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "reserve_funpay_order"
    )
    pick = Mock()
    namespace = {
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "_validate_funpay_order_ledger": _validate_funpay_order_ledger,
        "delivery_lock": threading.RLock(),
        "load_funpay_orders": lambda: load_funpay_order_ledger(ledger_path),
        "pick_cards_for_sets": pick,
        "load_voucher_reservations": Mock(return_value={}),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["reserve_funpay_order"], pick


@pytest.mark.parametrize("contents", ["", "{", '{"orders":{},"orders":{}}'])
def test_reservation_rejects_untrusted_persisted_ledger(tmp_path, contents):
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(contents, encoding="utf-8")
    record = {"status": "awaiting_input", "sets_total": 1}
    reserve, pick = _isolated_reserve_funpay_order(ledger_path)

    with pytest.raises(FunPayOrderLedgerError):
        reserve(record, {"orders": {"order": record}})

    pick.assert_not_called()
    assert ledger_path.read_text(encoding="utf-8") == contents


def test_reservation_rejects_invalid_supplied_ledger_even_if_it_compares_equal(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    record = {"status": "awaiting_input", "sets_total": 1}
    persisted = {
        "orders": {
            "order": record,
            "other": {"status": "reserved", "reservation": {"asset_ids": [1]}},
        }
    }
    ledger_path.write_text(json.dumps(persisted), encoding="utf-8")
    supplied = copy.deepcopy(persisted)
    supplied["orders"]["other"]["reservation"]["asset_ids"] = [True]
    assert supplied == persisted
    reserve, pick = _isolated_reserve_funpay_order(ledger_path)

    with pytest.raises(FunPayOrderLedgerError):
        reserve(supplied["orders"]["order"], supplied)

    pick.assert_not_called()


@pytest.mark.parametrize(
    "record",
    [
        {"status": "awaiting_input", "reservation": {"asset_ids": ["101"]}},
        {"status": "retry_required", "delivery_attempt_id": "attempt"},
        {"status": "review", "delivery_attempt_id": "attempt"},
        {"status": "offer_sent", "steam_trade_offer_id": "offer"},
    ],
)
def test_existing_or_previously_attempted_order_is_not_reserved_again(tmp_path, record):
    ledger_path = tmp_path / "funpay_orders.json"
    ledger = {"orders": {"order": record}}
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    reserve, pick = _isolated_reserve_funpay_order(ledger_path)

    success, _message = reserve(record, ledger)

    assert success is bool(record.get("reservation"))
    pick.assert_not_called()
    assert json.loads(ledger_path.read_text(encoding="utf-8")) == ledger


@pytest.mark.parametrize(
    "contents",
    [
        json.dumps([]),
        json.dumps({"orders": []}),
        json.dumps({"orders": {"fp-order-ABC123": None}}),
        json.dumps({"orders": {}, "refunds": []}),
        json.dumps({"orders": {"fp-order-ABC123": {"reservation": {"asset_ids": ["12", "12"]}}}}),
        json.dumps({"orders": {"fp-order-ABC123": {"reservation": {"asset_ids": [""]}}}}),
    ],
)
def test_invalid_funpay_order_ledger_structure_fails_closed(tmp_path, contents):
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(contents, encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError):
        load_funpay_order_ledger(ledger_path)


def test_recovers_after_corrupt_funpay_order_ledger_is_repaired(tmp_path):
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text("{", encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError):
        load_funpay_order_ledger(ledger_path)

    expected = {"orders": {"fp-order-ABC123": {"status": "reserved"}}}
    ledger_path.write_text(json.dumps(expected), encoding="utf-8")

    assert load_funpay_order_ledger(ledger_path) == expected


def test_fulfillment_paths_load_the_ledger_before_registering_or_sending():
    bot_source = (
        Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")

    loader_start = bot_source.index("def load_funpay_orders():")
    loader_end = bot_source.index("\ndef ", loader_start)
    loader = bot_source[loader_start:loader_end]
    assert "return load_funpay_order_ledger(" in loader
    assert "legacy_state_paths=(" in loader
    assert "FP_CONFIG_FILE" not in loader
    assert "load_json(FP_ORDERS_FILE" not in loader

    payment_start = bot_source.index("def register_funpay_payment(")
    payment_end = bot_source.index("\ndef register_funpay_refund(", payment_start)
    payment_registration = bot_source[payment_start:payment_end]
    assert payment_registration.index("data = load_funpay_orders()") < payment_registration.index(
        "record, created = register_payment("
    )

    input_start = bot_source.index("def record_funpay_buyer_input(")
    input_end = bot_source.index("\n\nMAX_FUNPAY_TEXT_ATTACHMENT_BYTES", input_start)
    buyer_input = bot_source[input_start:input_end]
    assert buyer_input.index("data = load_funpay_orders()") < buyer_input.index(
        "outcome, result_message, offer_id = offer_transport("
    )


def test_funpay_reservation_requires_verified_ledger_and_serializes_asset_selection():
    bot_source = (
        Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")
    reserve_start = bot_source.index("def reserve_funpay_order(")
    reserve_end = bot_source.index("\ndef ", reserve_start)
    reserve = bot_source[reserve_start:reserve_end]

    assert "def reserve_funpay_order(record, ledger_data):" in reserve
    assert "with delivery_lock:" in reserve
    assert "orders=orders" in reserve
    assert "ASSET_RELEASE_JOURNAL.commit(" in reserve
    assert "os.path.basename(FP_ORDERS_FILE): ledger_data" in reserve
    assert 'os.path.basename(inventory_cache_path(updated_cache["steam_account"])): updated_cache' in reserve


def test_bot_persistence_routes_wal_targets_through_wal_and_refund_is_paired():
    bot_source = (
        Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")
    save_start = bot_source.index("def save_json(filename, data):")
    save_end = bot_source.index("\ndef ", save_start)
    save_json_source = bot_source[save_start:save_end]
    assert "wal_target = wal_targets.get" in save_json_source
    assert "ASSET_RELEASE_JOURNAL.commit(" in save_json_source
    assert save_json_source.index("if wal_target is not None:") < save_json_source.index(
        "os.replace(temp_path, target)"
    )
    assert "initialize=lambda initial: ASSET_RELEASE_JOURNAL.commit(" in bot_source

    refund_start = bot_source.index("def register_funpay_refund(")
    refund_end = bot_source.index("\ndef ", refund_start)
    refund_source = bot_source[refund_start:refund_end]
    assert "restore_reservation_to_cache(" in refund_source
    assert "reservation, data, refund_key" in refund_source
    assert "os.path.basename(FP_ORDERS_FILE): data" in refund_source
    assert 'os.path.basename(inventory_cache_path(restored_cache["steam_account"])): restored_cache' in refund_source
    assert "ASSET_RELEASE_JOURNAL.commit(" in refund_source


def test_two_processes_cannot_reserve_the_same_asset_and_wal_remains_verified(tmp_path):
    (tmp_path / "funpay_orders.json").write_text(
        json.dumps({"orders": {}}), encoding="utf-8"
    )
    (tmp_path / "inventory_cache.json").write_text(
        json.dumps(
            {
                "games": {"Game": {"Card": ["1001"]}},
                "total_cards": 1,
            }
        ),
        encoding="utf-8",
    )
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(
            target=_reserve_shared_asset_worker,
            args=(str(tmp_path), barrier, results, f"order-{index}"),
        )
        for index in range(2)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("Concurrent asset reservations deadlocked.")
        assert process.exitcode == 0

    assert sorted([results.get(timeout=3), results.get(timeout=3)]) == [
        "reserved",
        "taken",
    ]
    ledger = json.loads(
        (tmp_path / "funpay_orders.json").read_text(encoding="utf-8")
    )
    assert len(ledger["orders"]) == 1
    assert json.loads(
        (tmp_path / "inventory_cache.json").read_text(encoding="utf-8")
    )["total_cards"] == 0
    journal = AssetReleaseTransactionJournal(
        tmp_path,
        allowed_targets={"funpay_orders.json", "inventory_cache.json"},
        lock=InterProcessFileLock(tmp_path / ".shared-test.lock", timeout=3),
    )
    diagnosis = journal.diagnose()
    assert diagnosis["status"] == "completed"
    assert all(item["state"] == "verified" for item in diagnosis["files"])


def test_interrupted_two_file_reservation_recovers_and_updates_both_checkpoints(
    tmp_path,
):
    ledger_name = "funpay_orders.json"
    cache_name = "inventory_cache.json"
    ledger_path = tmp_path / ledger_name
    cache_path = tmp_path / cache_name
    old_ledger = {"orders": {}}
    old_cache = {
        "games": {"Game": {"Card": ["1001"]}},
        "total_cards": 1,
    }
    ledger_path.write_text(json.dumps(old_ledger), encoding="utf-8")
    cache_path.write_text(json.dumps(old_cache), encoding="utf-8")
    lock = InterProcessFileLock(tmp_path / ".shared-test.lock", timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={ledger_name, cache_name}, lock=lock
    )
    updated_ledger = {
        "orders": {
            "order-1": {
                "status": "reserved",
                "reservation": {"asset_ids": ["1001"]},
            }
        }
    }
    updated_cache = {"games": {"Game": {"Card": []}}, "total_cards": 0}

    def interrupt_after_first_file(_name):
        raise OSError("simulated process interruption after first replace")

    with pytest.raises(OSError, match="simulated process interruption"):
        journal.commit(
            uuid.uuid4().hex,
            {ledger_name: updated_ledger, cache_name: updated_cache},
            after_file_replace=interrupt_after_first_file,
        )

    assert journal.diagnose()["status"] == "recoverable"
    assert journal.recover_pending()
    assert json.loads(ledger_path.read_text(encoding="utf-8")) == updated_ledger
    assert json.loads(cache_path.read_text(encoding="utf-8")) == updated_cache
    diagnosis = journal.diagnose()
    assert diagnosis["status"] == "completed"
    assert {item["name"] for item in diagnosis["files"]} == {
        ledger_name,
        cache_name,
    }
    assert all(item["state"] == "verified" for item in diagnosis["files"])

@pytest.mark.parametrize("marker_content", [None, b"invalid", b"funpay-order-ledger-v1\n"])
def test_read_only_ledger_validates_marker_without_repair(tmp_path, marker_content):
    ledger = tmp_path / "funpay_orders.json"
    ledger.write_text('{"orders": {}}', encoding="utf-8")
    marker = tmp_path / ".funpay_orders.json.initialized"
    if marker_content is not None:
        marker.write_bytes(marker_content)

    if marker_content == b"funpay-order-ledger-v1\n":
        assert load_funpay_order_ledger(ledger, read_only=True) == {"orders": {}}
    else:
        with pytest.raises(FunPayOrderLedgerError, match="Маркер инициализации"):
            load_funpay_order_ledger(ledger, read_only=True)

    assert (marker.read_bytes() if marker.exists() else None) == marker_content

@pytest.mark.parametrize("loader,filename", [
    (load_funpay_order_ledger, "funpay_orders.json"),
    (load_voucher_database, "vouchers.json"),
])
def test_account_cache_prevents_initializing_a_missing_ledger(tmp_path, loader, filename):
    from steam_accounts import account_cache_name

    cache = tmp_path / account_cache_name("stock-a", "76561198000012345")
    cache.write_text("{}", encoding="utf-8")
    initializer = Mock()
    ledger = tmp_path / filename

    with pytest.raises(FunPayOrderLedgerError, match="уже настроенной"):
        loader(ledger, initialize=initializer)

    initializer.assert_not_called()
    assert not ledger.exists()
    assert not ledger.with_name(f".{filename}.initialized").exists()


def test_wal_checkpoint_prevents_recreating_missing_ledger_without_marker(tmp_path):
    filename = "funpay_orders.json"
    path = tmp_path / filename
    lock = InterProcessFileLock(tmp_path / ".test-lock", timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={filename}, lock=lock,
    )
    journal.commit(uuid.uuid4().hex, {filename: {"orders": {}}})
    checkpoint = journal.path.read_bytes()
    path.unlink()  # Simulate file loss in this isolated runtime.

    with pytest.raises(AssetReleaseTransactionError, match="WAL"):
        load_funpay_order_ledger(
            path, initialize=lambda initial: journal.commit(uuid.uuid4().hex, {filename: initial}),
        )

    assert not path.exists()
    assert not (tmp_path / ".funpay_orders.json.initialized").exists()
    assert journal.path.read_bytes() == checkpoint
    assert journal.diagnose()["status"] == "integrity_mismatch"
