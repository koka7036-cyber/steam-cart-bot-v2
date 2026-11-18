from __future__ import annotations

import copy
import json
import multiprocessing
import uuid
from pathlib import Path

import pytest

from asset_release import build_asset_release_updates, validate_asset_release_audit
from asset_release_transactions import (
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from delivery_lifecycle import (
    begin_delivery_attempt,
    complete_delivery_attempt,
    recover_interrupted_delivery,
)
from delivery_reconciliation import (
    DeliveryReconciliationError,
    list_unresolved_deliveries,
    reconcile_delivery,
    validate_admin_audit_log,
)
from funpay_orders import (
    _validate_funpay_order_ledger,
    filter_reserved_assets,
    load_funpay_order_ledger,
    load_voucher_reservations,
    register_payment,
    reserved_asset_owners,
    restore_reserved_assets,
)
from shared_storage_lock import InterProcessFileLock


ADMIN_ID = 42
LOCK_NAME = ".shared-test.lock"
LEDGER_NAME = "funpay_orders.json"
VOUCHERS_NAME = "vouchers.json"
CACHE_NAME = "inventory_cache.json"
TARGETS = {LEDGER_NAME, VOUCHERS_NAME, CACHE_NAME}
ORDER_SUCCESS = "fp-order-ABCD1234"
ORDER_UNCERTAIN = "fp-order-EFGH5678"
VOUCHER_CODE = "TEST-CODE"


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _initialize_runtime(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / ".funpay_orders.json.initialized").write_bytes(
        b"funpay-order-ledger-v1\n"
    )
    (data_dir / ".vouchers.json.initialized").write_bytes(
        b"voucher-reservations-v1\n"
    )
    _write_json(data_dir / LEDGER_NAME, {"orders": {}, "refunds": {}})
    _write_json(
        data_dir / VOUCHERS_NAME,
        {
            "admin_id": ADMIN_ID,
            "vouchers": {
                VOUCHER_CODE: {
                    "sets": 1,
                    "used": False,
                    "delivery_state": None,
                }
            },
        },
    )
    _write_json(
        data_dir / CACHE_NAME,
        {
            "games": {
                "Test Game": {
                    "Card 1": ["1001"],
                    "Card 2": ["1002"],
                    "Card 3": ["1003"],
                }
            },
            "total_cards": 3,
            "updated_at": 1_800_000_000,
        },
    )
    harness = _Runtime(data_dir)
    with harness.lock:
        harness.commit(
            {
                LEDGER_NAME: harness.ledger,
                VOUCHERS_NAME: harness.vouchers,
                CACHE_NAME: harness.cache,
            }
        )
    return harness


class _Runtime:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.lock = InterProcessFileLock(data_dir / LOCK_NAME, timeout=5)
        self.journal = AssetReleaseTransactionJournal(
            data_dir, allowed_targets=TARGETS, lock=self.lock
        )

    @property
    def ledger(self):
        return _read_json(self.data_dir / LEDGER_NAME)

    @property
    def vouchers(self):
        return _read_json(self.data_dir / VOUCHERS_NAME)

    @property
    def cache(self):
        return _read_json(self.data_dir / CACHE_NAME)

    def commit(self, updates):
        self.journal.commit(uuid.uuid4().hex, updates)

    def create_order(self, node_id: str, buyer: str, text: str, buyer_id: str):
        ledger = self.ledger
        record, created = register_payment(
            ledger["orders"],
            node_id=node_id,
            buyer=buyer,
            text=text,
            sets_per_item=1,
            quantity=1,
            buyer_id=buyer_id,
        )
        if created:
            record["delivery_buyer_name"] = buyer.casefold()
            record["steam_partner_id"] = (
                "76561198000000001"
                if record["key"] == ORDER_SUCCESS
                else "76561198000000002"
            )
            self.commit({LEDGER_NAME: ledger})
        return copy.deepcopy(record), created

    def reserve_order(self, order_key: str):
        with self.lock:
            self.journal.recover_pending()
            ledger = self.ledger
            vouchers = self.vouchers
            cache = self.cache
            order = ledger["orders"][order_key]
            available = filter_reserved_assets(
                cache, ledger["orders"], vouchers["vouchers"]
            )
            selected = None
            location = None
            for game, cards in available["games"].items():
                for card, assets in cards.items():
                    if assets:
                        selected = str(assets[0])
                        location = {
                            "game": game,
                            "card": card,
                            "asset_id": selected,
                        }
                        break
                if selected:
                    break
            if selected is None:
                raise AssertionError("No unreserved test asset is available.")
            order["reservation"] = {
                "asset_ids": [selected],
                "asset_locations": [location],
            }
            order["status"] = "reserved"
            cache["games"][location["game"]][location["card"]].remove(selected)
            cache["total_cards"] -= 1
            self.commit({LEDGER_NAME: ledger, CACHE_NAME: cache})
            return selected

    def reserve_voucher(self, asset_id: str):
        with self.lock:
            self.journal.recover_pending()
            ledger = self.ledger
            vouchers = self.vouchers
            available = filter_reserved_assets(
                self.cache, ledger["orders"], vouchers["vouchers"]
            )
            available_ids = {
                str(item)
                for cards in available["games"].values()
                for assets in cards.values()
                for item in assets
            }
            assert asset_id in available_ids
            voucher = vouchers["vouchers"][VOUCHER_CODE]
            voucher.update(
                {
                    "delivery_state": "sending",
                    "reserved_asset_ids": [asset_id],
                    "delivery_chat_id": "telegram-buyer-3",
                    "steam_partner_id": "76561198000000003",
                }
            )
            self.commit({VOUCHERS_NAME: vouchers})


def _attempt(record):
    return begin_delivery_attempt(
        record,
        state_field="status",
        allowed_states={"reserved"},
        recipient_field="steam_partner_id",
        recipient_id=record["steam_partner_id"],
        asset_ids_field="reservation.asset_ids",
        buyer_field="buyer_id",
        buyer_id=record["buyer_id"],
    )


def _start_transport_complete_and_persist(
    runtime: _Runtime, order_key: str, transport
):
    with runtime.lock:
        runtime.journal.recover_pending()
        ledger = runtime.ledger
        record = ledger["orders"][order_key]
        attempt_id = _attempt(record)
        if attempt_id is None:
            return "duplicate"
        runtime.commit({LEDGER_NAME: ledger})

    outcome, offer_id = transport(
        record["steam_partner_id"],
        list(record["reservation"]["asset_ids"]),
    )

    with runtime.lock:
        ledger = runtime.ledger
        record = ledger["orders"][order_key]
        state = complete_delivery_attempt(
            record,
            state_field="status",
            attempt_id=attempt_id,
            outcome=outcome,
            offer_id=offer_id,
            sent_state="offer_sent",
            uncertain_state="delivery_uncertain",
            failed_state="retry_required",
            created_unconfirmed_state="offer_pending_confirmation",
            asset_ids_field="reservation.asset_ids",
        )
        runtime.commit({LEDGER_NAME: ledger})
        return state


def _admin_reconcile(
    runtime: _Runtime,
    order_key: str,
    *,
    outcome: str,
    offer_id: str | None,
    operation_id: str,
):
    with runtime.lock:
        runtime.journal.recover_pending()
        ledger = runtime.ledger
        vouchers = runtime.vouchers["vouchers"]
        cache = runtime.cache
        owners = reserved_asset_owners(ledger["orders"], vouchers)
        record = ledger["orders"][order_key]
        event = reconcile_delivery(
            ledger,
            persist=lambda staged: runtime.commit({LEDGER_NAME: staged}),
            order_key=order_key,
            outcome=outcome,
            admin_id=ADMIN_ID,
            verified_buyer_id=record["buyer_id"],
            verified_steam_recipient_id=record["steam_partner_id"],
            offer_id=offer_id,
            reason="Подтверждено ручной проверкой в тестовом Steam-сценарии.",
            confirmed=True,
            accepted=outcome in {"success", "confirm_sent"},
            asset_owners=owners,
            inventory_cache=cache,
            operation_id=operation_id,
            timestamp=1_800_000_100,
        )
        return event


def test_isolated_order_delivery_recovery_reconciliation_and_asset_release(tmp_path):
    runtime = _initialize_runtime(tmp_path / "runtime")

    successful, created = runtime.create_order(
        "chat-1", "Buyer One", "Order ABCD1234", "10001"
    )
    assert created is True
    repeated, created = runtime.create_order(
        "chat-1", "Buyer One", "Order ABCD1234", "10001"
    )
    assert created is False
    assert repeated["key"] == successful["key"] == ORDER_SUCCESS

    uncertain, created = runtime.create_order(
        "chat-2", "Buyer Two", "Order EFGH5678", "10002"
    )
    assert created is True
    success_asset = runtime.reserve_order(ORDER_SUCCESS)
    uncertain_asset = runtime.reserve_order(ORDER_UNCERTAIN)
    voucher_asset = "1003"
    runtime.reserve_voucher(voucher_asset)
    assert len({success_asset, uncertain_asset, voucher_asset}) == 3
    no_stock, created = runtime.create_order(
        "chat-3", "Buyer Three", "Order IJKL9012", "10003"
    )
    assert created is True
    with pytest.raises(AssertionError, match="No unreserved test asset"):
        runtime.reserve_order(no_stock["key"])

    transport_calls = []

    def mock_success_transport(recipient, assets):
        transport_calls.append((recipient, list(assets)))
        return "sent", "700000001"

    assert (
        _start_transport_complete_and_persist(
            runtime, ORDER_SUCCESS, mock_success_transport
        )
        == "offer_sent"
    )
    assert (
        _start_transport_complete_and_persist(
            runtime, ORDER_SUCCESS, mock_success_transport
        )
        == "duplicate"
    )
    assert len(transport_calls) == 1
    _admin_reconcile(
        runtime,
        ORDER_SUCCESS,
        outcome="success",
        offer_id="700000001",
        operation_id="a" * 32,
    )
    success_record = runtime.ledger["orders"][ORDER_SUCCESS]
    assert success_record["status"] == "completed"
    assert success_record["reservation"] is None
    assert success_record["delivered_asset_ids"] == [success_asset]

    crash_calls = []

    def mock_crash_after_start(_recipient, _assets):
        crash_calls.append("called")
        raise SystemExit("simulated process termination after send began")

    with pytest.raises(SystemExit, match="simulated process termination"):
        _start_transport_complete_and_persist(
            runtime, ORDER_UNCERTAIN, mock_crash_after_start
        )
    assert crash_calls == ["called"]
    assert runtime.ledger["orders"][ORDER_UNCERTAIN]["status"] == "sending"

    restarted = _Runtime(runtime.data_dir)
    with restarted.lock:
        restarted.journal.recover_pending()
        ledger = restarted.ledger
        uncertain_record = ledger["orders"][ORDER_UNCERTAIN]
        assert recover_interrupted_delivery(
            uncertain_record,
            state_field="status",
            uncertain_state="delivery_uncertain",
        )
        restarted.commit({LEDGER_NAME: ledger})

    unresolved = list_unresolved_deliveries(restarted.ledger)
    assert any(
        item["order_key"] == ORDER_UNCERTAIN
        and item["status"] == "delivery_uncertain"
        and item["asset_ids"] == [uncertain_asset]
        for item in unresolved
    )
    retry_calls = []
    assert (
        _start_transport_complete_and_persist(
            restarted,
            ORDER_UNCERTAIN,
            lambda *_args: retry_calls.append("sent") or ("sent", "700000002"),
        )
        == "duplicate"
    )
    assert retry_calls == []

    _admin_reconcile(
        restarted,
        ORDER_UNCERTAIN,
        outcome="failed",
        offer_id=None,
        operation_id="b" * 32,
    )
    failed_ledger = restarted.ledger
    failed_record = failed_ledger["orders"][ORDER_UNCERTAIN]
    assert failed_record["status"] == "delivery_failed_review"
    assert failed_record["reservation"]["asset_ids"] == [uncertain_asset]

    owners = reserved_asset_owners(
        failed_ledger["orders"], restarted.vouchers["vouchers"]
    )
    new_ledger, new_cache, release_event = build_asset_release_updates(
        failed_ledger,
        restarted.cache,
        order_key=ORDER_UNCERTAIN,
        vouchers=restarted.vouchers["vouchers"],
        asset_owners=owners,
        confirmed_inventory_asset_ids=[uncertain_asset],
        admin_id=ADMIN_ID,
        configured_admin_id=ADMIN_ID,
        chat_id=ADMIN_ID,
        chat_type="private",
        reason="Активы вручную подтверждены в доступном тестовом инвентаре.",
        explicit_release=True,
        restore_assets=restore_reserved_assets,
        transaction_id="c" * 32,
        timestamp=1_800_000_200,
    )
    with restarted.lock:
        restarted.commit(
            {
                LEDGER_NAME: new_ledger,
                CACHE_NAME: new_cache,
            }
        )

    final_ledger = restarted.ledger
    final_vouchers = restarted.vouchers["vouchers"]
    final_cache = restarted.cache
    assert final_ledger["orders"][ORDER_UNCERTAIN]["status"] == (
        "delivery_failed_assets_released"
    )
    assert final_ledger["orders"][ORDER_UNCERTAIN]["reservation"] is None
    assert uncertain_asset in final_cache["games"]["Test Game"]["Card 2"]
    assert final_vouchers[VOUCHER_CODE]["reserved_asset_ids"] == [voucher_asset]
    assert reserved_asset_owners(
        final_ledger["orders"], final_vouchers
    ) == {
        success_asset: f"FunPay {ORDER_SUCCESS}",
        voucher_asset: f"код {VOUCHER_CODE}",
    }
    assert release_event["transaction_id"] == "c" * 32
    assert release_event["asset_ids"] == [uncertain_asset]
    assert final_ledger["delivery_admin_audit"][0]["offer_id"] == "700000001"
    assert final_ledger["delivery_admin_audit"][1]["new_state"] == (
        "delivery_failed_review"
    )
    validate_admin_audit_log(final_ledger)
    validate_asset_release_audit(final_ledger)
    _validate_funpay_order_ledger(final_ledger)
    assert restarted.journal.diagnose()["status"] == "completed"
    assert all(
        item["state"] == "verified"
        for item in restarted.journal.diagnose()["files"]
    )
    assert load_funpay_order_ledger(
        restarted.data_dir / LEDGER_NAME
    ) == final_ledger
    assert load_voucher_reservations(
        restarted.data_dir / VOUCHERS_NAME
    ) == final_vouchers

    with pytest.raises(DeliveryReconciliationError, match="уже разрешён"):
        _admin_reconcile(
            restarted,
            ORDER_UNCERTAIN,
            outcome="failed",
            offer_id=None,
            operation_id="d" * 32,
        )


def _concurrent_order_reservation_worker(data_dir, barrier, result_queue, order_key):
    runtime = _Runtime(Path(data_dir))
    barrier.wait()
    try:
        asset_id = runtime.reserve_order(order_key)
    except AssertionError:
        result_queue.put(None)
    else:
        result_queue.put(asset_id)


def test_concurrent_orders_get_distinct_assets_through_shared_wal_lock(tmp_path):
    runtime = _initialize_runtime(tmp_path / "runtime")
    for index, key in enumerate(("fp-order-ABCD1234", "fp-order-EFGH5678")):
        runtime.create_order(
            f"chat-{index}",
            f"Buyer {index}",
            f"Order {key.rsplit('-', 1)[-1]}",
            str(10001 + index),
        )

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(
            target=_concurrent_order_reservation_worker,
            args=(str(runtime.data_dir), barrier, results, key),
        )
        for key in ("fp-order-ABCD1234", "fp-order-EFGH5678")
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("Concurrent reservations deadlocked.")
        assert process.exitcode == 0

    asset_ids = [results.get(timeout=3), results.get(timeout=3)]
    assert all(asset_ids)
    assert len(set(asset_ids)) == 2
    owners = reserved_asset_owners(
        runtime.ledger["orders"], runtime.vouchers["vouchers"]
    )
    assert set(asset_ids).issubset(owners)
    assert runtime.journal.diagnose()["status"] == "completed"


def test_corrupt_wal_blocks_integrated_reservation_without_repairing_data(tmp_path):
    runtime = _initialize_runtime(tmp_path / "runtime")
    runtime.create_order("chat-1", "Buyer One", "Order ABCD1234", "10001")
    wal_path = runtime.data_dir / "asset_release_transactions.json"
    wal_path.write_text("{broken", encoding="utf-8")
    before = {
        name: (runtime.data_dir / name).read_bytes()
        for name in (LEDGER_NAME, VOUCHERS_NAME, CACHE_NAME, wal_path.name)
    }

    with pytest.raises(AssetReleaseTransactionError):
        runtime.reserve_order(ORDER_SUCCESS)

    assert {
        name: (runtime.data_dir / name).read_bytes()
        for name in (LEDGER_NAME, VOUCHERS_NAME, CACHE_NAME, wal_path.name)
    } == before
