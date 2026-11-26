import ast
import json
import logging
import multiprocessing
import os
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import pytest

from delivery_reconciliation import DeliveryReconciliationError, reconcile_delivery
from shared_storage_lock import (
    InterProcessFileLock,
    SharedDataLockError,
    SharedThreadLock,
)


def _read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path, data):
    directory = os.path.dirname(path)
    fd, temp_path = tempfile.mkstemp(prefix=".lock-test-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _acquire_worker(lock_path, started, results, timeout):
    started.set()
    try:
        with InterProcessFileLock(lock_path, timeout=timeout):
            results.put("acquired")
    except SharedDataLockError:
        results.put("timeout")


def _hold_lock_worker(lock_path, ready, release):
    with InterProcessFileLock(lock_path, timeout=5):
        ready.set()
        release.wait(20)


def _reserve_asset_worker(lock_path, ledger_path, start_barrier, results):
    start_barrier.wait()
    with InterProcessFileLock(lock_path, timeout=5):
        ledger = _read_json(ledger_path)
        if "asset-1" in ledger["reserved_assets"]:
            results.put("conflict")
            return
        ledger["reserved_assets"]["asset-1"] = "order-1"
        _write_json(ledger_path, ledger)
        results.put("reserved")


def _increment_order_worker(lock_path, ledger_path, start_barrier, results):
    start_barrier.wait()
    with InterProcessFileLock(lock_path, timeout=5):
        ledger = _read_json(ledger_path)
        ledger["orders"]["order-1"]["updates"] += 1
        _write_json(ledger_path, ledger)
        results.put("updated")


def _resolve_order_worker(lock_path, ledger_path, start_barrier, results):
    start_barrier.wait()
    try:
        with InterProcessFileLock(lock_path, timeout=5):
            ledger = _read_json(ledger_path)
            reconcile_delivery(
                ledger,
                persist=lambda updated: _write_json(ledger_path, updated),
                order_key="order-1",
                outcome="success",
                admin_id=42,
                verified_buyer_id="12345",
                verified_steam_recipient_id="76561198000000000",
                offer_id="98765",
                reason="Verified in local process test.",
                confirmed=True,
                accepted=True,
                asset_owners={
                    "1001": "FunPay order-1",
                    "1002": "FunPay order-1",
                },
                inventory_cache={"games": {"Game": {"Card A": [], "Card B": []}}},
                operation_id=uuid.uuid4().hex,
                timestamp=1_700_000_100,
            )
        results.put("resolved")
    except DeliveryReconciliationError:
        results.put("already-resolved")


def _start_competing_processes(ctx, target, args, count=2):
    start_barrier = ctx.Barrier(count)
    results = ctx.Queue()
    processes = [
        ctx.Process(target=target, args=(*args, start_barrier, results))
        for _ in range(count)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(12)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("A child process deadlocked while accessing shared data.")
        assert process.exitcode == 0
    return [results.get(timeout=2) for _ in processes]


def _uncertain_ledger():
    return {
        "orders": {
            "order-1": {
                "key": "order-1",
                "funpay_order_number": "ORDER-1",
                "buyer": "Buyer",
                "buyer_id": "12345",
                "delivery_buyer_name": "buyer",
                "steam_partner_id": "76561198000000000",
                "status": "delivery_uncertain",
                "delivery_attempt_id": "attempt-1",
                "delivery_attempt_started_at": 1_700_000_000,
                "delivery_attempts": 1,
                "reservation": {
                    "asset_ids": ["1001", "1002"],
                    "asset_locations": [
                        {"game": "Game", "card": "Card A", "asset_id": "1001"},
                        {"game": "Game", "card": "Card B", "asset_id": "1002"},
                    ],
                },
            }
        }
    }


def test_read_only_lock_never_creates_a_missing_file_or_parent(tmp_path):
    lock_path = tmp_path / "missing" / "runtime.lock"

    with pytest.raises(FileNotFoundError):
        with InterProcessFileLock(lock_path, timeout=1, create=False):
            pass

    assert not lock_path.parent.exists()


def test_first_open_acquires_os_lock_before_initializing_file(tmp_path, monkeypatch):
    lock_path = tmp_path / ".test-lock"
    lock = InterProcessFileLock(lock_path, timeout=1)
    acquire = lock._acquire_os_lock
    sizes_at_acquire = []

    def observe_first_lock(handle, deadline):
        sizes_at_acquire.append(os.fstat(handle.fileno()).st_size)
        acquire(handle, deadline)

    monkeypatch.setattr(lock, "_acquire_os_lock", observe_first_lock)

    with lock:
        assert lock_path.stat().st_size == 1

    assert sizes_at_acquire == [0]
    assert lock_path.read_bytes() == b"\0"


def test_read_only_lock_does_not_initialize_an_empty_file(tmp_path):
    lock_path = tmp_path / "runtime.lock"
    lock_path.write_bytes(b"")

    with pytest.raises(SharedDataLockError, match="empty"):
        with InterProcessFileLock(lock_path, timeout=1, create=False):
            pass

    assert lock_path.read_bytes() == b""


def test_nested_lock_is_reentrant_and_lock_file_is_persistent(tmp_path):
    lock_path = tmp_path / ".bot.lock"
    lock = InterProcessFileLock(lock_path, timeout=1)

    with lock:
        with lock:
            with lock:
                assert lock_path.exists()

    assert lock_path.exists()


def test_nested_subsystem_locks_use_one_shared_process_lock(tmp_path):
    process_lock = InterProcessFileLock(tmp_path / ".bot.lock", timeout=1)
    order_lock = SharedThreadLock(process_lock)
    inventory_lock = SharedThreadLock(process_lock)

    with order_lock:
        with inventory_lock:
            with order_lock:
                assert (tmp_path / ".bot.lock").exists()


def test_lock_contention_between_processes_waits_then_continues(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    lock_path = str(tmp_path / ".bot.lock")
    started = ctx.Event()
    results = ctx.Queue()

    with InterProcessFileLock(lock_path, timeout=2):
        process = ctx.Process(
            target=_acquire_worker,
            args=(lock_path, started, results, 2),
        )
        process.start()
        assert started.wait(5)
        time.sleep(0.25)
        assert results.empty()

    process.join(8)
    assert process.exitcode == 0
    assert results.get(timeout=2) == "acquired"


def test_lock_timeout_fails_closed_in_waiting_process(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    lock_path = str(tmp_path / ".bot.lock")
    started = ctx.Event()
    results = ctx.Queue()

    with InterProcessFileLock(lock_path, timeout=2):
        process = ctx.Process(
            target=_acquire_worker,
            args=(lock_path, started, results, 0.25),
        )
        process.start()
        assert started.wait(5)
        process.join(5)

    assert process.exitcode == 0
    assert results.get(timeout=2) == "timeout"


def test_process_crash_releases_os_lock(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    lock_path = str(tmp_path / ".bot.lock")
    ready = ctx.Event()
    release = ctx.Event()
    owner = ctx.Process(target=_hold_lock_worker, args=(lock_path, ready, release))
    owner.start()
    assert ready.wait(5)
    owner.terminate()
    owner.join(5)
    assert owner.exitcode is not None

    with InterProcessFileLock(lock_path, timeout=2):
        assert os.path.exists(lock_path)


def test_two_processes_cannot_reserve_the_same_asset(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    lock_path = str(tmp_path / ".bot.lock")
    ledger_path = str(tmp_path / "ledger.json")
    with open(ledger_path, "w", encoding="utf-8") as handle:
        json.dump({"reserved_assets": {}}, handle)

    results = _start_competing_processes(
        ctx,
        _reserve_asset_worker,
        (lock_path, ledger_path),
    )

    assert sorted(results) == ["conflict", "reserved"]
    assert _read_json(ledger_path)["reserved_assets"] == {"asset-1": "order-1"}


def test_two_processes_serialize_changes_to_one_order(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    lock_path = str(tmp_path / ".bot.lock")
    ledger_path = str(tmp_path / "ledger.json")
    with open(ledger_path, "w", encoding="utf-8") as handle:
        json.dump({"orders": {"order-1": {"updates": 0}}}, handle)

    results = _start_competing_processes(
        ctx,
        _increment_order_worker,
        (lock_path, ledger_path),
    )

    assert results == ["updated", "updated"]
    assert _read_json(ledger_path)["orders"]["order-1"]["updates"] == 2


def test_two_processes_can_resolve_an_uncertain_order_only_once(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    lock_path = str(tmp_path / ".bot.lock")
    ledger_path = str(tmp_path / "ledger.json")
    with open(ledger_path, "w", encoding="utf-8") as handle:
        json.dump(_uncertain_ledger(), handle)

    results = _start_competing_processes(
        ctx,
        _resolve_order_worker,
        (lock_path, ledger_path),
    )

    assert results == ["resolved", "resolved"]
    ledger = _read_json(ledger_path)
    assert ledger["orders"]["order-1"]["status"] == "completed"
    assert ledger["orders"]["order-1"]["reservation"] is None
    assert ledger["orders"]["order-1"]["delivered_asset_ids"] == ["1001", "1002"]
    assert len(ledger["delivery_admin_audit"]) == 1
    assert ledger["delivery_admin_audit_head"] == ledger["delivery_admin_audit"][0]["entry_hash"]


def test_thread_contention_is_serialized_with_the_same_lock(tmp_path):
    lock = InterProcessFileLock(tmp_path / ".bot.lock", timeout=3)
    counter = {"value": 0}

    def increment():
        for _ in range(25):
            with lock:
                current = counter["value"]
                time.sleep(0.001)
                counter["value"] = current + 1

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _index: increment(), range(8)))

    assert counter["value"] == 200


def test_bot_runtime_json_reads_writes_and_critical_mutexes_share_the_lock():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8"
    )
    load_start = source.index("def load_json(")
    save_start = source.index("def save_json(", load_start)
    config_update_start = source.index("def update_funpay_config(", save_start)
    load_json = source[load_start:save_start]
    save_json = source[save_start:config_update_start]

    assert 'os.path.join(DATA_DIR, ".steam-cart-bot.lock")' in source
    assert "with SHARED_DATA_LOCK:" in load_json
    assert "with SHARED_DATA_LOCK:" in save_json
    assert "delivery_lock = SharedThreadLock(SHARED_DATA_LOCK)" in source
    assert "funpay_orders_lock = SharedThreadLock(SHARED_DATA_LOCK)" in source


def _isolated_bot_load_json():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8"
    )
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "load_json"
    )

    class Journal:
        @staticmethod
        def recover_pending():
            return None

    namespace = {
        "SHARED_DATA_LOCK": nullcontext(),
        "ASSET_RELEASE_JOURNAL": Journal(),
        "os": os,
        "json": json,
        "logging": logging,
    }
    exec(
        compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"),
        namespace,
    )
    return namespace["load_json"]


def test_bot_json_load_uses_default_only_when_file_is_missing(tmp_path):
    load_json = _isolated_bot_load_json()
    target = tmp_path / "settings.json"
    default = {"enabled": False}

    assert load_json(str(target), default) is default


def test_bot_json_load_does_not_hide_corruption_or_read_errors(tmp_path):
    load_json = _isolated_bot_load_json()
    malformed = tmp_path / "malformed.json"
    malformed.write_text('{"enabled":', encoding="utf-8")
    unreadable = tmp_path / "directory.json"
    unreadable.mkdir()

    with pytest.raises(json.JSONDecodeError):
        load_json(str(malformed), {})
    with pytest.raises(OSError):
        load_json(str(unreadable), {})
