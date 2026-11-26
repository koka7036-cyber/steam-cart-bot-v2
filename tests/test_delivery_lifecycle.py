"""Local-only tests for fail-closed Steam delivery transitions."""
from __future__ import annotations

import ast
import logging
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from delivery_lifecycle import (
    begin_delivery_attempt,
    complete_delivery_attempt,
    recover_interrupted_delivery,
)
from funpay_orders import (
    FunPayOrderLedgerError,
    extract_steam_trade_url,
    reserved_asset_owners,
)


def _bot_functions():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8"
    )
    module = ast.parse(source)
    return source, {
        node.name: node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _record(state="reserved", assets=None):
    selected_assets = list(assets or ["123456"])
    return {
        "status": state,
        "buyer": "buyer-1",
        "reservation": {"asset_ids": selected_assets},
        "reservation_asset_ids": selected_assets,
        "notes": [],
    }


def _begin(record, buyer="buyer-1", partner="partner-1"):
    return begin_delivery_attempt(
        record,
        state_field="status",
        allowed_states={"reserved", "retry_required"},
        recipient_field="steam_partner_id",
        recipient_id=partner,
        asset_ids_field="reservation_asset_ids",
        buyer_field="buyer",
        buyer_id=buyer,
    )


def _complete(record, attempt_id, outcome, offer_id=None, preserve=None):
    return complete_delivery_attempt(
        record,
        state_field="status",
        attempt_id=attempt_id,
        outcome=outcome,
        offer_id=offer_id,
        sent_state="offer_sent",
        uncertain_state="delivery_uncertain",
        failed_state="retry_required",
        created_unconfirmed_state="offer_pending_confirmation",
        asset_ids_field="reservation_asset_ids",
        preserve_state_if=preserve,
    )


def _run_mock_delivery(record, transport, persist=lambda: None):
    asset_ids = record["reservation"]["asset_ids"]
    attempt_id = _begin(record)
    if attempt_id is None:
        return "duplicate", None
    persist()
    try:
        outcome, offer_id = transport(record["steam_partner_id"], asset_ids)
    except Exception:
        outcome, offer_id = "unknown", None
    result = _complete(record, attempt_id, outcome, offer_id)
    persist()
    return result, attempt_id


def test_repeated_order_notification_does_not_create_another_delivery_attempt():
    record = _record()
    calls = []

    assert _run_mock_delivery(record, lambda *_: calls.append("send") or ("sent", "987654"))[0] == "offer_sent"
    assert _run_mock_delivery(record, lambda *_: calls.append("send") or ("sent", "987655"))[0] == "duplicate"
    assert calls == ["send"]


def test_repeated_send_call_is_blocked_while_first_attempt_is_in_flight():
    record = _record()
    attempt_id = _begin(record)

    assert attempt_id
    assert _begin(record) is None


def test_failure_before_transport_persistence_never_calls_transport():
    record = _record()
    calls = []

    def failed_persist():
        raise OSError("disk unavailable")

    with pytest.raises(OSError):
        _run_mock_delivery(record, lambda *_: calls.append("send"), persist=failed_persist)

    assert calls == []


def test_transport_timeout_is_unknown_and_keeps_assets_reserved():
    record = _record()
    result, _attempt_id = _run_mock_delivery(
        record,
        lambda *_: (_ for _ in ()).throw(TimeoutError()),
    )

    assert result == "delivery_uncertain"
    assert record["reservation"]["asset_ids"] == ["123456"]
    assert record["status"] == "delivery_uncertain"


def test_failure_to_persist_confirmed_offer_keeps_durable_sending_state():
    record = _record()
    disk_record = {"status": "reserved", "notes": []}

    def persist():
        if record.get("status") == "offer_sent":
            raise OSError("write failed after Steam response")
        disk_record.clear()
        disk_record.update(record)

    with pytest.raises(OSError):
        _run_mock_delivery(
            record,
            lambda *_: ("sent", "987654"),
            persist=persist,
        )

    assert record["status"] == "offer_sent"
    assert disk_record["status"] == "sending"
    assert recover_interrupted_delivery(
        disk_record, state_field="status", uncertain_state="delivery_uncertain"
    )
    assert disk_record["status"] == "delivery_uncertain"
    assert disk_record["reservation"]["asset_ids"] == ["123456"]


@pytest.mark.parametrize("resolved_state", ["completed", "delivery_failed_review"])
@pytest.mark.parametrize("outcome", ["failed", "sent", "unknown"])
def test_late_transport_result_never_overwrites_manual_reconciliation(resolved_state, outcome):
    record = _record()
    attempt_id = _begin(record)
    assert attempt_id

    # Administrator reconciliation resolves the order while the POST is in flight.
    record["status"] = resolved_state
    record["reservation"] = None if resolved_state == "completed" else record["reservation"]
    snapshot = dict(record)

    offer_id = "555" if outcome == "sent" else None
    assert _complete(record, attempt_id, outcome, offer_id) == "stale"
    assert record == snapshot
    assert record["status"] == resolved_state
    assert "steam_trade_offer_id" not in record


@pytest.mark.parametrize("state", ["identity_review", "refund_review"])
def test_preserved_review_state_keeps_offer_id_from_late_result(state):
    record = _record(state=state)
    attempt_id = "attempt-1"
    record["delivery_attempt_id"] = attempt_id

    result = _complete(
        record, attempt_id, "sent", offer_id="555",
        preserve=lambda current: current.get("status") == state,
    )

    assert result == "offer_sent"
    assert record["status"] == state
    assert record["steam_trade_offer_id"] == "555"
    assert record["delivery_outcome"] == "sent"


def test_restart_recovery_quarantines_inflight_order_without_releasing_assets():
    record = _record(state="sending")
    record["delivery_attempt_id"] = "attempt-1"

    assert recover_interrupted_delivery(
        record, state_field="status", uncertain_state="delivery_uncertain"
    )
    assert record["reservation"]["asset_ids"] == ["123456"]
    assert _begin(record) is None


def test_changed_buyer_or_steam_trade_target_is_rejected():
    record = _record()
    attempt_id = _begin(record, buyer="buyer-1", partner="partner-1")
    _complete(record, attempt_id, "failed")

    assert _begin(record, buyer="buyer-2", partner="partner-1") is None
    assert _begin(record, buyer="buyer-1", partner="partner-2") is None


def test_two_orders_cannot_claim_the_same_steam_asset():
    owners = {
        "order-1": {
            "status": "sending",
            "reservation": {"asset_ids": ["123456"]},
        },
        "order-2": {
            "status": "reserved",
            "reservation": {"asset_ids": ["123456"]},
        },
    }

    with pytest.raises(FunPayOrderLedgerError, match="нескольким"):
        reserved_asset_owners(owners, {})


def test_parallel_duplicate_events_create_one_attempt_and_one_send():
    record = _record()
    lock = threading.Lock()
    send_started = threading.Event()
    allow_send_to_finish = threading.Event()
    calls = []
    results = []

    def transport(*_args):
        calls.append("send")
        send_started.set()
        assert allow_send_to_finish.wait(timeout=2)
        return "sent", "987654"

    def worker():
        with lock:
            attempt_id = _begin(record)
        if attempt_id is None:
            results.append("duplicate")
            return
        outcome, offer_id = transport(record["steam_partner_id"], ["123456"])
        with lock:
            results.append(_complete(record, attempt_id, outcome, offer_id))

    first = threading.Thread(target=worker)
    first.start()
    assert send_started.wait(timeout=2)
    second = threading.Thread(target=worker)
    second.start()
    second.join(timeout=2)
    allow_send_to_finish.set()
    first.join(timeout=2)

    assert calls == ["send"]
    assert sorted(results) == ["duplicate", "offer_sent"]


def test_concurrent_order_selection_callbacks_claim_one_pending_delivery():
    _source, functions = _bot_functions()

    class SlowGetDict(dict):
        def get(self, key, default=None):
            value = super().get(key, default)
            time.sleep(0.05)
            return value

    pending = SlowGetDict(
        {
            "token": {
                "admin_id": 42,
                "created_at": time.time(),
                "order_keys": ["fp-order-1234"],
                "node_id": "5678",
                "trade_url": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock",
                "input_kind": "chat_trade_url",
                "sender_name": "Buyer",
                "buyer_id": "9001",
            }
        }
    )
    delivery = Mock(return_value=({}, "failed", "mock definite failure"))
    handler = functions["handle_funpay_order_selection"]
    namespace = {
        "load_json": lambda *_args: {"admin_id": 42},
        "DB_FILE": "unused",
        "pending_funpay_input_selections": pending,
        "pending_funpay_input_selections_lock": threading.Lock(),
        "time": time,
        "extract_steam_trade_url": extract_steam_trade_url,
        "record_funpay_buyer_input": delivery,
        "send_trade_offer": Mock(),
        "_report_funpay_input_result": Mock(),
        "bot": SimpleNamespace(
            answer_callback_query=Mock(),
            send_message=Mock(),
        ),
        "logging": logging,
    }
    isolated = ast.Module(body=[handler], type_ignores=[])
    handler.decorator_list = []
    exec(compile(isolated, "bot.py", "exec"), namespace)
    select_order = namespace["handle_funpay_order_selection"]
    call = SimpleNamespace(
        id="callback",
        data="fporderselect:token:0",
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(
            chat=SimpleNamespace(id=42, type="private"),
        ),
    )
    start = threading.Barrier(3)

    def invoke():
        start.wait(timeout=2)
        select_order(call)

    workers = [threading.Thread(target=invoke) for _ in range(2)]
    for worker in workers:
        worker.start()
    start.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=3)
        assert not worker.is_alive()

    assert delivery.call_count == 1


class _SlowGetDict(dict):
    def get(self, key, default=None):
        value = super().get(key, default)
        time.sleep(0.05)
        return value


def _load_callback_handler(name, namespace):
    _source, functions = _bot_functions()
    handler = functions[name]
    handler.decorator_list = []
    exec(compile(ast.Module(body=[handler], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace[name]


def _run_concurrently(handler, call, count=2):
    start = threading.Barrier(count + 1)

    def invoke():
        start.wait(timeout=2)
        handler(call)

    workers = [threading.Thread(target=invoke) for _ in range(count)]
    for worker in workers:
        worker.start()
    start.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=3)
        assert not worker.is_alive()


def _private_admin_call(data):
    return SimpleNamespace(
        id="callback",
        data=data,
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(
            chat=SimpleNamespace(id=42, type="private"), message_id=1
        ),
    )


def _reconciliation_namespace(reconcile):
    pending = _SlowGetDict(
        {
            "token": {
                "admin_id": 42,
                "chat_id": 42,
                "created_at": time.time(),
                "order_key": "order-1",
                "outcome": "success",
                "accepted": True,
                "offer_id": "9001",
                "buyer_id": "buyer-1",
                "recipient_id": "partner-1",
                "reason": "checked",
            }
        }
    )
    bot = SimpleNamespace(answer_callback_query=Mock(), send_message=Mock())
    return pending, bot, {
        "load_json": lambda *_args: {"admin_id": 42},
        "DB_FILE": "unused",
        "CACHE_FILE": "unused",
        "FP_ORDERS_FILE": "unused",
        "is_reconciliation_admin": lambda admin, user, chat, kind: (
            admin == user == chat and kind == "private"
        ),
        "pending_funpay_reconciliations": pending,
        "pending_funpay_reconciliations_lock": threading.Lock(),
        "funpay_orders_lock": threading.RLock(),
        "load_funpay_orders": lambda: {"orders": {}},
        "load_voucher_reservations": lambda: {},
        "reserved_asset_owners": lambda *_args: {},
        "load_verified_inventory_cache": lambda: ({"games": {}}, "cache.json", None),
        "reservation_matches_cache": lambda _reservation, _cache: True,
        "reconcile_delivery": reconcile,
        "save_json": Mock(),
        "DeliveryReconciliationError": type("DeliveryReconciliationError", (Exception,), {}),
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "html": __import__("html"),
        "time": time,
        "logging": logging,
        "bot": bot,
    }


def test_concurrent_reconciliation_confirmations_apply_once():
    reconcile = Mock(
        return_value={"operation_id": "op-1", "new_state": "delivered"}
    )
    _pending, _bot, namespace = _reconciliation_namespace(reconcile)
    confirm = _load_callback_handler("confirm_funpay_delivery_reconciliation", namespace)

    _run_concurrently(confirm, _private_admin_call("fpdeliveryconfirm:token"))

    assert reconcile.call_count == 1
    assert reconcile.call_args.kwargs["accepted"] is True


def test_reconciliation_callback_without_accepted_marker_does_not_confirm_acceptance():
    reconcile = Mock(return_value={"operation_id": "op-1", "new_state": "completed"})
    pending, _bot, namespace = _reconciliation_namespace(reconcile)
    pending["token"].pop("accepted")
    confirm = _load_callback_handler("confirm_funpay_delivery_reconciliation", namespace)

    confirm(_private_admin_call("fpdeliveryconfirm:token"))

    assert reconcile.call_args.kwargs["accepted"] is False


def test_reconciliation_persistence_failure_consumes_token_and_reports_failure():
    reconcile = Mock(side_effect=OSError("PRIVATE_DISK_DETAIL"))
    pending, bot, namespace = _reconciliation_namespace(reconcile)
    confirm = _load_callback_handler("confirm_funpay_delivery_reconciliation", namespace)
    call = _private_admin_call("fpdeliveryconfirm:token")

    confirm(call)
    confirm(call)

    assert reconcile.call_count == 1
    assert "token" not in pending
    messages = [item.args[1] for item in bot.send_message.call_args_list]
    assert any("не считается выполненной" in text for text in messages)
    assert not any("PRIVATE_DISK_DETAIL" in text for text in messages)


@pytest.mark.parametrize("wrong", ["admin", "chat", "expired"])
def test_reconciliation_confirmation_rejects_wrong_owner_or_expired_token(wrong):
    reconcile = Mock()
    pending, bot, namespace = _reconciliation_namespace(reconcile)
    if wrong == "admin":
        pending["token"]["admin_id"] = 7
    elif wrong == "chat":
        pending["token"]["chat_id"] = 7
    else:
        pending["token"]["created_at"] = time.time() - 601
    confirm = _load_callback_handler("confirm_funpay_delivery_reconciliation", namespace)

    confirm(_private_admin_call("fpdeliveryconfirm:token"))

    reconcile.assert_not_called()


def test_confirm_sent_command_replay_reports_already_confirmed():
    record = {
        "status": "completed", "buyer_id": "123", "steam_partner_id": "456",
        "admin_verified_offer_id": "9001", "delivery_admin_audit_operation_id": "op",
    }
    ledger = {
        "orders": {"order-1": record},
        "delivery_admin_audit": [
            {"operation_id": "op", "order_id": "order-1", "new_state": "completed", "offer_id": "9001"}
        ],
    }
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "_is_reconciliation_admin_message": lambda _message: True,
        "funpay_orders_lock": threading.RLock(),
        "load_funpay_orders": lambda: ledger,
        "list_unresolved_deliveries": lambda _ledger: [],
        "bot": bot,
    }
    handler = _load_callback_handler("funpay_delivery_resolve_cmd", namespace)
    message = SimpleNamespace(
        text="/fpdeliveryresolve order-1 confirm_sent 9001 123 456",
        chat=SimpleNamespace(id=42),
    )
    handler(message)
    handler(message)
    assert bot.send_message.call_count == 2
    assert all("уже подтверждена" in call.args[1] for call in bot.send_message.call_args_list)
    assert record["status"] == "completed"


class _FakeReleaseError(Exception):
    pass


def _asset_release_namespace(commit):
    pending = _SlowGetDict(
        {
            "token": {
                "admin_id": 42,
                "expires_at": time.time() + 300,
                "order_key": "order-1",
                "asset_ids": ["123456"],
                "reason": "checked",
            }
        }
    )
    bot = SimpleNamespace(
        answer_callback_query=Mock(),
        send_message=Mock(),
        edit_message_reply_markup=Mock(),
    )
    released = {
        "orders": {
            "order-1": {
                "status": "delivery_failed_assets_released",
                "delivery_asset_release_operation_id": "tx",
            }
        }
    }
    journal = SimpleNamespace(recover_pending=Mock(), commit=commit)
    return pending, bot, {
        "_is_reconciliation_admin_message": lambda _message: True,
        "pending_funpay_asset_releases": pending,
        "pending_funpay_asset_releases_lock": threading.Lock(),
        "SHARED_DATA_LOCK": threading.RLock(),
        "ASSET_RELEASE_JOURNAL": journal,
        "AssetReleaseError": _FakeReleaseError,
        "AssetReleaseTransactionError": type("AssetReleaseTransactionError", (RuntimeError,), {}),
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "is_reconciliation_admin": lambda *_args: True,
        "load_voucher_database": lambda: {"admin_id": 42, "vouchers": {}},
        "load_funpay_orders": lambda: released,
        "load_verified_inventory_cache": lambda: ({"games": {}}, "cache.json", None),
        "reservation_matches_cache": lambda _reservation, _cache: True,
        "load_json": lambda *_args: {},
        "CACHE_FILE": "cache.json",
        "FP_ORDERS_FILE": "orders.json",
        "os": __import__("os"),
        "uuid": __import__("uuid"),
        "reserved_asset_owners": lambda *_args: {},
        "build_asset_release_updates": Mock(
            return_value=({}, {}, {"transaction_id": "tx", "asset_ids": ["123456"]})
        ),
        "restore_reserved_assets": Mock(),
        "time": time,
        "logging": logging,
        "bot": bot,
    }


def test_concurrent_asset_release_confirmations_commit_once():
    commit = Mock()
    _pending, _bot, namespace = _asset_release_namespace(commit)
    confirm = _load_callback_handler("confirm_funpay_assets_release", namespace)

    _run_concurrently(confirm, _private_admin_call("fpassetsreleaseconfirm:token"))

    assert commit.call_count == 1


def test_asset_release_commit_failure_consumes_token_and_blocks_replay():
    namespace_holder = {}
    commit = Mock(side_effect=lambda *_args: (_ for _ in ()).throw(
        namespace_holder["ns"]["AssetReleaseTransactionError"]("PRIVATE_WAL_DETAIL")
    ))
    pending, bot, namespace = _asset_release_namespace(commit)
    namespace_holder["ns"] = namespace
    confirm = _load_callback_handler("confirm_funpay_assets_release", namespace)
    call = _private_admin_call("fpassetsreleaseconfirm:token")

    confirm(call)
    confirm(call)

    assert commit.call_count == 1
    assert "token" not in pending
    messages = [item.args[1] for item in bot.send_message.call_args_list]
    assert any("Не запускай повторную выдачу" in text for text in messages)
    assert not any("PRIVATE_WAL_DETAIL" in text for text in messages)


def test_asset_release_confirmation_rejects_other_admin_or_expired_token():
    for mutate in (
        lambda p: p.update(admin_id=7),
        lambda p: p.update(expires_at=time.time() - 1),
    ):
        commit = Mock()
        pending, _bot, namespace = _asset_release_namespace(commit)
        mutate(pending["token"])
        confirm = _load_callback_handler("confirm_funpay_assets_release", namespace)

        confirm(_private_admin_call("fpassetsreleaseconfirm:token"))

        commit.assert_not_called()


def test_shutdown_waits_for_active_delivery_transports_and_rejects_new_ones():
    source, functions = _bot_functions()
    activity_names = {
        "begin_delivery_transport",
        "finish_delivery_transport",
        "stop_accepting_delivery_transports",
        "wait_for_delivery_transports",
    }
    activity_functions = [
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name in activity_names
    ]
    namespace = {
        "threading": threading,
        "delivery_transport_condition": threading.Condition(),
        "delivery_transports_stopping": False,
        "active_delivery_transports": 0,
    }
    exec(
        compile(ast.Module(body=activity_functions, type_ignores=[]), "bot.py", "exec"),
        namespace,
    )

    assert namespace["begin_delivery_transport"]()
    namespace["stop_accepting_delivery_transports"]()
    assert not namespace["begin_delivery_transport"]()

    wait_started = threading.Event()
    wait_finished = threading.Event()

    def wait_for_active_transport():
        wait_started.set()
        namespace["wait_for_delivery_transports"]()
        wait_finished.set()

    waiter = threading.Thread(target=wait_for_active_transport)
    waiter.start()
    assert wait_started.wait(timeout=2)
    assert not wait_finished.wait(timeout=0.05)

    namespace["finish_delivery_transport"]()
    waiter.join(timeout=2)
    assert not waiter.is_alive()
    assert wait_finished.is_set()
    assert namespace["active_delivery_transports"] == 0

    module = ast.parse(source)
    delivery_functions = {
        node.name: node for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"record_funpay_buyer_input", "execute_delivery"}
    }
    for function in delivery_functions.values():
        called = {
            node.func.id
            for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert {"begin_delivery_transport", "finish_delivery_transport"} <= called

    shutdown_try = next(
        node for node in module.body
        if isinstance(node, ast.Try)
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "release_python_instance_mutex"
            for call in ast.walk(node)
        )
    )
    shutdown_calls = {
        node.func.id: node.lineno
        for node in ast.walk(shutdown_try)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {
            "stop_accepting_delivery_transports",
            "wait_for_delivery_transports",
            "release_python_instance_mutex",
        }
    }
    assert (
        shutdown_calls["stop_accepting_delivery_transports"]
        < shutdown_calls["wait_for_delivery_transports"]
        < shutdown_calls["release_python_instance_mutex"]
    )


def test_parallel_independent_orders_can_send_without_holding_global_lock():
    records = [_record(), _record()]
    barrier = threading.Barrier(2)
    outcomes = []

    def worker(record):
        attempt_id = _begin(record)
        assert attempt_id
        barrier.wait(timeout=2)
        outcomes.append(_complete(record, attempt_id, "sent", "987654"))

    threads = [threading.Thread(target=worker, args=(record,)) for record in records]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)

    assert outcomes == ["offer_sent", "offer_sent"]


def test_mock_transport_is_explicit_and_never_uses_real_steam_transport():
    calls = []

    def mock_transport(recipient, assets):
        calls.append((recipient, list(assets)))
        return "sent", "987654"

    result, _attempt_id = _run_mock_delivery(_record(), mock_transport)

    assert result == "offer_sent"
    assert calls == [("partner-1", ["123456"])]


def test_bot_delivery_writes_claim_before_calling_steam_outside_stock_lock():
    source, functions = _bot_functions()
    module = ast.parse(source)

    for function_name in ("execute_delivery", "record_funpay_buyer_input"):
        function = functions[function_name]
        transport_calls = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "offer_transport"
        ]
        lock_blocks = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.With)
            and any(
                isinstance(item.context_expr, ast.Name)
                and item.context_expr.id in {"delivery_lock", "funpay_orders_lock"}
                for item in node.items
            )
        ]
        claim_calls = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "begin_delivery_attempt"
        ]
        save_calls = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "save_json"
        ]

        assert len(transport_calls) == 1
        assert "offer_transport" in {
            argument.arg for argument in function.args.kwonlyargs
        }
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "send_trade_offer"
            for node in ast.walk(function)
        )
        assert lock_blocks
        assert claim_calls and save_calls
        claim_line = min(call.lineno for call in claim_calls)
        assert any(
            claim_line < call.lineno < transport_calls[0].lineno
            for call in save_calls
        )
        assert any(
            block.end_lineno < transport_calls[0].lineno for block in lock_blocks
        )
        assert not any(
            block.lineno <= transport_calls[0].lineno <= block.end_lineno
            for block in lock_blocks
        )

    for function_name, expected_count in (
        ("record_funpay_buyer_input", 2),
        ("execute_delivery", 1),
    ):
        production_calls = [
            node
            for node in ast.walk(module)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == function_name
        ]
        assert len(production_calls) == expected_count
        assert all(
            any(
                keyword.arg == "offer_transport"
                and isinstance(keyword.value, ast.Name)
                and keyword.value.id == "send_trade_offer"
                for keyword in call.keywords
            )
            for call in production_calls
        )
        if function_name == "record_funpay_buyer_input":
            assert all(
                any(
                    keyword.arg == "report_pre_send_failure"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is True
                    for keyword in call.keywords
                )
                for call in production_calls
            )
        else:
            assert any(
                keyword.arg == "report_pre_send_failure"
                for keyword in production_calls[0].keywords
            )


def test_playerok_remains_read_only_and_legacy_delivery_path_is_removed():
    source, functions = _bot_functions()
    playerok = functions["handle_playerok_event"]
    prohibited_calls = {"send_trade_offer", "execute_delivery"}

    calls = {
        node.func.id
        for node in ast.walk(playerok)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }

    assert not calls.intersection(prohibited_calls)
    assert "_execute_delivery_locked" not in source
    assert "_unused_legacy_delivery_body" not in source
