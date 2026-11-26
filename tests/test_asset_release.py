import copy
import json
import multiprocessing
import os
import uuid

import pytest

import asset_release_transactions
from asset_release import (
    AssetReleaseError,
    build_asset_release_updates,
    preview_asset_release,
    validate_asset_release_audit,
)
from asset_release_transactions import (
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from delivery_lifecycle import begin_delivery_attempt
from delivery_reconciliation import record_refund_verification, reconcile_delivery
from funpay_orders import (
    FunPayOrderLedgerError,
    _validate_funpay_order_ledger,
    reserved_asset_owners,
    restore_reserved_assets,
)
from shared_storage_lock import InterProcessFileLock


ORDER_KEY = "fp-order-ABC123"
ADMIN_ID = 42
ASSET_IDS = ["1001", "1002"]
LOCK_NAME = ".test-shared.lock"
LEDGER_NAME = "funpay_orders.json"
CACHE_NAME = "inventory_cache.json"


def _inventory_cache():
    return {"games": {"Game": {"Card A": [], "Card B": []}}, "total_cards": 0}


def _failed_ledger():
    ledger = {
        "orders": {
            ORDER_KEY: {
                "key": ORDER_KEY,
                "funpay_order_number": "ABC123",
                "buyer": "Buyer Name",
                "buyer_id": "12345",
                "delivery_buyer_name": "buyer name",
                "steam_partner_id": "76561198000000000",
                "status": "delivery_uncertain",
                "delivery_attempt_id": "attempt-1",
                "delivery_attempt_started_at": 1_700_000_000,
                "delivery_attempts": 1,
                "reservation": {
                    "asset_ids": list(ASSET_IDS),
                    "asset_locations": [
                        {"game": "Game", "card": "Card A", "asset_id": "1001"},
                        {"game": "Game", "card": "Card B", "asset_id": "1002"},
                    ],
                },
            }
        }
    }
    reconcile_delivery(
        ledger,
        persist=lambda updated: None,
        order_key=ORDER_KEY,
        outcome="failed",
        admin_id=ADMIN_ID,
        verified_buyer_id="12345",
        verified_steam_recipient_id="76561198000000000",
        offer_id=None,
        reason="В Steam проверено отсутствие созданного предложения.",
        confirmed=True,
        asset_owners={asset_id: f"FunPay {ORDER_KEY}" for asset_id in ASSET_IDS},
        inventory_cache=_inventory_cache(),
        operation_id="1" * 32,
        timestamp=1_700_000_100,
    )
    return ledger


def _build(
    ledger=None,
    cache=None,
    *,
    order_key=ORDER_KEY,
    vouchers=None,
    owners=None,
    confirmed=None,
    admin_id=ADMIN_ID,
    configured_admin_id=ADMIN_ID,
    chat_id=ADMIN_ID,
    chat_type="private",
    explicit_release=True,
    reason="Проверено в доступном Steam-инвентаре.",
    transaction_id="2" * 32,
    release_mode="delivery_failed",
):
    ledger = copy.deepcopy(_failed_ledger() if ledger is None else ledger)
    cache = copy.deepcopy(_inventory_cache() if cache is None else cache)
    vouchers = {} if vouchers is None else vouchers
    owners = (
        {asset_id: f"FunPay {ORDER_KEY}" for asset_id in ASSET_IDS}
        if owners is None
        else owners
    )
    return build_asset_release_updates(
        ledger,
        cache,
        order_key=order_key,
        vouchers=vouchers,
        asset_owners=owners,
        confirmed_inventory_asset_ids=list(ASSET_IDS) if confirmed is None else confirmed,
        admin_id=admin_id,
        configured_admin_id=configured_admin_id,
        chat_id=chat_id,
        chat_type=chat_type,
        reason=reason,
        explicit_release=explicit_release,
        restore_assets=restore_reserved_assets,
        transaction_id=transaction_id,
        timestamp=1_700_000_200,
        release_mode=release_mode,
    )


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def _read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _worker_release(data_dir, barrier, results):
    ledger_path = os.path.join(data_dir, LEDGER_NAME)
    cache_path = os.path.join(data_dir, CACHE_NAME)
    lock = InterProcessFileLock(os.path.join(data_dir, LOCK_NAME), timeout=10)
    journal = AssetReleaseTransactionJournal(
        data_dir, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )
    barrier.wait()
    try:
        with lock:
            journal.recover_pending()
            ledger = _read_json(ledger_path)
            cache = _read_json(cache_path)
            vouchers = {}
            owners = reserved_asset_owners(ledger["orders"], vouchers)
            new_ledger, new_cache, _ = build_asset_release_updates(
                ledger,
                cache,
                order_key=ORDER_KEY,
                vouchers=vouchers,
                asset_owners=owners,
                confirmed_inventory_asset_ids=list(ASSET_IDS),
                admin_id=ADMIN_ID,
                configured_admin_id=ADMIN_ID,
                chat_id=ADMIN_ID,
                chat_type="private",
                reason="Verified manually in Steam.",
                explicit_release=True,
                restore_assets=restore_reserved_assets,
            )
            journal.commit(
                uuid.uuid4().hex,
                {LEDGER_NAME: new_ledger, CACHE_NAME: new_cache},
            )
        results.put("released")
    except (AssetReleaseError, AssetReleaseTransactionError, FunPayOrderLedgerError):
        results.put("rejected")


def _crash_after_first_replace(data_dir, ready, wait_forever):
    lock = InterProcessFileLock(os.path.join(data_dir, LOCK_NAME), timeout=10)
    journal = AssetReleaseTransactionJournal(
        data_dir, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )

    def stop_after_replace(_name):
        ready.set()
        wait_forever.wait(30)

    ledger = _read_json(os.path.join(data_dir, LEDGER_NAME))
    cache = _read_json(os.path.join(data_dir, CACHE_NAME))
    updated_ledger, updated_cache, event = _build(ledger, cache)
    journal.commit(
        event["transaction_id"],
        {LEDGER_NAME: updated_ledger, CACHE_NAME: updated_cache},
        after_file_replace=stop_after_replace,
    )


def test_release_restores_exact_set_and_writes_immutable_hash_chain_audit():
    old_ledger = _failed_ledger()
    old_record = copy.deepcopy(old_ledger["orders"][ORDER_KEY])

    ledger, cache, event = _build(old_ledger)

    record = ledger["orders"][ORDER_KEY]
    assert record["status"] == "delivery_failed_assets_released"
    assert record["reservation"] is None
    assert record["delivery_assets_released"] == ASSET_IDS
    assert record["delivery_asset_release_operation_id"] == event["transaction_id"]
    assert record["delivery_attempt_id"] == old_record["delivery_attempt_id"]
    assert record["buyer_id"] == old_record["buyer_id"]
    assert record["steam_partner_id"] == old_record["steam_partner_id"]
    assert cache["games"]["Game"]["Card A"] == ["1001"]
    assert cache["games"]["Game"]["Card B"] == ["1002"]
    assert event["old_state"] == "delivery_failed_review"
    assert event["admin_telegram_id"] == ADMIN_ID
    assert event["reason"] == "Проверено в доступном Steam-инвентаре."
    validate_asset_release_audit(ledger)
    _validate_funpay_order_ledger(ledger)


def test_read_only_preview_checks_admin_and_does_not_mutate_data():
    ledger = _failed_ledger()
    before = copy.deepcopy(ledger)
    preview = preview_asset_release(
        ledger,
        order_key=ORDER_KEY,
        admin_id=ADMIN_ID,
        configured_admin_id=ADMIN_ID,
        chat_id=ADMIN_ID,
        chat_type="private",
        vouchers={},
        asset_owners={asset_id: f"FunPay {ORDER_KEY}" for asset_id in ASSET_IDS},
        confirmed_inventory_asset_ids=list(ASSET_IDS),
        inventory_cache=_inventory_cache(),
    )
    assert preview["asset_ids"] == ASSET_IDS
    assert ledger == before


@pytest.mark.parametrize(
    "overrides",
    [
        {"admin_id": 41},
        {"configured_admin_id": 41},
        {"chat_id": -100},
        {"chat_type": "group"},
        {"explicit_release": False},
        {"order_key": "missing-order"},
        {"confirmed": ["1001"]},
        {"confirmed": ["1001", "1001"]},
        {"owners": {"1001": f"FunPay {ORDER_KEY}", "1002": "FunPay other"}},
        {"reason": " "},
        {"reason": "x" * 501},
    ],
)
def test_release_rejects_invalid_authority_or_incomplete_confirmation(overrides):
    with pytest.raises(AssetReleaseError):
        _build(**overrides)


@pytest.mark.parametrize("status", ["completed", "sending", "delivery_uncertain", "uncertain"])
def test_release_rejects_disallowed_status(status):
    ledger = _failed_ledger()
    ledger["orders"][ORDER_KEY]["status"] = status
    with pytest.raises(AssetReleaseError, match="delivery_failed_review"):
        _build(ledger)


def test_release_rejects_cached_assets_and_conflicting_reservations():
    cache = _inventory_cache()
    cache["games"]["Game"]["Card A"].append("1001")
    with pytest.raises(AssetReleaseError, match="кэше"):
        _build(cache=cache)

    other_ledger = _failed_ledger()
    other_ledger["orders"]["another"] = {
        "key": "another",
        "status": "reserved",
        "reservation": {"asset_ids": ["1001"]},
    }
    with pytest.raises(AssetReleaseError):
        _build(other_ledger)

    with pytest.raises(AssetReleaseError):
        _build(vouchers={"code": {"reserved_asset_ids": ["1001"]}})


def test_release_rejects_corrupt_audit_or_mismatched_original_identity():
    ledger = _failed_ledger()
    ledger["delivery_admin_audit"][0]["reason"] = "tampered"
    with pytest.raises(AssetReleaseError, match="аудит"):
        _build(ledger)

    ledger = _failed_ledger()
    ledger["orders"][ORDER_KEY]["steam_partner_id"] = "76561198000000001"
    with pytest.raises(AssetReleaseError, match="неуспехе"):
        _build(ledger)


def test_release_audit_remains_valid_when_refund_moves_order_to_review():
    ledger, _, _ = _build()
    ledger["orders"][ORDER_KEY]["status"] = "refund_review"
    ledger["orders"][ORDER_KEY]["funpay_refunded"] = True
    validate_asset_release_audit(ledger)

    without_audit = copy.deepcopy(ledger)
    without_audit.pop("delivery_asset_release_audit")
    without_audit.pop("delivery_asset_release_audit_head")
    without_audit.pop("delivery_asset_release_audit_version")
    with pytest.raises(AssetReleaseError, match="аудитом"):
        validate_asset_release_audit(without_audit)


def _refund_release_ledger():
    ledger = _failed_ledger()
    record = ledger["orders"][ORDER_KEY]
    record["status"] = "refund_review"
    record["funpay_refunded"] = True
    for key in ("delivery_attempt_id", "delivery_attempt_started_at", "delivery_attempts"):
        record.pop(key)
    record_refund_verification(
        ledger,
        lambda _updated: None,
        order_key=ORDER_KEY,
        admin_id=ADMIN_ID,
        verified_buyer_id="12345",
        verified_recipient_id="76561198000000000",
        evidence={"checked_at": 1_700_000_150, **{
            key: "a" * 64 for key in (
                "payment_sha256", "refund_sha256", "inventory_sha256", "offers_sha256"
            )
        }},
        inventory_asset_ids=list(ASSET_IDS),
        active_offer_asset_ids=[],
        confirmed=True,
        timestamp=1_700_000_150,
    )
    return ledger


def test_refund_review_release_restores_assets_atomically_after_audit():
    ledger = _refund_release_ledger()
    updated, cache, event = _build(ledger, release_mode="refund_review")

    assert event["old_state"] == "refund_review"
    assert event["new_state"] == "refund_assets_released"
    assert updated["orders"][ORDER_KEY]["status"] == "refund_assets_released"
    assert updated["orders"][ORDER_KEY]["reservation"] is None
    assert set(event["asset_ids"]) == set(ASSET_IDS)
    validate_asset_release_audit(updated)
    assert {asset for cards in cache["games"].values() for assets in cards.values() for asset in assets} == set(ASSET_IDS)


def test_refund_review_release_requires_the_latest_refund_audit():
    ledger = _failed_ledger()
    record = ledger["orders"][ORDER_KEY]
    record["status"] = "refund_review"
    record["funpay_refunded"] = True
    for key in ("delivery_attempt_id", "delivery_attempt_started_at", "delivery_attempts"):
        record.pop(key)

    with pytest.raises(AssetReleaseError, match="аудированной сверки"):
        _build(ledger, release_mode="refund_review")


@pytest.mark.parametrize("mutation", [
    ("attempt", lambda record: record.update(delivery_attempt_id="attempt-9")),
    ("offer", lambda record: record.update(steam_trade_offer_id="123")),
    ("owner", lambda record: record.update(buyer_id="999")),
])
def test_refund_release_rejects_send_evidence_or_identity_conflict(mutation):
    name, mutate = mutation
    ledger = _refund_release_ledger()
    mutate(ledger["orders"][ORDER_KEY])
    with pytest.raises(AssetReleaseError):
        _build(ledger, release_mode="refund_review")


def test_refund_release_rejects_delivery_failed_order():
    ledger = _failed_ledger()
    with pytest.raises(AssetReleaseError, match="подтверждённый refund_review"):
        _build(ledger, release_mode="refund_review")


def test_refund_release_recovery_is_complete_and_idempotent(tmp_path, monkeypatch):
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=2)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )
    old_ledger = _refund_release_ledger()
    old_cache = _inventory_cache()
    _write_json(tmp_path / LEDGER_NAME, old_ledger)
    _write_json(tmp_path / CACHE_NAME, old_cache)
    updated_ledger, updated_cache, event = _build(old_ledger, old_cache, release_mode="refund_review")
    original_apply = journal._apply_pending
    with monkeypatch.context() as patch:
        patch.setattr(journal, "_apply_pending", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("simulated crash")))
        with pytest.raises(OSError):
            journal.commit(event["transaction_id"], {LEDGER_NAME: updated_ledger, CACHE_NAME: updated_cache})
    assert journal.has_pending()
    monkeypatch.setattr(journal, "_apply_pending", original_apply)
    assert journal.recover_pending()
    assert not journal.recover_pending()
    recovered = _read_json(tmp_path / LEDGER_NAME)
    assert recovered["orders"][ORDER_KEY]["status"] == "refund_assets_released"
    validate_asset_release_audit(recovered)
    assert _read_json(tmp_path / CACHE_NAME) == updated_cache


def test_repeated_release_is_rejected_and_released_state_cannot_retry():
    ledger, _, _ = _build()
    with pytest.raises(AssetReleaseError):
        _build(ledger)

    record = {
        "delivery_state": "delivery_failed_assets_released",
        "reserved_asset_ids": list(ASSET_IDS),
    }
    assert begin_delivery_attempt(
        record,
        state_field="delivery_state",
        allowed_states={"delivery_failed_assets_released"},
        recipient_field="steam_partner_id",
        recipient_id="76561198000000000",
        asset_ids_field="reserved_asset_ids",
        buyer_field="delivery_chat_id",
        buyer_id="42",
    ) is None


def test_wal_recovery_after_intent_is_idempotent_and_preserves_audit(tmp_path, monkeypatch):
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=2)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )
    old_ledger = _failed_ledger()
    old_cache = _inventory_cache()
    _write_json(tmp_path / LEDGER_NAME, old_ledger)
    _write_json(tmp_path / CACHE_NAME, old_cache)
    updated_ledger, updated_cache, event = _build(old_ledger, old_cache)
    original_apply = journal._apply_pending
    with monkeypatch.context() as patch:
        patch.setattr(
            journal,
            "_apply_pending",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("simulated crash")),
        )
        with pytest.raises(OSError):
            journal.commit(
                event["transaction_id"],
                {LEDGER_NAME: updated_ledger, CACHE_NAME: updated_cache},
            )
    assert journal.has_pending()
    assert _read_json(tmp_path / LEDGER_NAME) == old_ledger

    monkeypatch.setattr(journal, "_apply_pending", original_apply)
    assert journal.recover_pending()
    assert not journal.recover_pending()
    recovered = _read_json(tmp_path / LEDGER_NAME)
    assert recovered["orders"][ORDER_KEY]["status"] == "delivery_failed_assets_released"
    assert recovered["delivery_asset_release_audit"][0]["transaction_id"] == event["transaction_id"]
    assert _read_json(tmp_path / CACHE_NAME) == updated_cache


def test_audit_intent_write_failure_leaves_both_files_unchanged(tmp_path, monkeypatch):
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=2)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )
    original_ledger = _failed_ledger()
    original_cache = _inventory_cache()
    _write_json(tmp_path / LEDGER_NAME, original_ledger)
    _write_json(tmp_path / CACHE_NAME, original_cache)
    updated_ledger, updated_cache, event = _build(original_ledger, original_cache)
    original_write = asset_release_transactions._atomic_write

    def fail_journal_write(path, payload):
        if path.name == "asset_release_transactions.json":
            raise OSError("simulated disk failure")
        original_write(path, payload)

    monkeypatch.setattr(asset_release_transactions, "_atomic_write", fail_journal_write)
    with pytest.raises(AssetReleaseTransactionError):
        journal.commit(
            event["transaction_id"],
            {LEDGER_NAME: updated_ledger, CACHE_NAME: updated_cache},
        )
    assert _read_json(tmp_path / LEDGER_NAME) == original_ledger
    assert _read_json(tmp_path / CACHE_NAME) == original_cache


def test_corrupt_transaction_journal_blocks_recovery_and_mutation(tmp_path):
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=2)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )
    (tmp_path / "asset_release_transactions.json").write_text(
        '{"version": 1, "pending": {"broken": true}}', encoding="utf-8"
    )
    with pytest.raises(AssetReleaseTransactionError):
        journal.recover_pending()
    with pytest.raises(AssetReleaseTransactionError):
        journal.commit("4" * 32, {LEDGER_NAME: {"orders": {}}})


def test_two_processes_cannot_release_the_same_order_twice(tmp_path):
    _write_json(tmp_path / LEDGER_NAME, _failed_ledger())
    _write_json(tmp_path / CACHE_NAME, _inventory_cache())
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(target=_worker_release, args=(str(tmp_path), barrier, results))
        for _ in range(2)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("A concurrent release process deadlocked.")
        assert process.exitcode == 0
    outcomes = [results.get(timeout=3), results.get(timeout=3)]
    assert outcomes.count("released") == 1
    assert outcomes.count("rejected") == 1
    final_ledger = _read_json(tmp_path / LEDGER_NAME)
    assert len(final_ledger["delivery_asset_release_audit"]) == 1
    assert _read_json(tmp_path / CACHE_NAME)["total_cards"] == 2


def test_process_termination_between_replacements_recovers_without_unlock_stall(tmp_path):
    original_ledger = _failed_ledger()
    original_cache = _inventory_cache()
    _write_json(tmp_path / LEDGER_NAME, original_ledger)
    _write_json(tmp_path / CACHE_NAME, original_cache)
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    wait_forever = context.Event()
    process = context.Process(
        target=_crash_after_first_replace,
        args=(str(tmp_path), ready, wait_forever),
    )
    process.start()
    assert ready.wait(10)
    process.terminate()
    process.join(10)
    assert not process.is_alive()

    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={LEDGER_NAME, CACHE_NAME}, lock=lock
    )
    assert journal.recover_pending()
    assert not journal.recover_pending()
    recovered = _read_json(tmp_path / LEDGER_NAME)
    assert recovered["orders"][ORDER_KEY]["status"] == "delivery_failed_assets_released"
    assert len(recovered["delivery_asset_release_audit"]) == 1
    recovered_cache = _read_json(tmp_path / CACHE_NAME)
    assert recovered_cache["games"]["Game"]["Card A"] == ["1001"]
    assert recovered_cache["games"]["Game"]["Card B"] == ["1002"]
