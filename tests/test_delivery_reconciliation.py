import copy
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from delivery_lifecycle import begin_delivery_attempt, complete_delivery_attempt
from delivery_reconciliation import (
    DeliveryReconciliationError,
    is_reconciliation_admin,
    list_unresolved_deliveries,
    reconcile_delivery,
    validate_admin_audit_log,
)
from funpay_orders import (
    FunPayOrderLedgerError,
    filter_reserved_assets,
    funpay_cold_start_blockers,
    load_funpay_order_ledger,
)


ORDER_KEY = "fp-order-ABC123"


def _ledger(status="delivery_uncertain"):
    return {
        "orders": {
            ORDER_KEY: {
                "key": ORDER_KEY,
                "funpay_order_number": "ABC123",
                "buyer": "Buyer Name",
                "buyer_id": "12345",
                "delivery_buyer_name": "buyer name",
                "steam_partner_id": "76561198000000000",
                "status": status,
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


def _reconcile(ledger, *, outcome="success", offer_id="98765", **overrides):
    kwargs = {
        "persist": lambda updated: None,
        "order_key": ORDER_KEY,
        "outcome": outcome,
        "admin_id": 42,
        "verified_buyer_id": "12345",
        "verified_steam_recipient_id": "76561198000000000",
        "offer_id": offer_id,
        "reason": "Проверено в Steam.",
        "confirmed": True,
        "accepted": True,
        "asset_owners": {
            "1001": f"FunPay {ORDER_KEY}",
            "1002": f"FunPay {ORDER_KEY}",
        },
        "inventory_cache": {"games": {"Game": {"Card A": [], "Card B": []}}},
        "timestamp": 1_700_000_100,
        **overrides,
    }
    return reconcile_delivery(ledger, **kwargs)


def test_unresolved_delivery_view_is_read_only_and_minimal():
    ledger = _ledger()
    before = copy.deepcopy(ledger)

    result = list_unresolved_deliveries(ledger)

    assert result == [
        {
            "order_key": ORDER_KEY,
            "order_id": "ABC123",
            "buyer": "Buyer Name",
            "buyer_id": "12345",
            "steam_recipient_id": "76561198000000000",
            "sender_account": None,
            "buyer_identity_conflict": False,
            "created_at": None,
            "updated_at": None,
            "attempt_started_at": 1_700_000_000,
            "status": "delivery_uncertain",
            "asset_ids": ["1001", "1002"],
            "offer_id": None,
            "delivery_outcome": "не зафиксирован",
        }
    ]
    result[0]["asset_ids"].clear()
    assert ledger == before


def test_reserved_order_with_identity_conflict_appears_in_operator_list():
    ledger = _ledger("reserved")
    record = ledger["orders"][ORDER_KEY]
    assert list_unresolved_deliveries(ledger) == []

    record["buyer_identity_conflict"] = True

    summary = list_unresolved_deliveries(ledger)[0]
    assert summary["status"] == "reserved"
    assert summary["buyer_identity_conflict"] is True
    assert summary["asset_ids"] == ["1001", "1002"]


def test_unresolved_delivery_shows_only_masked_sender_account():
    ledger = _ledger()
    reservation = ledger["orders"][ORDER_KEY]["reservation"]
    reservation.update(account_id="stock-a", steam_id="76561198000012345")

    summary = list_unresolved_deliveries(ledger)[0]

    assert summary["sender_account"] == "stock-a (SteamID " + "•" * 13 + "2345)"
    assert "76561198000012345" not in repr(summary)


@pytest.mark.parametrize(
    "status",
    [
        "sending",
        "delivery_uncertain",
        "offer_sent",
        "offer_pending_confirmation",
        "refund_review",
        "identity_review",
        "review",
        "delivery_failed_review",
    ],
)
def test_unresolved_view_includes_each_reconciliation_state(status):
    assert list_unresolved_deliveries(_ledger(status))[0]["status"] == status


def test_success_requires_offer_and_writes_audited_state_atomically():
    ledger = _ledger()
    persisted = []
    original = copy.deepcopy(ledger)

    event = _reconcile(
        ledger,
        persist=lambda updated: persisted.append(copy.deepcopy(updated)),
        operation_id="a" * 32,
    )

    record = ledger["orders"][ORDER_KEY]
    assert record["status"] == "completed"
    assert record["reservation"] is None
    assert record["delivered_asset_ids"] == ["1001", "1002"]
    assert record["admin_verified_offer_id"] == "98765"
    for field in (
        "buyer",
        "buyer_id",
        "delivery_buyer_name",
        "steam_partner_id",
        "delivery_attempt_id",
        "delivery_attempt_started_at",
        "delivery_attempts",
    ):
        assert record[field] == original["orders"][ORDER_KEY][field]
    assert event == persisted[0]["delivery_admin_audit"][0]
    assert event["old_state"] == "delivery_uncertain"
    assert event["new_state"] == "completed"
    assert event["admin_telegram_id"] == 42
    assert event["timestamp"] == 1_700_000_100
    assert event["offer_id"] == "98765"
    assert event["reason"]
    validate_admin_audit_log(ledger)


def test_success_without_offer_id_is_rejected_without_persisting():
    ledger = _ledger()
    before = copy.deepcopy(ledger)
    persisted = []

    with pytest.raises(DeliveryReconciliationError, match="offer ID"):
        _reconcile(
            ledger,
            offer_id=None,
            persist=lambda updated: persisted.append(updated),
        )

    assert ledger == before
    assert persisted == []


@pytest.mark.parametrize("field", ["steam_trade_offer_id", "admin_verified_offer_id"])
def test_offer_id_already_linked_to_another_order_is_rejected(field):
    ledger = _ledger()
    ledger["orders"]["fp-order-OTHER"] = {
        "key": "fp-order-OTHER",
        "status": "completed",
        field: "98765",
    }
    before = copy.deepcopy(ledger)
    persisted = []

    with pytest.raises(DeliveryReconciliationError, match="другим заказом"):
        _reconcile(
            ledger,
            offer_id="98765",
            persist=lambda updated: persisted.append(updated),
        )

    assert persisted == []
    assert ledger == before
    assert ledger["orders"][ORDER_KEY]["status"] == "delivery_uncertain"


def test_reconciliation_requires_explicit_admin_confirmation():
    ledger = _ledger()
    before = copy.deepcopy(ledger)

    with pytest.raises(DeliveryReconciliationError, match="явное подтверждение"):
        _reconcile(ledger, confirmed=False)

    assert ledger == before


def test_success_requires_explicit_accepted_confirmation():
    ledger = _ledger()
    before = copy.deepcopy(ledger)
    persisted = []
    with pytest.raises(DeliveryReconciliationError, match="принятия"):
        _reconcile(ledger, accepted=False, persist=lambda value: persisted.append(value))
    assert ledger == before and not persisted


def test_success_cannot_complete_while_transport_is_sending():
    ledger = _ledger("sending")
    before = copy.deepcopy(ledger)
    with pytest.raises(DeliveryReconciliationError, match="ещё выполняется"):
        _reconcile(ledger)
    assert ledger == before


def test_accepted_success_after_sent_does_not_repeat_transport():
    ledger = _ledger("reserved")
    record = ledger["orders"][ORDER_KEY]
    attempt = begin_delivery_attempt(
        record, state_field="status", allowed_states={"reserved"},
        recipient_field="steam_partner_id", recipient_id="76561198000000000",
        asset_ids_field="reservation.asset_ids", buyer_field="delivery_buyer_name",
        buyer_id="buyer name",
    )
    calls = []

    def transport():
        calls.append("sent")
        return "sent", "98765"

    outcome, offer_id = transport()
    assert complete_delivery_attempt(
        record, state_field="status", attempt_id=attempt, outcome=outcome,
        offer_id=offer_id, sent_state="offer_sent", uncertain_state="delivery_uncertain",
        failed_state="retry_required", created_unconfirmed_state="offer_pending_confirmation",
        asset_ids_field="reservation.asset_ids",
    ) == "offer_sent"
    assert record["reservation"]["asset_ids"] == ["1001", "1002"]
    first = _reconcile(ledger, outcome="success", offer_id=offer_id)
    assert _reconcile(ledger, outcome="success", offer_id=offer_id) == first
    assert ledger["orders"][ORDER_KEY]["reservation"] is None
    assert ledger["orders"][ORDER_KEY]["delivered_asset_ids"] == ["1001", "1002"]
    assert calls == ["sent"]


def test_non_admin_cannot_authorize_reconciliation():
    assert is_reconciliation_admin(42, 42, 42, "private")
    assert not is_reconciliation_admin(42, 41, 42, "private")
    assert not is_reconciliation_admin(42, 42, -100, "group")
    assert not is_reconciliation_admin(None, 42, 42, "private")


def test_repeated_success_is_idempotent():
    ledger = _ledger()
    first = _reconcile(ledger)
    before = copy.deepcopy(ledger)
    assert _reconcile(ledger) == first
    assert ledger == before
    assert len(ledger["delivery_admin_audit"]) == 1


def test_legacy_completed_reservation_requires_new_accepted_confirmation():
    ledger = _ledger()
    reservation = copy.deepcopy(ledger["orders"][ORDER_KEY]["reservation"])
    _reconcile(ledger)
    record = ledger["orders"][ORDER_KEY]
    record["reservation"] = reservation
    record.pop("delivered_asset_ids")
    before = copy.deepcopy(ledger)
    with pytest.raises(DeliveryReconciliationError, match="принятия"):
        _reconcile(ledger, outcome="confirm_sent", accepted=False)
    assert ledger == before

    event = _reconcile(ledger, outcome="confirm_sent")
    assert event["old_state"] == event["new_state"] == "completed"
    assert ledger["orders"][ORDER_KEY]["reservation"] is None
    assert ledger["orders"][ORDER_KEY]["delivered_asset_ids"] == ["1001", "1002"]
    assert len(ledger["delivery_admin_audit"]) == 2
    assert _reconcile(ledger, outcome="confirm_sent") == event
    assert len(ledger["delivery_admin_audit"]) == 2


@pytest.mark.parametrize("status", ["delivery_uncertain", "uncertain", "created_unconfirmed", "offer_pending_confirmation"])
def test_confirm_sent_releases_reservation_and_is_idempotent(status):
    ledger = _ledger(status)
    record = ledger["orders"][ORDER_KEY]
    record["steam_trade_offer_id"] = "98765"
    persist = []
    first = _reconcile(
        ledger, outcome="confirm_sent", offer_id="98765",
        persist=lambda value: persist.append(copy.deepcopy(value)),
    )
    second = _reconcile(
        ledger, outcome="confirm_sent", offer_id="98765",
        persist=lambda value: persist.append(copy.deepcopy(value)),
    )
    assert first == second and len(persist) == 1
    assert ledger["orders"][ORDER_KEY]["status"] == "completed"
    assert ledger["orders"][ORDER_KEY]["reservation"] is None
    assert ledger["orders"][ORDER_KEY]["delivered_asset_ids"] == ["1001", "1002"]
    assert ledger["orders"][ORDER_KEY]["steam_trade_offer_id"] == "98765"
    validate_admin_audit_log(ledger)


def test_confirm_failed_before_send_requires_proof_and_rejects_replay():
    ledger = _ledger("uncertain")
    record = ledger["orders"][ORDER_KEY]
    record.update({
        "delivery_outcome": "failed",
        "delivery_pre_send_failure_attempt_id": "attempt-1",
        "delivery_attempt_finished_at": 1_700_000_001,
    })
    reservation = copy.deepcopy(record["reservation"])
    event = _reconcile(ledger, outcome="confirm_failed_before_send", offer_id=None)
    assert event["new_state"] == "retry_required"
    assert ledger["orders"][ORDER_KEY]["reservation"] == reservation
    with pytest.raises(DeliveryReconciliationError):
        _reconcile(ledger, outcome="confirm_failed_before_send", offer_id=None)


@pytest.mark.parametrize("status,offer_id,outcome", [
    ("created_unconfirmed", "98765", "failed"),
    ("offer_pending_confirmation", "98765", "failed"),
    ("uncertain", "98765", "failed"),
    ("uncertain", None, "unknown"),
])
def test_confirm_failed_before_send_rejects_possible_offer(status, offer_id, outcome):
    ledger = _ledger(status)
    record = ledger["orders"][ORDER_KEY]
    record.update({
        "steam_trade_offer_id": offer_id, "delivery_outcome": outcome,
        "delivery_pre_send_failure_attempt_id": "attempt-1",
        "delivery_attempt_finished_at": 1_700_000_001,
    })
    before = copy.deepcopy(ledger)
    with pytest.raises(DeliveryReconciliationError):
        _reconcile(ledger, outcome="confirm_failed_before_send", offer_id=None)
    assert ledger == before


@pytest.mark.parametrize("status", ["delivery_uncertain", "uncertain", "created_unconfirmed", "offer_pending_confirmation"])
def test_keep_uncertain_is_read_only_and_preserves_reservation(status):
    ledger = _ledger(status)
    before = copy.deepcopy(ledger)
    persisted = []
    for _ in range(2):
        result = _reconcile(
            ledger, outcome="keep_uncertain", offer_id=None,
            persist=lambda value: persisted.append(value),
        )
        assert result["new_state"] == status
    assert ledger == before and not persisted


def test_confirm_sent_rejects_different_legacy_offer():
    ledger = _ledger("delivery_uncertain")
    ledger["orders"][ORDER_KEY]["trade_offer_id"] = "99999"
    before = copy.deepcopy(ledger)
    with pytest.raises(DeliveryReconciliationError, match="offer ID"):
        _reconcile(ledger, outcome="confirm_sent", offer_id="98765")
    assert ledger == before


def test_concurrent_resolution_commits_only_one_operation():
    ledger = _ledger()
    lock = threading.Lock()

    def resolve(operation_id):
        try:
            with lock:
                return _reconcile(ledger, operation_id=operation_id)
        except DeliveryReconciliationError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(resolve, ("b" * 32, "c" * 32)))

    assert results[0] == results[1]
    assert len(ledger["delivery_admin_audit"]) == 1
    validate_admin_audit_log(ledger)


def test_failed_resolution_keeps_assets_reserved_and_blocks_retry():
    ledger = _ledger()
    reservation = copy.deepcopy(ledger["orders"][ORDER_KEY]["reservation"])

    event = _reconcile(
        ledger,
        outcome="failed",
        offer_id=None,
        reason="В Steam проверено: предложение не принято.",
    )

    record = ledger["orders"][ORDER_KEY]
    assert event["new_state"] == "delivery_failed_review"
    assert record["status"] == "delivery_failed_review"
    assert record["reservation"] == reservation
    assert "delivery_admin_audit" in ledger

    assert begin_delivery_attempt(
        record,
        state_field="status",
        allowed_states={"delivery_failed_review"},
        recipient_field="steam_partner_id",
        recipient_id="76561198000000000",
        asset_ids_field="reservation.asset_ids",
    ) is None


def test_accepted_delivery_releases_reservation_without_returning_assets():
    # Reach delivery_uncertain through the real lifecycle, as after transport "unknown".
    ledger = _ledger(status="reserved")
    record = ledger["orders"][ORDER_KEY]
    for field in ("delivery_attempt_id", "delivery_attempt_started_at", "delivery_attempts"):
        record.pop(field)
    attempt_id = begin_delivery_attempt(
        record, state_field="status",
        allowed_states={"reserved"}, recipient_field="steam_partner_id",
        recipient_id="76561198000000000", asset_ids_field="reservation.asset_ids",
        buyer_field="delivery_buyer_name", buyer_id="buyer name",
    )
    assert complete_delivery_attempt(
        record, state_field="status", attempt_id=attempt_id, outcome="unknown",
        offer_id=None, sent_state="offer_sent", uncertain_state="delivery_uncertain",
        failed_state="retry_required", created_unconfirmed_state="offer_pending_confirmation",
        asset_ids_field="reservation.asset_ids",
    ) == "delivery_uncertain"
    assert record["reservation"]["asset_ids"] == ["1001", "1002"]
    assert record["delivery_attempt_id"] == attempt_id
    assert [item["order_key"] for item in list_unresolved_deliveries(ledger)] == [ORDER_KEY]

    persisted = []
    inventory = {"games": {"Game": {"Card A": [], "Card B": []}}}
    inventory_before = copy.deepcopy(inventory)
    _reconcile(
        ledger, persist=lambda updated: persisted.append(copy.deepcopy(updated)),
        inventory_cache=inventory,
    )

    # reconcile_delivery swaps in a staged copy, so the old reference is stale.
    record = ledger["orders"][ORDER_KEY]
    assert record["status"] == "completed" and record["reservation"] is None
    assert record["delivered_asset_ids"] == ["1001", "1002"]
    assert record["admin_verified_offer_id"] == "98765"
    assert record["delivery_attempt_id"] == attempt_id
    assert not record.get("steam_trade_offer_id")  # reconciliation never invents a transport offer
    assert inventory == inventory_before  # assets are consumed, never returned to stock
    assert len(persisted) == 1 and list_unresolved_deliveries(ledger) == []

    # Repeating the same confirmation must neither re-release assets nor touch state.
    after_first = copy.deepcopy(ledger)
    _reconcile(ledger, persist=lambda updated: persisted.append(updated), inventory_cache=inventory)
    assert ledger == after_first and len(persisted) == 1
    assert len(ledger["delivery_admin_audit"]) == 1
    assert inventory == inventory_before

    stale_snapshot = {"games": {"Game": {"Card A": ["1001", "1003"], "Card B": ["1002"]}}}
    filtered = filter_reserved_assets(stale_snapshot, ledger["orders"], {})
    assert filtered["games"]["Game"] == {"Card A": ["1003"], "Card B": []}
    assert funpay_cold_start_blockers(ledger["orders"]) == [(ORDER_KEY, "completed")]


def test_success_keeps_existing_steam_trade_offer_id_and_rejects_a_different_one():
    ledger = _ledger()
    ledger["orders"][ORDER_KEY]["steam_trade_offer_id"] = "98765"
    before = copy.deepcopy(ledger)
    with pytest.raises(DeliveryReconciliationError, match="не совпадает"):
        _reconcile(ledger, offer_id="11111")
    assert ledger == before

    _reconcile(ledger, offer_id="98765")
    record = ledger["orders"][ORDER_KEY]
    assert record["steam_trade_offer_id"] == "98765" and record["status"] == "completed"


def test_failure_requires_reason_and_valid_asset_ownership():
    ledger = _ledger()
    before = copy.deepcopy(ledger)

    with pytest.raises(DeliveryReconciliationError, match="причина"):
        _reconcile(ledger, outcome="failed", offer_id=None, reason="  ")
    assert ledger == before

    with pytest.raises(DeliveryReconciliationError, match="конфликтующий резерв"):
        _reconcile(
            ledger,
            outcome="failed",
            offer_id=None,
            asset_owners={"1001": f"FunPay {ORDER_KEY}"},
        )
    assert ledger == before


def test_failure_rejects_assets_that_reappear_in_available_cache():
    ledger = _ledger()

    with pytest.raises(DeliveryReconciliationError, match="доступном кэше"):
        _reconcile(
            ledger,
            outcome="failed",
            offer_id=None,
            inventory_cache={"games": {"Game": {"Card A": ["1001"], "Card B": []}}},
        )
    assert ledger["orders"][ORDER_KEY]["status"] == "delivery_uncertain"


@pytest.mark.parametrize(
    ("buyer_id", "recipient_id"),
    [
        ("wrong-buyer", "76561198000000000"),
        ("12345", "76561198000000001"),
    ],
)
def test_buyer_or_steam_recipient_mismatch_is_rejected(buyer_id, recipient_id):
    ledger = _ledger()
    before = copy.deepcopy(ledger)

    with pytest.raises(DeliveryReconciliationError, match="не совпадают"):
        _reconcile(
            ledger,
            verified_buyer_id=buyer_id,
            verified_steam_recipient_id=recipient_id,
        )

    assert ledger == before


def test_buyer_name_mismatch_is_rejected():
    ledger = _ledger()
    ledger["orders"][ORDER_KEY]["delivery_buyer_name"] = "another buyer"

    with pytest.raises(DeliveryReconciliationError, match="Имя покупателя"):
        _reconcile(ledger)


def test_audit_save_failure_does_not_change_live_or_persisted_state():
    ledger = _ledger()
    before = copy.deepcopy(ledger)

    def fail_save(_updated):
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        _reconcile(ledger, persist=fail_save)

    assert ledger == before


def test_resolution_and_audit_survive_reload(tmp_path):
    ledger = _ledger()
    _reconcile(ledger)
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    restored = load_funpay_order_ledger(ledger_path)

    assert restored["orders"][ORDER_KEY]["status"] == "completed"
    assert restored["orders"][ORDER_KEY]["delivered_asset_ids"] == ["1001", "1002"]
    stale = {"games": {"Game": {"Card A": ["1001"], "Card B": ["1002", "1003"]}}}
    assert filter_reserved_assets(stale, restored["orders"], {})["games"]["Game"] == {
        "Card A": [], "Card B": ["1003"],
    }
    assert restored["delivery_admin_audit"][0]["offer_id"] == "98765"
    validate_admin_audit_log(restored)


@pytest.mark.parametrize("history", [None, [], ["1001", "1001"], ["not-an-id"], "1001"])
def test_corrupt_delivered_asset_history_blocks_ledger_load(tmp_path, history):
    ledger = _ledger()
    _reconcile(ledger)
    ledger["orders"][ORDER_KEY]["delivered_asset_ids"] = history
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    with pytest.raises(FunPayOrderLedgerError, match="историю переданных"):
        load_funpay_order_ledger(ledger_path)


def test_later_refund_review_transition_keeps_audit_history_valid(tmp_path):
    ledger = _ledger()
    _reconcile(ledger)
    record = ledger["orders"][ORDER_KEY]
    record["funpay_refunded"] = True
    record["status"] = "refund_review"
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    restored = load_funpay_order_ledger(ledger_path)

    assert restored["orders"][ORDER_KEY]["status"] == "refund_review"
    validate_admin_audit_log(restored)


def test_audit_tampering_is_rejected_by_ledger_loader(tmp_path):
    ledger = _ledger()
    _reconcile(ledger)
    ledger["delivery_admin_audit"][0]["reason"] = "modified"
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError, match="сверки повреждён"):
        load_funpay_order_ledger(ledger_path)


def test_missing_audit_history_is_detected_by_order_anchor(tmp_path):
    ledger = _ledger()
    _reconcile(ledger)
    for field in (
        "delivery_admin_audit",
        "delivery_admin_audit_head",
        "delivery_admin_audit_version",
    ):
        ledger.pop(field)
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    with pytest.raises(FunPayOrderLedgerError, match="сверки повреждён"):
        load_funpay_order_ledger(ledger_path)


def test_legacy_admin_commands_cannot_resolve_or_release_assets():
    source = (
        Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")
    offer_start = source.index("def funpay_offer_resolve_cmd(")
    release_start = source.index("def funpay_release_cmd(", offer_start)
    customer_start = source.index("\n@bot.message_handler", release_start)

    legacy_handlers = source[offer_start:customer_start]
    assert "restore_reservation_to_cache" not in legacy_handlers
    assert "reconcile_delivery(" not in legacy_handlers
    assert "небезопасная команда отключена" in legacy_handlers

    refund_start = source.index("def register_funpay_refund(")
    refund_end = source.index("\ndef ", refund_start)
    refund_handler = source[refund_start:refund_end]
    assert '"delivery_failed_review"' in refund_handler


def _refund_verification_case():
    ledger = _ledger("refund_review")
    record = ledger["orders"][ORDER_KEY]
    for key in ("delivery_attempt_id", "delivery_attempt_started_at", "delivery_attempts"):
        record.pop(key)
    record["funpay_refunded"] = True
    args = dict(order_key=ORDER_KEY, admin_id=42, verified_buyer_id="12345",
                verified_recipient_id="76561198000000000", confirmed=True, timestamp=1700000100,
                evidence={"checked_at":1700000100, **{k: "a"*64 for k in
                    ("payment_sha256","refund_sha256","inventory_sha256","offers_sha256")}},
                inventory_asset_ids=["1001","1002"], active_offer_asset_ids=[])
    return ledger, args


def test_refund_verification_audits_without_releasing_or_changing_state():
    from delivery_reconciliation import record_refund_verification
    ledger, args = _refund_verification_case()
    before = copy.deepcopy(ledger["orders"][ORDER_KEY]["reservation"])
    saved = []
    event = record_refund_verification(ledger, saved.append, **args)
    validate_admin_audit_log(ledger)
    assert ledger["orders"][ORDER_KEY]["reservation"] == before
    assert ledger["orders"][ORDER_KEY]["status"] == "refund_review"
    assert event["offer_id"] is None and len(saved) == 1


@pytest.mark.parametrize("failure", ["attempt", "offer", "buyer", "recipient", "missing_asset", "pending_offer", "stale", "unconfirmed"])
def test_refund_verification_rejects_incomplete_or_unsafe_evidence(failure):
    from delivery_reconciliation import record_refund_verification
    ledger, args = _refund_verification_case()
    record = ledger["orders"][ORDER_KEY]
    if failure == "attempt": record["delivery_attempt_id"] = "old"
    if failure == "offer": record["steam_trade_offer_id"] = "123"
    if failure == "buyer": args["verified_buyer_id"] = "999"
    if failure == "recipient": args["verified_recipient_id"] = "123"
    if failure == "missing_asset": args["inventory_asset_ids"] = ["1001"]
    if failure == "pending_offer": args["active_offer_asset_ids"] = ["1001"]
    if failure == "stale": args["evidence"]["checked_at"] -= 301
    if failure == "unconfirmed": args["confirmed"] = False
    before = copy.deepcopy(ledger)
    saved = []
    with pytest.raises(DeliveryReconciliationError):
        record_refund_verification(ledger, saved.append, **args)
    assert saved == [] and ledger == before
