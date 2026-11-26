import ast
import asyncio
import base64
import json
import logging
import random
import re
import threading
import time
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from delivery_reconciliation import (
    DeliveryReconciliationError,
    RECONCILIATION_REQUIRED_STATUSES,
    requires_order_reconciliation,
)
from funpay_orders import FunPayOrderLedgerError

from operation_guard import (
    OperationBlockedError,
    get_operation_mode,
    require_production_operation,
)
from playerok_monitor import PlayerokMonitor
from steam_inventory import complete_inventory_catalog, game_catalog_verified, SteamCardCatalogError


ROOT = Path(__file__).resolve().parents[1]


def _function_from_bot(name, globals_override=None):
    source = (ROOT / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )
    isolated_module = ast.Module(body=[function], type_ignores=[])
    namespace = {
        "OperationBlockedError": OperationBlockedError,
        "re": re,
        "game_catalog_verified": game_catalog_verified,
        "complete_inventory_catalog": complete_inventory_catalog,
        "SteamCardCatalogError": SteamCardCatalogError,
        "require_production_operation": require_production_operation,
        "RECONCILIATION_REQUIRED_STATUSES": RECONCILIATION_REQUIRED_STATUSES,
        "requires_order_reconciliation": requires_order_reconciliation,
    }
    if name == "record_funpay_buyer_input":
        namespace.update({
            "load_verified_inventory_cache": lambda: ({"games": {}}, "cache.json", None),
            "reservation_matches_cache": lambda _reservation, _cache: True,
        })
    namespace.update(globals_override or {})
    exec(compile(isolated_module, "bot.py", "exec"), namespace)
    return namespace[name]


@pytest.mark.parametrize(
    ("configured_mode", "expected_mode"),
    [
        (None, "safe"),
        ("", "safe"),
        ("unexpected-private-value", "safe"),
        ("Production ", "safe"),
        ("test", "test"),
    ],
)
def test_missing_invalid_or_test_mode_blocks_external_call(
    monkeypatch, caplog, configured_mode, expected_mode
):
    if configured_mode is None:
        monkeypatch.delenv("CARD_BOT_MODE", raising=False)
    else:
        monkeypatch.setenv("CARD_BOT_MODE", configured_mode)
    network_call = Mock()

    with caplog.at_level(logging.WARNING):
        with pytest.raises(OperationBlockedError):
            require_production_operation("test operation")

    assert network_call.call_count == 0
    assert get_operation_mode() == expected_mode
    assert "Blocked external operation test operation" in caplog.text
    if configured_mode == "unexpected-private-value" or configured_mode == "Production ":
        assert configured_mode not in caplog.text


def test_explicit_production_mode_preserves_external_operation_behavior(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    network_call = Mock(return_value="sent")

    require_production_operation("test operation")
    result = network_call("mock payload")

    assert get_operation_mode() == "production"
    assert result == "sent"
    network_call.assert_called_once_with("mock payload")


def test_steam_offer_is_blocked_before_mocked_network_call(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    post = Mock(side_effect=AssertionError("network must not be called"))
    send_trade_offer = _function_from_bot(
        "send_trade_offer",
        {"requests": SimpleNamespace(post=post)},
    )

    result = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock",
        ["123456"],
        "test-order",
    )

    assert result[0] == "unknown"
    assert "заблокирована безопасным режимом" in result[1]
    assert result[2] is None
    post.assert_not_called()


def test_explicit_production_mode_keeps_steam_offer_transport_path(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    response = Mock(status_code=200)
    response.json.return_value = {"tradeofferid": "9001"}
    post = Mock(return_value=response)
    send_trade_offer = _function_from_bot(
        "send_trade_offer",
        {
            "requests": SimpleNamespace(post=post),
            "urllib": urllib,
            "random": random,
            "json": json,
            "time": SimpleNamespace(sleep=Mock()),
            "extract_steam_trade_url": lambda value: value,
            "get_verified_steam_session": lambda: ({"cookie": "mock-cookie", "asf_bot": "mock-account"}, None),
            "asf_command": lambda _command: (True, "PRIVATE_ASF_OUTPUT"),
            "STEAM_LOGIN": "mock-account",
        },
    )

    outcome = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock",
        ["123456"],
        "test-order",
    )

    assert outcome[0] == "sent"
    assert outcome[2] == "9001"
    assert "PRIVATE_ASF_OUTPUT" not in outcome[1]
    post.assert_called_once()


@pytest.mark.parametrize(
    ("asf_ok", "asf_output"),
    [
        (False, "PRIVATE_ASF_ERROR"),
        (True, "private-code=ABCDE"),
    ],
)
def test_steam_auth_does_not_return_unparsed_asf_output(
    monkeypatch, asf_ok, asf_output
):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    public_key = Mock()
    public_key.json.return_value = {
        "response": {
            "publickey_mod": "01",
            "publickey_exp": "01",
            "timestamp": "mock-time",
        }
    }
    auth_start = Mock()
    auth_start.json.return_value = {
        "response": {
            "client_id": "mock-client",
            "request_id": "mock-request",
            "steamid": "76561198000000000",
        }
    }
    requests = SimpleNamespace(
        get=Mock(return_value=public_key),
        post=Mock(return_value=auth_start),
    )
    rsa = SimpleNamespace(
        PublicKey=Mock(return_value="mock-public-key"),
        encrypt=Mock(return_value=b"mock-ciphertext"),
    )
    get_steam_session = _function_from_bot(
        "get_steam_session",
        {
            "requests": requests,
            "rsa": rsa,
            "base64": base64,
            "json": json,
            "logging": logging,
            "re": re,
            "time": time,
            "load_json": lambda *_args: {},
            "SESSION_FILE": "unused-session.json",
            "save_json": Mock(),
            "asf_command": lambda _command: (asf_ok, asf_output),
            "STEAM_LOGIN": "mock-account",
            "STEAM_PASSWORD": "mock-password",
            "STEAM_ID": "76561198000000000",
        },
    )

    session, error = get_steam_session()

    assert session is None
    assert asf_output not in error
    assert requests.post.call_count == 1


def _asf_command_with(monkeypatch, post):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    return _function_from_bot(
        "asf_command",
        {
            "requests": SimpleNamespace(post=post),
            "logging": logging,
            "ASF_IPC_URL": "http://mock-asf/Api/Command",
        },
    )


def test_asf_command_failure_does_not_return_raw_asf_result(monkeypatch):
    response = Mock()
    response.json.return_value = {"Success": False, "Result": "PRIVATE_ASF_ERROR"}
    asf_command = _asf_command_with(monkeypatch, Mock(return_value=response))

    ok, message = asf_command("status")

    assert ok is False
    assert "PRIVATE_ASF_ERROR" not in message


def test_asf_command_transport_error_does_not_return_exception_text(monkeypatch):
    post = Mock(side_effect=RuntimeError("PRIVATE_URL_OR_TOKEN"))
    asf_command = _asf_command_with(monkeypatch, post)

    ok, message = asf_command("status")

    assert ok is False
    assert "PRIVATE_URL_OR_TOKEN" not in message
    assert "RuntimeError" in message


def test_asf_command_non_object_response_is_safe_failure(monkeypatch):
    response = Mock()
    response.json.return_value = ["PRIVATE_ASF_ERROR"]
    asf_command = _asf_command_with(monkeypatch, Mock(return_value=response))

    ok, message = asf_command("status")

    assert ok is False
    assert "PRIVATE_ASF_ERROR" not in message


def test_asf_command_success_keeps_result_for_internal_parsing(monkeypatch):
    response = Mock()
    response.json.return_value = {"Success": True, "Result": "<acc>: ABCDE"}
    asf_command = _asf_command_with(monkeypatch, Mock(return_value=response))

    assert asf_command("2fa acc") == (True, "<acc>: ABCDE")


def test_steam_offer_failure_does_not_echo_server_error_content(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    response = Mock(status_code=200)
    response.json.return_value = {"strError": "PRIVATE_SERVER_RESPONSE"}
    post = Mock(return_value=response)
    send_trade_offer = _function_from_bot(
        "send_trade_offer",
        {
            "requests": SimpleNamespace(post=post),
            "urllib": urllib,
            "random": random,
            "json": json,
            "time": SimpleNamespace(sleep=Mock()),
            "extract_steam_trade_url": lambda value: value,
            "get_verified_steam_session": lambda: ({"cookie": "mock-cookie", "asf_bot": "mock-account"}, None),
            "asf_command": lambda _command: (True, "mock-confirmed"),
            "STEAM_LOGIN": "mock-account",
        },
    )

    outcome = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock",
        ["123456"],
        "test-order",
    )

    assert outcome == (
        "failed",
        "Steam отклонил создание trade offer.",
        None,
    )
    assert "PRIVATE_SERVER_RESPONSE" not in outcome[1]
    assert send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock",
        ["123456"], "test-order", report_pre_send_failure=True,
    )[0] == "failed"


def test_real_funpay_transport_is_blocked_before_external_access(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    send = _function_from_bot("send_trade_offer", {})
    outcome, _, offer_id = send("unused", ["123"], "FunPay-ABC123", report_pre_send_failure=True)
    assert outcome == "failed_before_send"
    assert offer_id is None


def test_transport_marks_session_failure_as_pre_send(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    post = Mock()
    send = _function_from_bot("send_trade_offer", {
        "extract_steam_trade_url": lambda value: value,
        "urllib": urllib, "get_verified_steam_session": lambda: (None, "session unavailable"),
        "requests": SimpleNamespace(post=post),
    })
    result = send(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock",
        ["123456"], "test-order", report_pre_send_failure=True,
    )
    assert result == ("failed_before_send", "session unavailable", None)
    post.assert_not_called()


def test_funpay_raise_failure_reports_sanitized_funpay_reason():
    import html as html_module
    import logging
    import re
    import requests as real_requests

    class _Resp:
        def __init__(self, text="", payload=None):
            self.text = text
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    class _Session:
        cookies = {}

        def get(self, url, **_kwargs):
            if url == "https://funpay.com/":
                data = html_module.escape(json.dumps({"userId": 7, "csrf-token": "t"}))
                return _Resp(f'data-app-data="{data}"')
            if "/users/" in url:
                return _Resp("https://funpay.com/lots/55/trade")
            return _Resp('data-game="9" data-node="55"')

        def post(self, *_args, **_kwargs):
            return _Resp(payload={"error": 1, "msg": "<b>Подождите</b> 3 часа\nSECRET " + "x" * 300})

    fp_state = {}
    updates = []
    raise_lots = _function_from_bot(
        "funpay_ping_and_raise",
        {
            "require_production_operation": lambda _name: None,
            "OperationBlockedError": OperationBlockedError,
            "get_fp_session": lambda: (_Session(), {"auto_raise_funpay": True}, None),
            "update_funpay_config": updates.append,
            "requests": real_requests,
            "re": re,
            "json": json,
            "html": html_module,
            "logging": logging,
            "time": __import__("time"),
            "fp_state": fp_state,
        },
    )

    assert raise_lots(force_raise=True)[0] is True
    status = fp_state["last_raise"]
    assert "0/1" in status and "не полностью подтверждено" in status
    assert "Подождите" not in status and "SECRET" not in status
    assert "<b>" not in status
    assert len(status) < 260
    assert all("last_raise_ts" not in item for item in updates)


def test_unrecognized_funpay_payment_alerts_admin_once():
    import hashlib

    sent, saved = [], []
    alert = _function_from_bot(
        "_alert_unrecognized_funpay_payment",
        {
            "extract_order_number": lambda text: "ABC123",
            "hashlib": hashlib,
            "time": time,
            "update_funpay_config": lambda **kw: saved.append(kw),
            "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
        },
    )
    text = "Покупатель оплатил заказ #ABC123 " + "x" * 400

    assert alert(1, "55", "Buyer", text, {}) is True
    assert len(sent) == 1
    assert "ABC123" in sent[0][1] and "не распознана" in sent[0][1]
    assert len(sent[0][1]) < 500
    assert saved[0]["mapping_updates"]["unrecognized_payment_alerts"].keys() == {"ABC123"}

    assert alert(1, "55", "Buyer", text, {"unrecognized_payment_alerts": {"ABC123": 1}}) is False
    assert len(sent) == 1


def test_unnumbered_payment_is_rejected_before_registration_or_reservation():
    import funpay_orders

    register_payment = Mock()
    reserve = Mock()
    load = Mock()
    register = _function_from_bot(
        "register_funpay_payment",
        {
            "extract_order_number": funpay_orders.extract_order_number,
            "FunPayOrderLedgerError": FunPayOrderLedgerError,
            "register_payment": register_payment,
            "reserve_funpay_order": reserve,
            "load_funpay_orders": load,
        },
    )
    for text in (
        "Покупатель оплатил Steam карточки, 1 сет",
        "Покупатель оплатил Steam карточки, 1 сет, повтор",
        "Order paid. Steam cards 1 set",
        "Order payment received. Steam cards 1 set",
    ):
        for message_id in (None, 42, 43):
            with pytest.raises(FunPayOrderLedgerError, match="Номер заказа"):
                register("55", "Buyer", text, 1, 1, payment_message_id=message_id)

    load.assert_not_called()
    register_payment.assert_not_called()
    reserve.assert_not_called()


def test_unnumbered_payment_alert_explains_manual_review():
    import hashlib
    import funpay_orders

    sent = []
    alert = _function_from_bot(
        "_alert_unrecognized_funpay_payment",
        {
            "extract_order_number": funpay_orders.extract_order_number,
            "hashlib": hashlib,
            "time": time,
            "update_funpay_config": Mock(),
            "bot": SimpleNamespace(send_message=lambda *args: sent.append(args)),
        },
    )

    assert alert(1, "55", "Buyer", "Order paid. Steam cards 1 set", {})
    assert "номер заказа не распознан" in sent[0][1]
    assert "выдача не создана" in sent[0][1]


def test_open_funpay_order_labels_lists_waiting_orders_and_never_raises():
    orders = {"orders": {"k1": {"funpay_order_number": "AB1"}, "k2": {"key": "k2"}}}
    labels = _function_from_bot(
        "_open_funpay_order_labels",
        {
            "load_funpay_orders": lambda: orders,
            "open_orders_for_chat": lambda o, node: list(o.values()),
            "logging": logging,
        },
    )
    assert labels("55") == "AB1, k2"

    broken = _function_from_bot(
        "_open_funpay_order_labels",
        {
            "load_funpay_orders": Mock(side_effect=RuntimeError("boom")),
            "open_orders_for_chat": lambda *_a: [],
            "logging": logging,
        },
    )
    assert broken("55") == ""


def test_disabled_funpay_input_notifies_once_and_is_not_marked_handled():
    sent, saved = [], []
    notify = _function_from_bot(
        "_notify_disabled_funpay_input_once",
        {
            "update_funpay_config": lambda **kw: saved.append(kw),
            "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
        },
    )

    assert notify(1, "55", "sig-1", "отключена", {}) is True
    assert len(sent) == 1 and "останется доступным" in sent[0][1]
    assert saved == [{"mapping_updates": {"disabled_input_notified": {"55": "sig-1"}}}]

    cfg = {"disabled_input_notified": {"55": "sig-1"}}
    assert notify(1, "55", "sig-1", "отключена", cfg) is False
    assert len(sent) == 1
    assert notify(1, "55", "sig-2", "отключена", cfg) is True


def test_disabled_input_branch_skips_handled_fingerprint_and_seen_update():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index('if retrying_disabled and input_result not in')
    end = source.index('if input_result == "ambiguous":', start)
    block = source[start:end]

    # Ordinary results still persist the handled fingerprint.
    assert 'not retrying_disabled and input_result not in {"ambiguous", "disabled", "unmatched"}' in block
    assert "_persist_funpay_input_handled(node_id, input_signature)" in block

    # Both deferred results notify once and skip the final seen update via continue.
    unmatched_part = block[block.index('if input_result == "unmatched":'):block.index('if input_result == "disabled":')]
    disabled_part = block[block.index('if input_result == "disabled":'):]
    assert "_notify_unmatched_funpay_input_once" in unmatched_part
    assert "_persist_funpay_input_handled" not in unmatched_part
    assert unmatched_part.rstrip().endswith("continue")
    assert "_notify_disabled_funpay_input_once" in disabled_part
    assert "_persist_funpay_input_handled" not in disabled_part
    assert disabled_part.rstrip().endswith("continue")
    assert "if backlog_remaining and not retrying_disabled:" in unmatched_part
    assert "deferred_input_events[node_id] = input_signature" in unmatched_part
    assert disabled_part.index("_update_disabled_funpay_input(") < disabled_part.index(
        "_notify_disabled_funpay_input_once("
    )
    assert "seen_input_events[node_id] = input_signature" in disabled_part


def test_unmatched_funpay_input_notifies_once_and_is_not_marked_handled():
    sent, saved = [], []
    notify = _function_from_bot(
        "_notify_unmatched_funpay_input_once",
        {
            "update_funpay_config": lambda **kw: saved.append(kw),
            "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
        },
    )

    assert notify(1, "55", "sig-1", "заказ не найден.", {}) is True
    assert len(sent) == 1 and "один раз" in sent[0][1]
    assert saved == [{"mapping_updates": {"unmatched_input_notified": {"55": "sig-1"}}}]
    assert notify(1, "55", "sig-1", "x", {"unmatched_input_notified": {"55": "sig-1"}}) is False
    assert len(sent) == 1

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index('if retrying_disabled and input_result not in')
    block = source[start:source.index('if input_result == "disabled":', start)]
    assert "_notify_unmatched_funpay_input_once" in block
    assert block.rstrip().endswith("continue")


def test_crashing_funpay_input_is_reported_once_and_does_not_stall_loop():
    sent, saved = [], []
    notify = _function_from_bot(
        "_notify_failed_funpay_input_once",
        {
            "update_funpay_config": lambda **kw: saved.append(kw),
            "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
        },
    )
    assert notify(1, "55", "sig-1", {}) is True
    assert len(sent) == 1 and "не отправлялись" in sent[0][1]
    assert saved == [{"mapping_updates": {"failed_input_notified": {"55": "sig-1"}}}]
    assert notify(1, "55", "sig-1", {"failed_input_notified": {"55": "sig-1"}}) is False
    assert len(sent) == 1

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("record_funpay_buyer_input(\n                        node_id,")
    except_start = source.index("except Exception:", start)
    notify_call = "_notify_failed_funpay_input_once(admin_id, node_id, input_signature, cfg)"
    notify_pos = source.index(notify_call, except_start)
    # The except branch is the indented lines up to the first dedent below it.
    branch_lines = []
    for line in source[except_start:].splitlines()[1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= 16:
            break
        branch_lines.append(line)
    block = "\n".join(branch_lines)
    assert source.index("record_funpay_buyer_input(", start) < except_start < notify_pos
    assert "_notify_failed_funpay_input_once" in block
    assert "_persist_funpay_input_handled" not in block
    assert block.rstrip().endswith("continue")


def test_payment_without_reserve_does_not_promise_trade_url():
    text = _function_from_bot("_funpay_payment_admin_text")
    ok = text({"status": "reserved", "reservation": {"asset_ids": ["1"]}}, "ABC", "Buyer", 1, 1)
    assert "Резерв: reserved" in ok and "Ожидается trade-ссылка" in ok
    for record in ({"status": "review", "reservation": None}, {"status": "awaiting_input"}):
        bad = text(record, "ABC", "Buyer", 1, 1)
        assert "Резерв НЕ создан" in bad and "Ожидается trade-ссылка" not in bad


def test_funpay_raise_and_chat_mutations_are_blocked_before_session_creation(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    session = Mock(side_effect=AssertionError("network must not be called"))
    globals_override = {
        "requests": SimpleNamespace(Session=session),
        "fp_state": {},
    }
    raise_lots = _function_from_bot("funpay_ping_and_raise", globals_override)
    send_chat = _function_from_bot("send_funpay_chat_message", globals_override)

    assert raise_lots(force_raise=True)[0] is False
    assert send_chat("mock-node", "mock message")[0] is False
    session.assert_not_called()


def test_funpay_session_factory_blocks_read_only_watcher_in_safe_mode(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    session = Mock(side_effect=AssertionError("network must not be called"))
    get_fp_session = _function_from_bot(
        "get_fp_session",
        {
            "require_production_operation": require_production_operation,
            "OperationBlockedError": OperationBlockedError,
            "requests": SimpleNamespace(Session=session),
            "load_json": lambda *_args: {"golden_key": "mock-key"},
            "FP_CONFIG_FILE": "unused",
            "fp_state": {},
        },
    )
    result = get_fp_session()
    assert result[0] is None
    assert result[1] is None
    assert "заблокирована безопасным режимом" in result[2]
    session.assert_not_called()


def test_funpay_attachment_download_is_guarded_before_request(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    from funpay_orders import download_text_attachment

    session = Mock()
    with pytest.raises(OperationBlockedError):
        download_text_attachment(session, "https://funpay.com/file/mock.txt")

    session.get.assert_not_called()


def test_funpay_unread_watcher_cannot_open_network_session_in_test_mode(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    session = Mock(side_effect=AssertionError("network must not be called"))
    get_fp_session = _function_from_bot(
        "get_fp_session",
        {
            "requests": SimpleNamespace(Session=session),
            "load_json": lambda *_args: {"golden_key": "mock-key"},
            "FP_CONFIG_FILE": "unused",
            "fp_state": {},
        },
    )
    watcher = _function_from_bot(
        "funpay_check_unread_chats",
        {
            "load_json": lambda *_args: {"admin_id": 123},
            "DB_FILE": "unused",
            "get_fp_session": get_fp_session,
        },
    )
    assert watcher() is False
    session.assert_not_called()


def test_playerok_monitor_does_not_create_thread_or_account_in_test_mode(
    monkeypatch,
):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    monitor = PlayerokMonitor(token="mock-playerok-token")

    assert monitor.start() is False
    assert monitor.status()["state"] == "blocked_by_policy"
    assert monitor._thread is None
    with pytest.raises(OperationBlockedError):
        asyncio.run(monitor._run())


def test_telegram_api_startup_is_guarded_before_client_creation():
    source = (ROOT / "bot.py").read_text(encoding="utf-8-sig")
    mode_gate = source.index('require_production_operation("Telegram bot startup")')
    telegram_client = source.index("bot = telebot.TeleBot(TG_TOKEN)")
    telegram_request = source.index("bot.get_me()", telegram_client)
    instance_gate = source.index('raise SystemExit(23)', telegram_client)
    assert mode_gate < telegram_client < instance_gate < telegram_request


@pytest.mark.parametrize("operation_mode", ["test", "invalid", ""])
def test_safe_bot_entrypoint_stops_before_clients_or_runtime(tmp_path, operation_mode):
    import os
    import subprocess
    import sys

    data_dir = tmp_path / "must-not-be-created"
    probe = """
import runpy
import socket
import sys
import telebot
from operation_guard import OperationBlockedError

def unexpected(*args, **kwargs):
    raise AssertionError("external client or network access before startup gate")

telebot.TeleBot = unexpected
socket.socket.connect = unexpected
try:
    runpy.run_path(sys.argv[1], run_name="__main__")
except OperationBlockedError:
    print("STARTUP_BLOCKED")
else:
    raise AssertionError("bot startup was not blocked")
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT / "bot.py")],
        cwd=ROOT,
        env={
            **os.environ,
            "CARD_BOT_MODE": operation_mode,
            "CARDBOT_DATA_DIR": str(data_dir),
            "TG_TOKEN": "dummy-token",
            "STEAM_PASSWORD": "",
            "PLAYEROK_TOKEN": "",
        },
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "STARTUP_BLOCKED"
    assert not data_dir.exists()


def test_repeated_transport_calls_cannot_bypass_test_mode(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "test")
    post = Mock(side_effect=AssertionError("network must not be called"))
    send_trade_offer = _function_from_bot(
        "send_trade_offer",
        {"requests": SimpleNamespace(post=post)},
    )

    for _ in range(2):
        result = send_trade_offer("not-used", [], "test-order")
        assert result[0] == "unknown"
    post.assert_not_called()


def test_inventory_refresh_stops_on_steam_session_error_without_touching_cache():
    get = Mock(side_effect=AssertionError("inventory must not be requested"))
    save = Mock(side_effect=AssertionError("cache must not be overwritten"))
    refresh = _function_from_bot(
        "update_inventory_cache",
        {
            "require_production_operation": lambda *_a, **_k: None,
            "get_verified_steam_session": lambda: (None, "Steam отклонил автологин."),
            "requests": SimpleNamespace(get=get),
            "save_json": save,
        },
    )

    cache, error = refresh()

    assert cache is None
    assert "Steam отклонил автологин." in error and "Кэш склада не изменён" in error
    get.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("tradable", [1, 0, None, "1", True])
def test_inventory_refresh_reports_only_aggregated_counters(tradable):
    import logging
    import random
    import time
    from contextlib import nullcontext

    def tag(name):
        return {"internal_name": name, "category": "Game", "localized_tag_name": "Game A"}

    assets = [{"assetid": str(i), "classid": c, "instanceid": "0"} for i, c in enumerate(["1", "2", "3", "4"], 1)]
    descriptions = {
        "1_0": {"tags": [tag("item_class_2"), tag("cardborder_0")], "name": "Card 1", "tradable": 1},
        "2_0": {"tags": [tag("item_class_2"), tag("cardborder_1")], "name": "Card 2"},
        "3_0": {"tags": [tag("item_class_2"), tag("cardborder_0")], "name": "Card 3", "tradable": tradable},
        "4_0": {"tags": [tag("item_class_3")], "name": "Background"},
    }
    saved = []
    diagnostics = {}
    refresh = _function_from_bot(
        "update_inventory_cache",
        {
            "require_production_operation": lambda *_args: None,
            "get_verified_steam_session": lambda: (
                {"cookie": "secret-cookie", "steam_id": "76561198000000001", "account_id": "acc_a"},
                None,
            ),
            "get_active_steam_account": lambda: {"account_id": "acc_a", "steam_id": "76561198000000001"},
            "normalize_steam_id": lambda value: value,
            "inventory_cache_path": lambda account: "cache-" + account["account_id"] + ".json",
            "load_json": lambda *_args: {},
            "cache_binding_error": lambda *_args: None,
            "collect_inventory_pages": lambda _fetch: (assets, descriptions),
            "SteamInventoryRateLimitError": type("RateLimit", (Exception,), {}),
            "SteamInventoryPaginationError": type("Pagination", (Exception,), {}),
            "funpay_orders_lock": nullcontext(),
            "delivery_lock": nullcontext(),
            "load_funpay_orders": lambda: {"orders": {}},
            "load_voucher_reservations": lambda: {},
            "apply_reserved_assets_to_cache": lambda cache, **_k: cache,
            "save_json": lambda _path, data: saved.append(data),
            "CACHE_FILE": "cache.json",
            "STEAM_ID": "1",
            "INVENTORY_REFRESH_DIAGNOSTICS": diagnostics,
            "random": random,
            "time": time,
            "logging": logging,
            "requests": SimpleNamespace(get=Mock(side_effect=AssertionError("no network"))),
        },
    )

    cache, error = refresh()

    expected_cards = 2 if type(tradable) is int and tradable == 1 else 1
    assert error is None and cache["total_cards"] == expected_cards
    assert cache["games"]["Game A"]["Card 3"] == (["3"] if expected_cards == 2 else [])
    assert diagnostics == {
        "items_count": 4,
        "descriptions_count": 4,
        "card_candidates_count": 3,
        "normal_cards_count": 2,
        "total_cards": expected_cards,
    }
    assert "secret-cookie" not in repr(diagnostics)
    assert len(saved) == 1 and saved[0]["total_cards"] == expected_cards
    assert saved[0]["steam_account"] == {"account_id": "acc_a", "steam_id": "76561198000000001"}


STEAM_A = "76561198000000001"
STEAM_B = "76561198000000002"


def _verified_session_fn(session_cookie, active=True, steam_id=STEAM_A):
    from steam_accounts import session_mismatch_error

    account = {"account_id": "acc_a", "asf_bot": "acc_a", "display_name": "A", "steam_id": steam_id}
    return _function_from_bot(
        "get_verified_steam_session",
        {
            "get_active_steam_account": lambda: account if active else None,
            "resolve_steam_account_id": lambda acc: (steam_id, None),
            "get_steam_session": lambda **_k: (session_cookie, None),
            "session_mismatch_error": session_mismatch_error,
        },
    )


def test_verified_session_accepts_only_cookie_of_the_active_steam_id():
    ctx, error = _verified_session_fn(f"{STEAM_A}%7C%7Ctoken")()
    assert error is None and ctx["steam_id"] == STEAM_A and ctx["account_id"] == "acc_a"

    ctx, error = _verified_session_fn(f"{STEAM_B}%7C%7Ctoken")()
    assert ctx is None and "другому аккаунту" in error
    assert "token" not in error

    ctx, error = _verified_session_fn("no-steamid-cookie")()
    assert ctx is None and error

    ctx, error = _verified_session_fn(f"{STEAM_A}%7C%7Ctoken", active=False)()
    assert ctx is None and "не выбран" in error


def test_mismatched_steam_session_blocks_inventory_refresh():
    get = Mock(side_effect=AssertionError("inventory must not be requested"))
    save = Mock(side_effect=AssertionError("cache must not be overwritten"))
    refresh = _function_from_bot(
        "update_inventory_cache",
        {
            "require_production_operation": lambda *_a, **_k: None,
            "get_verified_steam_session": _verified_session_fn(f"{STEAM_B}%7C%7Ctoken"),
            "requests": SimpleNamespace(get=get),
            "save_json": save,
        },
    )

    cache, error = refresh()

    assert cache is None and "другому аккаунту" in error and "Кэш склада не изменён" in error
    get.assert_not_called()
    save.assert_not_called()


def test_mismatched_steam_session_blocks_trade_offer():
    post = Mock(side_effect=AssertionError("trade must not be sent"))
    send_trade_offer = _function_from_bot(
        "send_trade_offer",
        {
            "requests": SimpleNamespace(post=post),
            "require_production_operation": lambda *_a, **_k: None,
            "urllib": urllib,
            "random": random,
            "json": json,
            "time": SimpleNamespace(sleep=Mock()),
            "extract_steam_trade_url": lambda value: value,
            "get_verified_steam_session": _verified_session_fn(f"{STEAM_B}%7C%7Ctoken"),
            "asf_command": Mock(side_effect=AssertionError("ASF must not be called")),
        },
    )

    status, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=mock", ["123456"], "order"
    )

    assert status == "failed" and offer_id is None and "другому аккаунту" in message
    post.assert_not_called()


@pytest.mark.parametrize("use_selected_account", [False, True])
def test_foreign_saved_session_is_not_reused_for_selected_account(use_selected_account):
    get = Mock(side_effect=AssertionError("no login for a foreign session"))
    get_steam_session = _function_from_bot(
        "get_steam_session",
        {
            "require_production_operation": lambda *_a, **_k: None,
            "load_json": lambda *_a: {"steamLoginSecure": f"{STEAM_B}%7C%7Ctoken", "timestamp": time.time()},
            "cookie_steam_id": __import__("steam_accounts").cookie_steam_id,
            "time": time,
            "requests": SimpleNamespace(get=get),
            "save_json": Mock(side_effect=AssertionError("must not overwrite")),
            "STEAM_ID": STEAM_A,
            "STEAM_LOGIN": "acc_a",
            "SESSION_FILE": "legacy.json",
        },
    )
    account = {"asf_bot": "acc_a", "session_file": "acc_a.json", "steam_id": STEAM_A}

    cookie, error = get_steam_session(account=account if use_selected_account else None)

    assert cookie is None and "другому Steam-аккаунту" in error
    get.assert_not_called()


def _pick_cards_for(cache, active_id):
    from steam_accounts import cache_binding_error

    account = {"account_id": active_id, "steam_id": STEAM_A if active_id == "acc_a" else STEAM_B}
    return _function_from_bot(
        "pick_cards_for_sets",
        {
            "load_verified_inventory_cache": lambda: (
                cache, "cache.json", cache_binding_error(cache, account, True)
            ),
            "apply_reserved_assets_to_cache": lambda data, **_k: data,
            "inventory_cache_account_error": lambda data: cache_binding_error(data, account, True),
            "inventory_cache_freshness_error": lambda _data: None,
        },
    )


def _cache_for(account_id, steam_id):
    games = {"Game": {f"730-c{i}": ["a%d" % i] for i in range(5)}}
    return {"card_catalog_version": 1, "card_catalog": {"Game": {"app_id": "730", "card_names": list(games["Game"])}}, "updated_at": time.time(), "games": games, "steam_account": {"account_id": account_id, "steam_id": steam_id}}


def test_inventory_cache_of_account_a_is_not_used_for_account_b():
    cache = _cache_for("acc_a", STEAM_A)

    assets, _info, error = _pick_cards_for(cache, "acc_b")(1)
    assert assets is None and "другому Steam-аккаунту" in error

    assets, _info, error = _pick_cards_for(_cache_for("acc_a", STEAM_A), "acc_a")(1)
    assert error is None and len(assets) == 5


def test_steam_accounts_state_pure_helpers():
    from steam_accounts import cache_binding_error, cookie_steam_id, normalize_accounts_state

    assert cookie_steam_id(f"{STEAM_A}%7C%7Ctoken") == STEAM_A
    assert cookie_steam_id("garbage") == ""
    state = normalize_accounts_state(
        {"active": "bad id!", "accounts": {"acc_a": {"steam_id": STEAM_A}, "bad id!": {}}}
    )
    assert list(state["accounts"]) == ["acc_a"] and state["active"] is None
    legacy = {"account_id": "legacy", "steam_id": STEAM_A}
    assert cache_binding_error({"games": {}}, legacy, False) is None
    assert cache_binding_error({"games": {}}, legacy, True)
    assert cache_binding_error({"steam_account": {"account_id": "x", "steam_id": STEAM_A}}, legacy, True)


def _select_account_fn(state, owners, saved):
    from contextlib import nullcontext
    return _function_from_bot(
        "select_steam_account",
        {
            "is_valid_account_id": __import__("steam_accounts").is_valid_account_id,
            "LEGACY_ACCOUNT_ID": "legacy",
            "list_steam_accounts": lambda: (
                [
                    {"account_id": "acc_a", "steam_id": STEAM_A},
                    {"account_id": "acc_b", "steam_id": STEAM_B},
                ],
                None,
            ),
            "load_steam_accounts_state": lambda: state,
            "SHARED_DATA_LOCK": nullcontext(),
            "asf_bots_info": lambda: ({}, None),
            "migrate_legacy_steam_reservations": lambda _bots: None,
            "FunPayOrderLedgerError": FunPayOrderLedgerError,
            "AssetReleaseTransactionError": RuntimeError,
            "_steam_account_switch_blocker": lambda *_args: owners,
            "save_json": lambda _path, data: saved.append(data),
            "STEAM_ACCOUNTS_FILE": "accounts.json",
        },
    )


def test_select_steam_account_switches_only_without_reservations():
    def fresh():
        return {"active": "acc_a", "accounts": {"acc_a": {"asf_bot": "acc_a", "display_name": "A", "steam_id": STEAM_A}}}

    saved = []
    ok, _msg = _select_account_fn(fresh(), None, saved)("acc_b")
    assert ok and saved[0]["active"] == "acc_b"
    assert saved[0]["accounts"]["acc_b"]["steam_id"] == STEAM_B

    saved = []
    ok, msg = _select_account_fn(fresh(), "Есть незавершённые резервы", saved)("acc_b")
    assert not ok and "резервы" in msg and not saved

    ok, _msg = _select_account_fn(fresh(), None, saved)("unknown")
    assert not ok and not saved
    ok, _msg = _select_account_fn(fresh(), None, saved)("bad id!")
    assert not ok and not saved


def test_steam_accounts_callback_is_admin_only():
    answered = []
    selected = Mock()
    handler = _function_from_bot(
        "handle_steam_accounts_callback",
        {
            "load_json": lambda *_a: {"admin_id": 1},
            "DB_FILE": "db.json",
            "bot": SimpleNamespace(
                callback_query_handler=lambda **_k: (lambda fn: fn),
                answer_callback_query=lambda _id, text=None, show_alert=False: answered.append(text),
                send_message=Mock(),
            ),
            "select_steam_account": selected,
        },
    )
    intruder = SimpleNamespace(
        id="1", data="stacc:sel:acc_b", from_user=SimpleNamespace(id=2),
        message=SimpleNamespace(chat=SimpleNamespace(id=2, type="private")),
    )

    handler(intruder)

    assert answered == ["Нет доступа."]
    selected.assert_not_called()


def test_safe_mode_transport_guards_precede_external_calls():
    source = (ROOT / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    guarded_functions = {
        "send_trade_offer": "requests.post",
        "funpay_ping_and_raise": "get_fp_session",
        "send_funpay_chat_message": "get_fp_session",
        "get_steam_session": "requests.get",
        "update_inventory_cache": "requests.get",
        "asf_command": "requests.post",
    }

    for name, downstream_name in guarded_functions.items():
        function = next(
            node for node in module.body
            if isinstance(node, ast.FunctionDef) and node.name == name
        )
        guard_calls = [
            node.lineno for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "require_production_operation"
        ]
        downstream_calls = [
            node.lineno for node in ast.walk(function)
            if isinstance(node, ast.Call)
            and (
                isinstance(node.func, ast.Name)
                and node.func.id == downstream_name
                or isinstance(node.func, ast.Attribute)
                and node.func.attr == downstream_name.split(".")[-1]
            )
        ]
        assert guard_calls, name
        assert downstream_calls, name
        assert min(guard_calls) < min(downstream_calls), name


def test_funpay_input_fingerprint_saved_right_after_delivery_decision():
    updates = []
    persist = _function_from_bot(
        "_persist_funpay_input_handled",
        {"update_funpay_config": lambda **kw: updates.append(kw)},
    )
    persist(42, "sig")
    assert updates == [{"mapping_updates": {"seen_input_events": {"42": "sig"}}}]

    source = (ROOT / "bot.py").read_text(encoding="utf-8-sig")
    poll = next(
        n for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "funpay_check_unread_chats"
    )
    lines = {}
    for node in ast.walk(poll):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            lines.setdefault(node.func.id, []).append(node.lineno)
    assert min(lines["record_funpay_buyer_input"]) < min(lines["_persist_funpay_input_handled"])
    assert min(lines["_persist_funpay_input_handled"]) < min(lines["_report_funpay_input_result"])


@pytest.mark.parametrize(
    "result", ["review", "buyer_mismatch", "identity_review", "invalid_identity", "recipient_mismatch"]
)
def test_funpay_fail_closed_input_results_notify_admin(result):
    sent = []
    report = _function_from_bot(
        "_report_funpay_input_result",
        {"bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a))},
    )
    report(1, "77", {"key": "k1", "funpay_order_number": "ABC"}, result, "детали", "chat_trade_url")
    assert len(sent) == 1
    assert "ABC" in sent[0][1] and result in sent[0][1]
    assert "не отправлялись" in sent[0][1]


def test_refund_during_send_is_reported_with_existing_offer_id():
    sent = []
    report = _function_from_bot(
        "_report_funpay_input_result",
        {"bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a))},
    )
    record = {"key": "k1", "funpay_order_number": "ABC", "steam_trade_offer_id": "98765"}
    report(1, "77", record, "refund_review", "", "chat_trade_url")
    assert len(sent) == 1
    assert "ABC" in sent[0][1] and "#98765" in sent[0][1] and "/fpuncertain" in sent[0][1]

    sent.clear()
    report(1, "77", {"key": "k1", "funpay_order_number": "ABC"}, "refund_review", "", "chat_trade_url")
    assert len(sent) == 1 and "#" not in sent[0][1].split("ABC", 1)[1].split("возвращён")[0]


def test_changed_delivery_binding_is_reported_not_silent_duplicate():
    import contextlib
    from delivery_lifecycle import begin_delivery_attempt as real_begin

    record = {
        "key": "k3", "node_id": "77", "status": "awaiting_input", "buyer": "Buyer",
        "buyer_id": "5", "delivery_buyer_name": "someone else", "funpay_order_number": "ABC",
        "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {"k3": record}}
    saved, transport_calls = [], []
    fn = _function_from_bot(
        "record_funpay_buyer_input",
        {
            "re": re,
            "logging": logging,
            "time": time,
            "extract_steam_trade_url": lambda url: url,
            "funpay_orders_lock": contextlib.nullcontext(),
            "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
            "load_funpay_orders": lambda: data,
            "find_open_order_for_chat": lambda orders, node: record,
            "open_orders_for_chat": lambda orders, node: [record],
            "save_json": lambda *a: saved.append(a),
            "FP_ORDERS_FILE": "orders.json",
            "begin_delivery_attempt": real_begin,
            "load_voucher_reservations": lambda: {},
            "reserved_asset_owners": lambda orders, vouchers: {"1001": "FunPay k3"},
            "FunPayOrderLedgerError": RuntimeError,
        },
    )
    result = fn(
        "77",
        "https://steamcommunity.com/tradeoffer/new/?partner=222&token=abc",
        "chat_trade_url",
        buyer_name="Buyer",
        buyer_id="5",
        offer_transport=lambda *a: transport_calls.append(a),
    )
    assert result[1] == "review"
    assert record["status"] == "awaiting_input" and "delivery_attempt_id" not in record
    assert not transport_calls and not saved

    sent = []
    report = _function_from_bot(
        "_report_funpay_input_result",
        {"bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a))},
    )
    report(1, "77", result[0], result[1], result[2], "chat_trade_url")
    assert len(sent) == 1 and "ABC" in sent[0][1]


def test_no_stock_review_order_retries_reservation_on_new_input():
    import contextlib

    def run(record):
        data = {"orders": {"k4": record}}
        reserve_calls = []

        def reserve(rec, ledger):
            reserve_calls.append(rec["key"])
            return False, "нет склада"

        fn = _function_from_bot(
            "record_funpay_buyer_input",
            {
                "re": re, "logging": logging, "time": time,
                "extract_steam_trade_url": lambda url: url,
                "funpay_orders_lock": contextlib.nullcontext(),
                "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
                "load_funpay_orders": lambda: data,
                "find_open_order_for_chat": lambda orders, node: record,
                "open_orders_for_chat": lambda orders, node: [record],
                "save_json": lambda *a: None,
                "FP_ORDERS_FILE": "orders.json",
                "reserve_funpay_order": reserve,
                "FunPayOrderLedgerError": RuntimeError,
            },
        )
        result = fn(
            "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=abc",
            "chat_trade_url", buyer_name="Buyer", buyer_id="5",
            offer_transport=lambda *a: pytest.fail("transport must not run"),
        )
        return result[1], reserve_calls

    base = {"key": "k4", "node_id": "77", "buyer": "Buyer", "buyer_id": "5", "sets_total": 1}
    assert run({**base, "status": "review", "reservation": None}) == ("no_stock", ["k4"])
    assert run({**base, "status": "review", "reservation": {"asset_ids": ["1"]}}) == ("review", [])
    assert run({**base, "status": "review", "reservation": None, "delivery_attempt_id": "a"}) == ("review", [])


def test_payment_registration_crash_alerts_admin_once_and_continues():
    sent, saved = [], []
    alert = _function_from_bot(
        "_alert_failed_funpay_payment",
        {
            "hashlib": __import__("hashlib"),
            "time": time,
            "extract_order_number": lambda text: "ABC123",
            "update_funpay_config": lambda **kw: saved.append(kw),
            "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
        },
    )
    assert alert(1, "55", "Buyer", "оплачен заказ #ABC123", {}) is True
    assert len(sent) == 1 and "ABC123" in sent[0][1] and "не отправлялись" in sent[0][1]
    assert list(saved[0]["mapping_updates"]["failed_payment_alerts"]) == ["ABC123"]
    assert alert(1, "55", "Buyer", "x", {"failed_payment_alerts": {"ABC123": 1}}) is False
    assert len(sent) == 1

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("record, created = register_funpay_payment(")
    block = source[source.rindex("try:", 0, start):source.index("if record is None:", start)]
    assert "except Exception:" in block and "_alert_failed_funpay_payment" in block
    assert block.rstrip().endswith("continue")


@pytest.mark.parametrize(
    ("status", "expected_status"),
    [(status, status) for status in (
        "sending", "delivery_uncertain", "offer_sent", "offer_pending_confirmation",
        "completed", "refund_review",
    )] + [("awaiting_input", "awaiting_input")],
)
def test_replayed_payment_with_different_buyer_preserves_delivery_state(status, expected_status):
    import contextlib
    import copy
    import delivery_lifecycle
    import funpay_orders

    record = {
        "key": "fp-order-ABC123", "node_id": "77", "buyer": "Buyer",
        "buyer_id": "555", "status": status, "delivery_attempt_id": "attempt",
        "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {record["key"]: record}}
    persisted = []
    reserve = Mock()
    register = _function_from_bot(
        "register_funpay_payment",
        {
            "funpay_orders_lock": contextlib.nullcontext(),
            "load_funpay_orders": lambda: data,
            "extract_order_number": funpay_orders.extract_order_number,
            "register_payment": funpay_orders.register_payment,
            "save_json": lambda _path, value: persisted.append(copy.deepcopy(value)),
            "FP_ORDERS_FILE": "unused",
            "reserve_funpay_order": reserve,
            "logging": logging,
        },
    )

    returned, created = register(
        "77", "Buyer", "Заказ #ABC123 оплачен", 1, 1, buyer_id="999"
    )

    assert returned is record and created is False
    assert record["buyer_identity_conflict"] is True
    assert record["status"] == expected_status
    assert persisted[-1]["orders"][record["key"]]["status"] == expected_status
    reserve.assert_not_called()
    if status == "sending":
        restarted = copy.deepcopy(persisted[-1]["orders"][record["key"]])
        assert delivery_lifecycle.recover_interrupted_delivery(
            restarted, state_field="status", uncertain_state="delivery_uncertain"
        )
        assert restarted["status"] == "delivery_uncertain"
        result = delivery_lifecycle.complete_delivery_attempt(
            record, state_field="status", attempt_id="attempt", outcome="unknown",
            offer_id=None, sent_state="offer_sent", uncertain_state="delivery_uncertain",
            failed_state="retry_required", created_unconfirmed_state="offer_pending_confirmation",
            asset_ids_field="reservation.asset_ids",
            preserve_state_if=lambda current: bool(current.get("funpay_refunded"))
            or current.get("status") == "identity_review",
        )
        assert result == record["status"] == "delivery_uncertain"


def test_replayed_payment_fills_missing_payment_evidence_without_overwriting_it():
    import contextlib
    import funpay_orders

    record = {
        "key": "fp-order-ABC123", "node_id": "77", "buyer": "Buyer",
        "buyer_id": "555", "status": "awaiting_input", "reservation": None,
    }
    data = {"orders": {record["key"]: record}}
    saved = []

    def save(_path, value):
        saved.append(value)

    def reserve(order, _data):
        order["status"] = "reserved"
        return True, "ok"

    register = _function_from_bot("register_funpay_payment", {
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data,
        "extract_order_number": funpay_orders.extract_order_number,
        "register_payment": funpay_orders.register_payment,
        "save_json": save, "FP_ORDERS_FILE": "unused",
        "reserve_funpay_order": reserve, "logging": logging,
    })

    result, created = register(
        "77", "Buyer", "Заказ #ABC123 оплачен", 1, 1,
        buyer_id="555", payment_message_id=42,
    )
    assert result is record and not created
    assert record["payment_chat_id"] == "77"
    assert record["payment_message_id"] == 42

    result, created = register(
        "77", "Buyer", "Заказ #ABC123 оплачен повторно", 1, 1,
        buyer_id="555", payment_message_id=43,
    )
    assert result is record and not created
    assert record["payment_message_id"] == 42
    assert saved


def test_replayed_payment_conflict_preserves_ownership_and_blocks_delivery():
    import contextlib
    import copy
    import funpay_orders

    record = {
        "key": "fp-order-ABC123", "node_id": "77", "buyer": "Original",
        "buyer_id": "555", "status": "reserved", "delivery_attempt_id": "attempt",
        "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {record["key"]: record}}
    before = copy.deepcopy(record)
    persisted = []
    reserve = Mock()
    transport = Mock()
    common = {
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data,
        "save_json": lambda _path, value: persisted.append(copy.deepcopy(value)),
        "FP_ORDERS_FILE": "unused",
    }
    register = _function_from_bot("register_funpay_payment", {
        **common,
        "extract_order_number": funpay_orders.extract_order_number,
        "register_payment": funpay_orders.register_payment,
        "reserve_funpay_order": reserve,
        "logging": logging,
    })
    returned, created = register(
        "88", "Different", "Заказ #ABC123 оплачен", 1, 1, buyer_id="999"
    )
    assert returned is record and not created
    assert record == {**before, "buyer_identity_conflict": True}
    assert persisted[-1]["orders"][record["key"]] == record
    reserve.assert_not_called()

    record_input = _function_from_bot("record_funpay_buyer_input", {
        **common, "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
    })
    _, result, _ = record_input(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", selected_order_key=record["key"], buyer_name="Original",
        buyer_id="555", offer_transport=transport,
    )
    assert result == "identity_review"
    assert record == {**before, "buyer_identity_conflict": True}
    transport.assert_not_called()

    record["status"] = "identity_review"
    _, result, _ = record_input(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake5678",
        "chat_trade_url", selected_order_key=record["key"], buyer_name="Original",
        buyer_id="555", offer_transport=transport,
    )
    assert result == "identity_review"
    transport.assert_not_called()


def test_funpay_unconfirmed_offer_remains_blocked_after_restart_and_replays():
    import contextlib
    import copy
    import delivery_lifecycle
    import funpay_orders

    order = {
        "key": "fp-order-ABC123", "node_id": "77", "buyer": "Buyer1",
        "buyer_id": "555", "status": "sending", "delivery_attempt_id": "attempt",
        "reservation": {"asset_ids": ["1001"]}, "delivery_input_ids": ["77:11"],
    }
    assert delivery_lifecycle.complete_delivery_attempt(
        order, state_field="status", attempt_id="attempt", outcome="created_unconfirmed",
        offer_id="98765", sent_state="offer_sent", uncertain_state="delivery_uncertain",
        failed_state="retry_required", created_unconfirmed_state="offer_pending_confirmation",
        asset_ids_field="reservation.asset_ids",
    ) == "offer_pending_confirmation"
    stored = {"orders": {order["key"]: copy.deepcopy(order)}}
    vouchers = {"vouchers": {"TEST": {
        "used": True, "delivery_state": "created_unconfirmed",
        "reserved_asset_ids": ["2001"], "steam_trade_offer_id": "98766",
    }}}
    vouchers_before = copy.deepcopy(vouchers)
    reserve = Mock()
    pick = Mock()
    transport = Mock()

    def load():
        return copy.deepcopy(stored)

    def save(_path, data):
        stored.clear()
        stored.update(copy.deepcopy(data))

    common = {
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": load, "save_json": save, "FP_ORDERS_FILE": "unused",
        "reserve_funpay_order": reserve, "pick_cards_for_sets": pick,
        "logging": logging,
    }
    restart = _function_from_bot("recover_interrupted_funpay_deliveries", {
        **common, "delivery_lock": contextlib.nullcontext(),
        "load_voucher_database": lambda: copy.deepcopy(vouchers),
        "recover_interrupted_delivery": delivery_lifecycle.recover_interrupted_delivery,
        "bot": SimpleNamespace(send_message=Mock()),
    })
    restart()
    assert stored["orders"][order["key"]] == order
    assert vouchers == vouchers_before
    assert funpay_orders.filter_reserved_assets(
        {"games": {"game": {"card": ["1001", "1002"]}}}, stored["orders"],
        vouchers["vouchers"],
    )["games"]["game"]["card"] == ["1002"]
    assert funpay_orders.reserved_asset_owners(stored["orders"], vouchers["vouchers"])["2001"] == "код TEST"

    payment = _function_from_bot("register_funpay_payment", {
        **common, "extract_order_number": funpay_orders.extract_order_number,
        "register_payment": funpay_orders.register_payment,
    })
    record_input = _function_from_bot("record_funpay_buyer_input", {
        **common, "re": re, "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "get_funpay_delivery_policy": lambda: {
            "allow_chat_trade_url": True, "auto_delivery": True,
        },
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
    })
    payment_text = "Покупатель Buyer1 оплатил заказ #ABC123. Steam карточки, 1 сет"
    record, created = payment("77", "Buyer1", payment_text, 1, 1, buyer_id="555")
    assert not created and record["status"] == "offer_pending_confirmation"
    record, result, detail = record_input(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", selected_order_key=order["key"], buyer_name="Buyer1",
        buyer_id="555", message_id=12, offer_transport=transport,
    )
    assert result == "duplicate"
    assert record["status"] == "offer_pending_confirmation"
    record, result, detail = record_input(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer1", buyer_id="999", message_id=13,
        offer_transport=transport,
    )
    assert record is None and result == "unmatched"

    record, created = payment("77", "Buyer1", payment_text, 1, 1, buyer_id="999")
    assert not created and record["buyer_identity_conflict"] is True
    assert record["status"] == "offer_pending_confirmation"
    record, result, detail = record_input(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", selected_order_key=order["key"], buyer_name="Buyer1",
        buyer_id="999", message_id=14, offer_transport=transport,
    )
    assert result == "duplicate" and record["buyer_identity_conflict"] is True
    assert stored["orders"][order["key"]]["steam_trade_offer_id"] == "98765"
    assert stored["orders"][order["key"]]["reservation"]["asset_ids"] == ["1001"]
    assert stored["orders"][order["key"]]["status"] == "offer_pending_confirmation"
    assert stored["orders"][order["key"]]["buyer_identity_conflict"] is True
    reserve.assert_not_called()
    pick.assert_not_called()
    transport.assert_not_called()


@pytest.mark.parametrize("used", [True, False])
def test_unconfirmed_voucher_delivery_cannot_select_or_send_again(used):
    import contextlib
    import funpay_orders

    voucher = {
        "used": used, "delivery_state": "created_unconfirmed",
        "reserved_asset_ids": ["1001"], "steam_trade_offer_id": "98765",
    }
    pick = Mock()
    transport = Mock()
    save = Mock()
    execute = _function_from_bot("execute_delivery", {
        "re": re, "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "delivery_lock": contextlib.nullcontext(),
        "load_voucher_database": lambda: {"vouchers": {"TEST": voucher}},
        "voucher_redemption_block_reason": funpay_orders.voucher_redemption_block_reason,
        "pick_cards_for_sets": pick, "save_json": save,
        "bot": SimpleNamespace(send_message=Mock()),
    })

    assert execute(
        1, "TEST", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        offer_transport=transport,
    ) is False
    assert voucher["delivery_state"] == "created_unconfirmed"
    assert voucher["reserved_asset_ids"] == ["1001"]
    pick.assert_not_called()
    transport.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("state", ["delivery_uncertain", "offer_pending_confirmation", "completed"])
def test_funpay_voucher_unsafe_states_do_not_select_or_send(state):
    import contextlib
    import funpay_orders

    voucher = {"platform": "funpay", "used": False, "delivery_state": state}
    pick = Mock()
    transport = Mock()
    save = Mock()
    execute = _function_from_bot("execute_delivery", {
        "re": re, "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "delivery_lock": contextlib.nullcontext(),
        "load_voucher_database": lambda: {"vouchers": {"TEST": voucher}},
        "voucher_redemption_block_reason": funpay_orders.voucher_redemption_block_reason,
        "pick_cards_for_sets": pick, "save_json": save,
        "bot": SimpleNamespace(send_message=Mock()),
    })

    assert execute(
        1, "TEST", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        offer_transport=transport,
    ) is False
    assert voucher["delivery_state"] == state
    pick.assert_not_called()
    transport.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("initial_status", ["sending", "delivery_uncertain"])
def test_restart_quarantines_funpay_order_and_blocks_replayed_input(initial_status):
    import contextlib
    import copy
    import delivery_lifecycle
    import funpay_orders
    from delivery_reconciliation import list_unresolved_deliveries

    order = {
        "key": "fp-order-ABC123", "node_id": "77", "buyer": "Buyer1",
        "buyer_id": "555", "status": initial_status, "delivery_attempt_id": "attempt",
        "reservation": {"asset_ids": ["1001"]}, "notes": [],
    }
    data = {"orders": {order["key"]: order}}
    save = Mock()
    restart = _function_from_bot("recover_interrupted_funpay_deliveries", {
        "funpay_orders_lock": contextlib.nullcontext(), "delivery_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data, "load_voucher_database": lambda: {"vouchers": {}},
        "recover_interrupted_delivery": delivery_lifecycle.recover_interrupted_delivery,
        "save_json": save, "FP_ORDERS_FILE": "unused",
    })
    restart()
    assert order["status"] == "delivery_uncertain"
    assert order["reservation"]["asset_ids"] == ["1001"]
    if initial_status == "sending":
        assert order["notes"] and save.call_count == 1
    else:
        save.assert_not_called()
    before_second_restart = copy.deepcopy(order)
    restart()
    assert order == before_second_restart
    assert list_unresolved_deliveries(data)[0]["status"] == "delivery_uncertain"

    reserve = Mock()
    transport = Mock()
    payment = _function_from_bot("register_funpay_payment", {
        "funpay_orders_lock": contextlib.nullcontext(), "load_funpay_orders": lambda: data,
        "extract_order_number": funpay_orders.extract_order_number,
        "register_payment": funpay_orders.register_payment, "save_json": save,
        "FP_ORDERS_FILE": "unused", "reserve_funpay_order": reserve, "logging": logging,
    })
    record_input = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging, "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(), "load_funpay_orders": lambda: data,
        "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "reserve_funpay_order": reserve,
    })
    _, created = payment("77", "Buyer1", "Заказ #ABC123 оплачен", 1, 1, buyer_id="555")
    assert created is False
    _, result, _ = record_input(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer1", buyer_id="555",
        message_id=12, offer_transport=transport,
    )
    assert result == "uncertain" and order["status"] == "delivery_uncertain"
    reserve.assert_not_called()
    transport.assert_not_called()


@pytest.mark.parametrize(
    ("outcome", "expected_state", "retryable"),
    [("failed", "uncertain", False), ("unknown", "uncertain", False),
     ("failed_before_send", "failed", True)],
)
def test_funpay_voucher_failure_recovery_requires_pre_send_proof(outcome, expected_state, retryable):
    import contextlib
    import copy
    import delivery_lifecycle
    import funpay_orders

    voucher = {"platform": "funpay", "sets": 1, "used": False}
    database = {"vouchers": {"TEST": voucher}}
    transport = Mock(return_value=(outcome, "simulated", None))
    execute = _function_from_bot("execute_delivery", {
        "re": re, "time": time, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "delivery_lock": contextlib.nullcontext(), "load_voucher_database": lambda: database,
        "voucher_redemption_block_reason": funpay_orders.voucher_redemption_block_reason,
        "load_funpay_orders": lambda: {"orders": {}},
        "pick_cards_for_sets": lambda *_args, **_kwargs: (
            ["1001"], ({"steam_account": {}}, {}, {}), None
        ),
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True, "finish_delivery_transport": lambda: None,
        "save_json": Mock(), "DB_FILE": "unused", "pending_customer_codes": {},
        "bot": SimpleNamespace(send_message=Mock()),
    })
    url = "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234"
    assert execute(
        1, "TEST", url, offer_transport=transport, report_pre_send_failure=True,
    ) is False
    assert transport.call_args.kwargs == {"report_pre_send_failure": True}
    assert voucher["delivery_state"] == expected_state
    assert (funpay_orders.voucher_redemption_block_reason(voucher) is None) is retryable
    if retryable:
        assert voucher["reserved_asset_ids"] == ["1001"]
        assert voucher["delivery_pre_send_failure_attempt_id"] == voucher["delivery_attempt_id"]
    else:
        assert voucher["reserved_asset_ids"] == ["1001"]
    saved = copy.deepcopy(voucher)
    assert not delivery_lifecycle.recover_interrupted_delivery(
        voucher, state_field="delivery_state", uncertain_state="uncertain"
    )
    assert voucher == saved
    if not retryable:
        assert execute(1, "TEST", url, offer_transport=transport) is False
        transport.assert_called_once()


def _funpay_voucher_retry_setup(voucher):
    import contextlib
    import copy
    import delivery_lifecycle
    import funpay_orders

    assets = ["1001", "1002", "1003", "1004", "1005"]
    account = {"account_id": "test", "steam_id": "76561198000000000"}
    cache = {
        "steam_account": account,
        "updated_at": time.time(),
        "games": {"Game": {f"Card {i}": [asset] for i, asset in enumerate(assets)}},
    }
    database = {"vouchers": {"TEST": voucher}}
    orders = {"orders": {}}
    pick = Mock(return_value=(
        list(assets), (copy.deepcopy(cache), ["Game (1 сет. по 5 карт)"], []), None
    ))
    transport = Mock(return_value=("failed_before_send", "simulated", None))
    messenger = SimpleNamespace(send_message=Mock())
    execute = _function_from_bot("execute_delivery", {
        "re": re, "time": time, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "delivery_lock": contextlib.nullcontext(), "load_voucher_database": lambda: database,
        "voucher_redemption_block_reason": funpay_orders.voucher_redemption_block_reason,
        "load_funpay_orders": lambda: orders,
        "pick_cards_for_sets": pick,
        "load_verified_inventory_cache": lambda: (cache, "cache.json", None),
        "reservation_matches_cache": lambda binding, current: binding == current["steam_account"],
        "inventory_cache_freshness_error": funpay_orders.inventory_cache_freshness_error,
        "reserved_asset_owners": funpay_orders.reserved_asset_owners,
        "load_voucher_reservations": lambda: database["vouchers"],
        "apply_reserved_assets_to_cache": lambda current, vouchers: funpay_orders.filter_reserved_assets(
            current, orders["orders"], vouchers
        ),
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True, "finish_delivery_transport": lambda: None,
        "save_json": Mock(), "DB_FILE": "unused", "pending_customer_codes": {},
        "bot": messenger,
    })
    return SimpleNamespace(
        execute=execute, voucher=voucher, cache=cache, orders=orders,
        assets=assets, pick=pick, transport=transport, bot=messenger,
        url="https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
    )


def test_funpay_voucher_pre_send_retry_reuses_reservation_and_blocks_ambiguous_replay():
    env = _funpay_voucher_retry_setup({"platform": "funpay", "sets": 1, "used": False})

    assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    assert env.voucher["reserved_asset_ids"] == env.assets
    assert env.voucher["delivery_state"] == "failed"
    env.pick.assert_called_once()
    env.transport.assert_called_once()

    env.transport.return_value = ("unknown", "simulated", None)
    assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    assert env.pick.call_count == 1
    assert env.transport.call_count == 2
    assert env.transport.call_args.args[1] == env.assets
    assert env.voucher["reserved_asset_ids"] == env.assets
    assert env.voucher["delivery_state"] == "uncertain"

    for _ in range(2):
        assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    assert env.pick.call_count == 1
    assert env.transport.call_count == 2
    assert env.voucher["reserved_asset_ids"] == env.assets


@pytest.mark.parametrize("damage", ["missing", "incomplete", "duplicate", "account", "conflict", "stale"])
def test_funpay_voucher_retry_invalid_reservation_requires_manual_review(damage):
    env = _funpay_voucher_retry_setup({"platform": "funpay", "sets": 1, "used": False})
    assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    env.pick.reset_mock()
    env.transport.reset_mock()
    if damage == "missing":
        env.voucher.pop("reserved_asset_ids")
    elif damage == "incomplete":
        env.cache["games"]["Game"]["Card 0"] = []
    elif damage == "duplicate":
        env.voucher["reserved_asset_ids"].append(env.assets[0])
    elif damage == "account":
        env.voucher["steam_account"] = {"account_id": "other", "steam_id": "76561198000000000"}
    elif damage == "conflict":
        env.orders["orders"]["other"] = {"reservation": {"asset_ids": [env.assets[0]]}}
    else:
        env.cache["updated_at"] = 1
    before = __import__("copy").deepcopy(env.voucher)

    for _ in range(2):
        assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    assert env.voucher == before
    env.pick.assert_not_called()
    env.transport.assert_not_called()
    assert "ручн" in env.bot.send_message.call_args.args[1].lower()


@pytest.mark.parametrize("state", ["unknown", "uncertain", "created_unconfirmed", "offer_pending_confirmation"])
def test_funpay_voucher_ambiguous_retry_keeps_reservation_without_transport(state):
    env = _funpay_voucher_retry_setup({
        "platform": "funpay", "sets": 1, "used": False,
        "delivery_state": state, "reserved_asset_ids": ["1001"],
    })
    for _ in range(2):
        assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    assert env.voucher["reserved_asset_ids"] == ["1001"]
    env.pick.assert_not_called()
    env.transport.assert_not_called()


def test_funpay_voucher_repeated_pre_send_retry_keeps_same_reservation():
    env = _funpay_voucher_retry_setup({"platform": "funpay", "sets": 1, "used": False})
    for _ in range(3):
        assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
        assert env.voucher["reserved_asset_ids"] == env.assets
        assert env.voucher["delivery_state"] == "failed"
    env.pick.assert_called_once()
    assert env.transport.call_count == 3
    assert all(call.args[1] == env.assets for call in env.transport.call_args_list)


def test_funpay_voucher_successful_retry_uses_same_reservation_once():
    env = _funpay_voucher_retry_setup({"platform": "funpay", "sets": 1, "used": False})
    assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    env.transport.return_value = ("sent", "simulated", "98765")

    assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is True
    assert env.voucher["reserved_asset_ids"] == env.assets
    assert env.voucher["steam_trade_offer_id"] == "98765"
    assert env.voucher["delivery_state"] == "sent"
    assert env.transport.call_args.args[1] == env.assets
    assert env.execute(1, "TEST", env.url, offer_transport=env.transport) is False
    env.pick.assert_called_once()
    assert env.transport.call_count == 2


@pytest.mark.parametrize("platform", [None, "funpay"])
def test_voucher_known_steam_offer_blocks_retry_even_with_failed_state(platform):
    import contextlib
    import funpay_orders

    voucher = {
        "used": False, "delivery_state": "failed", "steam_trade_offer_id": "98765",
        "sets": 1,
    }
    if platform is not None:
        voucher["platform"] = platform
    pick = Mock()
    transport = Mock()
    save = Mock()
    execute = _function_from_bot("execute_delivery", {
        "re": re, "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "delivery_lock": contextlib.nullcontext(),
        "load_voucher_database": lambda: {"vouchers": {"TEST": voucher}},
        "voucher_redemption_block_reason": funpay_orders.voucher_redemption_block_reason,
        "pick_cards_for_sets": pick, "save_json": save,
        "bot": SimpleNamespace(send_message=Mock()),
    })

    assert execute(
        1, "TEST", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        offer_transport=transport,
    ) is False
    assert voucher["steam_trade_offer_id"] == "98765"
    pick.assert_not_called()
    transport.assert_not_called()
    save.assert_not_called()


def test_admin_selected_order_duplicate_or_in_progress_is_answered():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("selected_order_key=selected_order_key,")
    block = source[start:source.index("def funpay_background_worker", start)]
    guard = block[block.index('if input_result in {"in_progress", "duplicate"}:'):block.index("except Exception:")]
    assert "bot.send_message" in guard and "selected_order_key" in guard and "detail" in guard
    # The polling path keeps replays silent: only the admin-click handler answers.
    assert "_report_funpay_input_result" in block.split("except Exception:")[0]


def test_funpay_happy_path_reaches_transport_checkpoint_with_bound_order():
    import contextlib
    import delivery_lifecycle
    import funpay_orders
    from order_parser import detect_order_sets_and_quantity, is_paid_order_notification

    # Real FunPay chat/history JSON shape: author 0 is the system event.
    payload = {"chat": {"node": {"id": 77, "name": "users-1-555"}, "messages": [
        {"id": 10, "author": 0, "html": "Покупатель Buyer1 оплатил заказ #ABC123. Steam карточки, 1 сет"},
        {"id": 11, "author": 555, "html": "https://steamcommunity.com/tradeoffer/new/?partner=222&token=AbCd1234"},
    ]}}
    timeline = funpay_orders.parse_funpay_history_payload(payload, expected_chat_id="77", seller_id=1)
    event = timeline["system_events"][0]
    buyer_message = timeline["latest_buyer_message"]
    assert is_paid_order_notification(event["text"])
    sets, quantity = detect_order_sets_and_quantity(event["text"])
    assert (sets, quantity) == (1, 1) and buyer_message["id"] == 11

    data = {"orders": {}}

    def reserve(record, ledger):
        record["reservation"] = {"asset_ids": ["1001", "1002"]}
        record["status"] = "reserved"
        return True, "ok"

    common = {
        "re": re, "logging": logging, "time": time,
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data,
        "save_json": lambda *a: None,
        "FP_ORDERS_FILE": "orders.json",
        "reserve_funpay_order": reserve,
    }
    register = _function_from_bot("register_funpay_payment", {
        **common, "register_payment": funpay_orders.register_payment,
        "extract_order_number": funpay_orders.extract_order_number,
    })
    record, created = register(
        "77", "Buyer1", event["text"], sets, quantity,
        buyer_id=timeline["buyer_id"], payment_message_id=event["id"],
    )
    assert created is True
    assert record["funpay_order_number"] == "ABC123" and record["node_id"] == "77"
    assert record["buyer_id"] == "555" and record["sets_total"] == 1
    assert record["status"] == "reserved" and record["reservation"]["asset_ids"] == ["1001", "1002"]
    assert record["payment_message_id"] == 10

    checkpoint = []

    def transport(url, assets, label, *, report_pre_send_failure=False):
        # SAFE CHECKPOINT: the attempt exists and nothing has been sent yet.
        checkpoint.append({
            "url": url, "assets": list(assets), "label": label,
            "status": record["status"], "attempt": record.get("delivery_attempt_id"),
            "partner": record.get("steam_partner_id"), "offer": record.get("steam_trade_offer_id"),
            "report_pre_send_failure": report_pre_send_failure,
        })
        return "unknown", "stubbed transport: nothing sent", None

    record_input = _function_from_bot("record_funpay_buyer_input", {
        **common,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
        "reserved_asset_owners": funpay_orders.reserved_asset_owners,
        "load_voucher_reservations": lambda: {},
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True,
        "finish_delivery_transport": lambda: None,
    })
    result_record, result, _detail = record_input(
        "77", funpay_orders.extract_steam_trade_url(buyer_message["text"]), "chat_trade_url",
        buyer_name="Buyer1", buyer_id=buyer_message["author_id"],
        offer_transport=transport, report_pre_send_failure=True, message_id=buyer_message["id"],
    )

    assert len(checkpoint) == 1
    point = checkpoint[0]
    assert point["status"] == "sending" and point["attempt"]
    assert point["partner"] == "222" and point["offer"] is None
    assert point["report_pre_send_failure"] is True
    assert point["assets"] == ["1001", "1002"] and point["label"] == "FunPay-ABC123"
    assert result_record is record and record["delivery_buyer_name"] == "buyer1"
    # The stub reported an unknown outcome, so the order fails closed (no second send).
    assert result == "delivery_uncertain"


@pytest.mark.parametrize("history_fails", [False, True])
def test_funpay_polling_reaches_transport_only_with_readable_history(history_fails):
    import builtins
    import contextlib
    import delivery_lifecycle
    import funpay_orders
    import html as html_module
    import order_parser

    chat_list_html = (
        '<body data-app-data="{&quot;userId&quot;: 1}">'
        '<div><a href="https://funpay.com/chat/?node=77" class="contact-item unread">'
        '<div class="media-user-name">Buyer1</div>'
        '<div class="contact-item-message">ссылка</div></a></div>'
    )
    history = {"chat": {"node": {"id": 77, "name": "users-1-555"}, "messages": [
        {"id": 10, "author": 0,
         "html": "Покупатель Buyer1 оплатил заказ #ABC123. Steam карточки, 1 сет"},
        {"id": 11, "author": 555,
         "html": "https://steamcommunity.com/tradeoffer/new/?partner=222&token=AbCd1234"},
    ]}}

    class FakeResponse:
        def __init__(self, text="", payload=None):
            self.text, self._payload = text, payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    requested = []

    class FakeSession:
        cookies = {}

        def get(self, url, **kwargs):
            requested.append(url)
            if url.endswith("/chat/"):
                return FakeResponse(text=chat_list_html)
            if url.endswith("/chat/history"):
                assert kwargs["params"]["node"] == "77"
                if history_fails:
                    raise TimeoutError("synthetic history timeout")
                return FakeResponse(payload=history)
            raise AssertionError(f"unexpected FunPay request: {url}")

    data = {"orders": {}}
    saved_config, sent = [], []
    checkpoint = []

    def reserve(record, ledger):
        record["reservation"] = {"asset_ids": ["1001", "1002"]}
        record["status"] = "reserved"
        return True, "ok"

    def transport(url, assets, label, *, report_pre_send_failure=False):
        # SAFE CHECKPOINT: the attempt exists, nothing has been sent.
        order = data["orders"]["fp-order-ABC123"]
        checkpoint.append({
            "label": label, "assets": list(assets), "status": order["status"],
            "attempt": order.get("delivery_attempt_id"), "buyer": order["buyer"],
            "buyer_id": order["buyer_id"], "partner": order.get("steam_partner_id"),
            "reservation": order["reservation"]["asset_ids"],
            "offer": order.get("steam_trade_offer_id"),
        })
        return "unknown", "stubbed transport: nothing sent", None

    bot_stub = SimpleNamespace(send_message=lambda *a, **k: sent.append(a))
    base = {
        "re": re, "logging": logging, "time": time,
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data,
        "save_json": lambda *a: None,
        "FP_ORDERS_FILE": "orders.json",
        "reserve_funpay_order": reserve,
        "register_payment": funpay_orders.register_payment,
        "extract_order_number": funpay_orders.extract_order_number,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
        "reserved_asset_owners": funpay_orders.reserved_asset_owners,
        "load_voucher_reservations": lambda: {},
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True,
        "finish_delivery_transport": lambda: None,
        "update_funpay_config": lambda **kw: saved_config.append(kw),
        "bot": bot_stub,
    }
    watcher_globals = dict(base)
    for helper in (
        "register_funpay_payment", "record_funpay_buyer_input",
        "_report_funpay_input_result", "_persist_funpay_input_handled",
        "_funpay_payment_admin_text",
    ):
        watcher_globals[helper] = _function_from_bot(helper, base)
    watcher_globals.update({
        "html": html_module, "json": json,
        "load_json": lambda *_a: {"admin_id": 1},
        "DB_FILE": "unused",
        "get_fp_session": lambda: (FakeSession(), {"seen_msgs": {}}, None),
        "fp_state": {},
        "message_signature": funpay_orders.message_signature,
        "parse_funpay_history_payload": funpay_orders.parse_funpay_history_payload,
        "is_funpay_refund_notification": order_parser.is_funpay_refund_notification,
        "is_paid_order_notification": order_parser.is_paid_order_notification,
        "detect_order_sets_and_quantity": order_parser.detect_order_sets_and_quantity,
        "extract_text_attachment_href": funpay_orders.extract_text_attachment_href,
        "funpay_input_signature": funpay_orders.funpay_input_signature,
        "compact_funpay_text": funpay_orders.compact_funpay_text,
        "pending_funpay_input_selections": {},
        "pending_funpay_input_selections_lock": contextlib.nullcontext(),
        "send_trade_offer": transport,
    })

    # Any other helper the watcher touches must be an explicit, loud failure.
    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8-sig"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "funpay_check_unread_chats")
    used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    stored = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    for name in used - stored - set(dir(builtins)) - set(watcher_globals):
        def unexpected(*_a, _name=name, **_k):
            raise AssertionError(f"happy path unexpectedly used {_name}")
        watcher_globals[name] = unexpected

    watcher = _function_from_bot("funpay_check_unread_chats", watcher_globals)
    result = watcher()
    if history_fails:
        assert result is False
        assert not checkpoint and not data["orders"]
        return

    assert result is True
    assert any(url.endswith("/chat/history") for url in requested)
    assert len(checkpoint) == 1
    point = checkpoint[0]
    assert point["label"] == "FunPay-ABC123"
    assert point["status"] == "sending" and point["attempt"] and point["offer"] is None
    assert point["buyer"] == "Buyer1" and point["buyer_id"] == "555"
    assert point["partner"] == "222"
    assert point["assets"] == point["reservation"] == ["1001", "1002"]
    order = data["orders"]["fp-order-ABC123"]
    assert order["payment_message_id"] == 10 and order["node_id"] == "77"
    # The payment alert precedes the buyer-input result, and the input is marked handled once.
    texts = [message[1] for message in sent]
    assert "Оплачен заказ FunPay" in texts[0] and "ABC123" in texts[0]
    assert len(texts) == 2 and "неопределённый результат" in texts[1]
    # Two idempotent writes are expected: the early _persist_funpay_input_handled (crash
    # safety) and the end-of-cycle batch. The guarantee is one fingerprint for node 77.
    handled = [
        c["mapping_updates"]["seen_input_events"]
        for c in saved_config if "seen_input_events" in c.get("mapping_updates", {})
    ]
    assert handled and all(list(item) == ["77"] for item in handled)
    assert len({item["77"] for item in handled}) == 1

    # Production outcome of the stub's ("unknown", ...): fail closed, never completed.
    assert order["status"] == "delivery_uncertain"
    assert order["status"] != "completed" and not order.get("steam_trade_offer_id")
    assert order["reservation"]["asset_ids"] == ["1001", "1002"]
    assert order["delivery_attempt_id"] == point["attempt"]
    assert order["last_delivery_message"] == "stubbed transport: nothing sent"

    # Worst-case replay: the same chat is polled again with no stored fingerprints.
    # The ledger state alone must block a second send and must not re-register the payment.
    attempt_before, sent_before = order["delivery_attempt_id"], len(sent)
    watcher()
    assert len(checkpoint) == 1
    order = data["orders"]["fp-order-ABC123"]
    assert order["status"] == "delivery_uncertain" and order["delivery_attempt_id"] == attempt_before
    assert order["reservation"]["asset_ids"] == ["1001", "1002"]
    new_texts = [message[1] for message in sent[sent_before:]]
    assert not any("Оплачен заказ FunPay" in text for text in new_texts)
    assert len(new_texts) == 1 and "ABC123" in new_texts[0] and "неизвестен" in new_texts[0]
    assert len(checkpoint) == 1


@pytest.mark.parametrize("url_format", ["plain", "anchor_visible", "anchor_label"])
def test_funpay_polling_handles_url_then_plain_text_one_message_at_a_time(url_format):
    import builtins
    import contextlib
    import delivery_lifecycle
    import funpay_orders
    import html as html_module
    import order_parser

    chat_list_html = (
        '<body data-app-data="{&quot;userId&quot;: 1}">'
        '<div><a href="https://funpay.com/chat/?node=77" class="contact-item unread">'
        '<div class="media-user-name">Buyer1</div>'
        '<div class="contact-item-message">тест</div></a></div>'
    )
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123456789&token=Fake123"
    escaped_url = html_module.escape(url, quote=True)
    if url_format == "plain":
        url_message = f'<div class="message-text">{escaped_url}</div>'
    elif url_format == "anchor_visible":
        url_message = f'<div class="message-text"><a href="{escaped_url}">{escaped_url}</a></div>'
    else:
        url_message = f'<div class="message-text"><a href="{escaped_url}">Открыть трейд</a></div>'
    plain_text = (
        '<div class="chat-msg-item"><a href="https://funpay.com/users/555/">Buyer1</a>'
        '<div class="chat-msg-text">тест</div></div>'
    )
    history = {"chat": {"node": {"id": 77, "name": "users-1-555"}, "messages": [
        {"id": 10, "author": 0, "html": "Покупатель Buyer1 оплатил заказ #ABC123. Steam карточки, 1 сет"},
        {"id": 11, "author": 555, "html": url_message},
        {"id": 12, "author": 555, "html": plain_text},
    ]}}

    class FakeResponse:
        def __init__(self, text="", payload=None):
            self.text, self._payload = text, payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    requested = []

    class FakeSession:
        cookies = {}

        def get(self, url, **kwargs):
            requested.append(url)
            if url.endswith("/chat/"):
                return FakeResponse(text=chat_list_html)
            if url.endswith("/chat/history"):
                return FakeResponse(payload=history)
            raise AssertionError(f"unexpected FunPay request: {url}")

    cfg = {"seen_msgs": {}}

    def update_config(updates=None, mapping_updates=None):
        for field, values in (mapping_updates or {}).items():
            cfg.setdefault(field, {}).update(values)

    data = {"orders": {}}
    sent, transport_calls, transported_urls = [], [], []

    def reserve(record, ledger):
        record["reservation"] = {"asset_ids": ["1001", "1002"]}
        record["status"] = "reserved"
        return True, "ok"

    def transport(trade_url, assets, label, *, report_pre_send_failure=False):
        transport_calls.append(label)
        transported_urls.append(trade_url)
        return "unknown", "stubbed transport: nothing sent", None

    base = {
        "re": re, "logging": logging, "time": time,
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data,
        "save_json": lambda *a: None,
        "FP_ORDERS_FILE": "orders.json",
        "reserve_funpay_order": reserve,
        "register_payment": funpay_orders.register_payment,
        "extract_order_number": funpay_orders.extract_order_number,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
        "reserved_asset_owners": funpay_orders.reserved_asset_owners,
        "load_voucher_reservations": lambda: {},
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True,
        "finish_delivery_transport": lambda: None,
        "update_funpay_config": update_config,
        "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
    }
    watcher_globals = dict(base)
    for helper in (
        "register_funpay_payment", "record_funpay_buyer_input",
        "_report_funpay_input_result", "_persist_funpay_input_handled",
        "_funpay_payment_admin_text",
    ):
        watcher_globals[helper] = _function_from_bot(helper, base)
    watcher_globals.update({
        "html": html_module, "json": json,
        "load_json": lambda *_a: {"admin_id": 1},
        "DB_FILE": "unused",
        "get_fp_session": lambda: (FakeSession(), cfg, None),
        "fp_state": {},
        "message_signature": funpay_orders.message_signature,
        "parse_funpay_history_payload": funpay_orders.parse_funpay_history_payload,
        "is_funpay_refund_notification": order_parser.is_funpay_refund_notification,
        "is_paid_order_notification": order_parser.is_paid_order_notification,
        "detect_order_sets_and_quantity": order_parser.detect_order_sets_and_quantity,
        "extract_text_attachment_href": funpay_orders.extract_text_attachment_href,
        "funpay_input_signature": funpay_orders.funpay_input_signature,
        "compact_funpay_text": funpay_orders.compact_funpay_text,
        "pending_funpay_input_selections": {},
        "pending_funpay_input_selections_lock": contextlib.nullcontext(),
        "types": SimpleNamespace(
            InlineKeyboardMarkup=lambda *a, **k: SimpleNamespace(add=lambda *b, **c: None),
            InlineKeyboardButton=lambda *a, **k: None,
        ),
        "send_trade_offer": transport,
    })
    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8-sig"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "funpay_check_unread_chats")
    used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    stored = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    for name in used - stored - set(dir(builtins)) - set(watcher_globals):
        def unexpected(*_a, _name=name, **_k):
            raise AssertionError(f"polling unexpectedly used {_name}")
        watcher_globals[name] = unexpected
    watcher = _function_from_bot("funpay_check_unread_chats", watcher_globals)

    # Poll 1: the oldest unseen buyer message (the URL) is processed even though
    # a newer plain message already follows it.
    watcher()
    assert transport_calls == ["FunPay-ABC123"]
    assert transported_urls == [url]
    texts = [message[1] for message in sent]
    assert len(texts) == 2 and "Оплачен заказ FunPay" in texts[0]
    assert "неопределённый результат" in texts[1]

    # Poll 2: the plain text takes the normal inbound-message path, not the file path.
    watcher()
    assert transport_calls == ["FunPay-ABC123"]
    texts = [message[1] for message in sent]
    assert len(texts) == 3
    assert texts[2].startswith("💬 Новое сообщение на FunPay") and "тест" in texts[2]
    # The payment notice legitimately mentions "текстовый файл"; only attachment errors matter.
    assert not any("Не удалось" in text or "Вложение не распознано" in text for text in texts)
    assert not any(url.endswith(".txt") or "/file" in url for url in requested)

    # Poll 3 and 4: nothing is processed twice.
    watcher()
    watcher()
    assert transport_calls == ["FunPay-ABC123"]
    assert len(sent) == 3
    order = data["orders"]["fp-order-ABC123"]
    assert order["status"] == "delivery_uncertain"


def test_funpay_polling_handles_trade_url_in_empty_anchor():
    import contextlib
    import html
    import funpay_orders

    url = "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=FakeToken"
    fragment = f'<div class="message-text"><a href="{html.escape(url)}"></a></div>'
    history = {"chat": {"node": {"id": 77, "name": "users-1-555"}, "messages": [
        {"id": 11, "author": 555, "html": fragment},
    ]}}
    parsed = funpay_orders.parse_funpay_history_payload(history, expected_chat_id="77", seller_id=1)
    assert parsed["latest_buyer_message"]["text"] == ""

    chat_html = (
        '<body data-app-data="{&quot;userId&quot;: 1}">'
        '<a href="https://funpay.com/chat/?node=77" class="contact-item unread">'
        '<div class="media-user-name">Buyer1</div>'
        '<div class="contact-item-message"></div></a>'
    )
    responses = {
        "https://funpay.com/chat/": SimpleNamespace(
            text=chat_html, raise_for_status=Mock(),
        ),
        "https://funpay.com/chat/history": SimpleNamespace(
            json=Mock(return_value=history), raise_for_status=Mock(),
        ),
    }
    session = SimpleNamespace(cookies={}, get=Mock(side_effect=lambda request_url, **_kwargs: responses[request_url]))
    extract = Mock(wraps=funpay_orders.extract_steam_trade_url)
    record = Mock(return_value=(None, "duplicate", "stubbed"))
    transport = Mock()
    watcher = _function_from_bot("funpay_check_unread_chats", {
        "re": re, "html": html, "json": json, "logging": logging,
        "load_json": lambda *_args: {"admin_id": 1},
        "DB_FILE": "unused",
        "get_fp_session": lambda: (session, {"seen_msgs": {}}, None),
        "fp_state": {},
        "message_signature": funpay_orders.message_signature,
        "parse_funpay_history_payload": funpay_orders.parse_funpay_history_payload,
        "extract_text_attachment_href": funpay_orders.extract_text_attachment_href,
        "extract_steam_trade_url": extract,
        "funpay_input_signature": funpay_orders.funpay_input_signature,
        "pending_funpay_input_selections": {},
        "pending_funpay_input_selections_lock": contextlib.nullcontext(),
        "record_funpay_buyer_input": record,
        "send_trade_offer": transport,
        "_persist_funpay_input_handled": Mock(),
        "_report_funpay_input_result": Mock(),
        "update_funpay_config": Mock(),
    })

    watcher()

    assert [call.args[0] for call in extract.call_args_list] == ["", fragment]
    record.assert_called_once_with(
        "77", url, "chat_trade_url", buyer_name="Buyer1", buyer_id=555,
        offer_transport=transport, report_pre_send_failure=True, message_id=11,
    )
    transport.assert_not_called()


def test_unmatched_trade_url_stays_retryable_while_newer_message_is_delivered():
    import builtins
    import contextlib
    import delivery_lifecycle
    import funpay_orders
    import html as html_module
    import order_parser

    chat_list_html = (
        '<body data-app-data="{&quot;userId&quot;: 1}">'
        '<div><a href="https://funpay.com/chat/?node=77" class="contact-item unread">'
        '<div class="media-user-name">Buyer1</div>'
        '<div class="contact-item-message">тест</div></a></div>'
    )
    url = "https://steamcommunity.com/tradeoffer/new/?partner=222&token=AbCd1234"
    messages = [
        {"id": 11, "author": 555, "html": url},
        {"id": 12, "author": 555, "html": '<div class="chat-msg-text">тест</div>'},
    ]
    history = {"chat": {"node": {"id": 77, "name": "users-1-555"}, "messages": messages}}

    class FakeResponse:
        def __init__(self, text="", payload=None):
            self.text, self._payload = text, payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class FakeSession:
        cookies = {}

        def get(self, request_url, **kwargs):
            if request_url.endswith("/chat/"):
                return FakeResponse(text=chat_list_html)
            if request_url.endswith("/chat/history"):
                return FakeResponse(payload=history)
            raise AssertionError(f"unexpected FunPay request: {request_url}")

    cfg = {"seen_msgs": {}}

    def update_config(updates=None, mapping_updates=None):
        for field, values in (mapping_updates or {}).items():
            cfg.setdefault(field, {}).update(values)

    data = {"orders": {}}
    sent, transport_calls = [], []

    def reserve(record, ledger):
        record["reservation"] = {"asset_ids": ["1001", "1002"]}
        record["status"] = "reserved"
        return True, "ok"

    def transport(trade_url, assets, label, *, report_pre_send_failure=False):
        transport_calls.append(label)
        return "unknown", "stubbed transport: nothing sent", None

    base = {
        "re": re, "logging": logging, "time": time,
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: data,
        "save_json": lambda *a: None,
        "FP_ORDERS_FILE": "orders.json",
        "reserve_funpay_order": reserve,
        "register_payment": funpay_orders.register_payment,
        "extract_order_number": funpay_orders.extract_order_number,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
        "reserved_asset_owners": funpay_orders.reserved_asset_owners,
        "load_voucher_reservations": lambda: {},
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True,
        "finish_delivery_transport": lambda: None,
        "update_funpay_config": update_config,
        "bot": SimpleNamespace(send_message=lambda *a, **k: sent.append(a)),
    }
    watcher_globals = dict(base)
    for helper in (
        "register_funpay_payment", "record_funpay_buyer_input",
        "_report_funpay_input_result", "_persist_funpay_input_handled",
        "_funpay_payment_admin_text", "_notify_unmatched_funpay_input_once",
    ):
        watcher_globals[helper] = _function_from_bot(helper, base)
    watcher_globals.update({
        "html": html_module, "json": json,
        "load_json": lambda *_a: {"admin_id": 1},
        "DB_FILE": "unused",
        "get_fp_session": lambda: (FakeSession(), cfg, None),
        "fp_state": {},
        "message_signature": funpay_orders.message_signature,
        "parse_funpay_history_payload": funpay_orders.parse_funpay_history_payload,
        "is_funpay_refund_notification": order_parser.is_funpay_refund_notification,
        "is_paid_order_notification": order_parser.is_paid_order_notification,
        "detect_order_sets_and_quantity": order_parser.detect_order_sets_and_quantity,
        "extract_text_attachment_href": funpay_orders.extract_text_attachment_href,
        "funpay_input_signature": funpay_orders.funpay_input_signature,
        "compact_funpay_text": funpay_orders.compact_funpay_text,
        "pending_funpay_input_selections": {},
        "pending_funpay_input_selections_lock": contextlib.nullcontext(),
        "types": SimpleNamespace(
            InlineKeyboardMarkup=lambda *a, **k: SimpleNamespace(add=lambda *b, **c: None),
            InlineKeyboardButton=lambda *a, **k: None,
        ),
        "send_trade_offer": transport,
    })
    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8-sig"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "funpay_check_unread_chats")
    used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    stored = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    for name in used - stored - set(dir(builtins)) - set(watcher_globals):
        def unexpected(*_a, _name=name, **_k):
            raise AssertionError(f"polling unexpectedly used {_name}")
        watcher_globals[name] = unexpected
    watcher = _function_from_bot("funpay_check_unread_chats", watcher_globals)

    # Polls 1-2: no paid order, so the URL is unmatched; the newer plain message is still delivered.
    watcher()
    watcher()
    texts = [message[1] for message in sent]
    assert len(texts) == 2
    assert "trade-ссылка" in texts[0] and "Выдача не выполнялась" in texts[0]
    assert texts[1].startswith("💬 Новое сообщение на FunPay") and "тест" in texts[1]
    url_signature = funpay_orders.funpay_input_signature(
        "77", "Buyer1", url, funpay_orders.compact_funpay_text(url), message_id=11
    )
    assert cfg["deferred_input_events"]["77"] == url_signature  # still retryable
    assert transport_calls == []

    # Retrying while still unmatched neither re-notifies nor loses the URL.
    watcher()
    assert len(sent) == 2 and cfg["deferred_input_events"]["77"] == url_signature

    # The payment alert appears later: the retained URL binds once and is delivered once.
    messages.insert(0, {
        "id": 9, "author": 0,
        "html": "Покупатель Buyer1 оплатил заказ #ABC123. Steam карточки, 1 сет",
    })
    watcher()
    assert transport_calls == ["FunPay-ABC123"]
    order = data["orders"]["fp-order-ABC123"]
    assert order["status"] == "delivery_uncertain" and order["steam_partner_id"] == "222"
    assert cfg["deferred_input_events"]["77"] == ""
    count = len(sent)
    watcher()
    watcher()
    assert transport_calls == ["FunPay-ABC123"]
    assert not any("Новое сообщение" in message[1] for message in sent[count:])


def _bot_stub(send_message):
    """Stub of the telebot object; decorators must return the handler unchanged."""
    def passthrough(*_args, **_kwargs):
        return lambda function: function

    return SimpleNamespace(
        send_message=send_message,
        message_handler=passthrough,
        callback_query_handler=passthrough,
    )


def _fp_status_text(unresolved, wal_status='idle', config=None, wal_error=None):
    import contextlib
    from asset_release_transactions import AssetReleaseTransactionError

    sent = []

    def read_config(path, default):
        if isinstance(config, Exception):
            raise config
        return {"golden_key": "mock-key"} if config is None else config

    def list_unresolved(_ledger):
        assert wal_status == "idle", "unverified WAL must block reconciliation reads"
        if isinstance(unresolved, Exception):
            raise unresolved
        return unresolved

    fn = _function_from_bot(
        "check_fp_status",
        {
            "_is_wal_admin_message": lambda message: True,
            "read_funpay_status_json": read_config,
            "json": json,
            "FP_CONFIG_FILE": "cfg",
            "fp_state": {"online": True, "user_id": 7, "last_ping": "-", "last_raise": "-", "error": None},
            "is_autostart_enabled": lambda: False,
            "funpay_orders_lock": contextlib.nullcontext(),
            "ASSET_RELEASE_JOURNAL": SimpleNamespace(diagnose=lambda: (_ for _ in ()).throw(wal_error) if wal_error is not None else {"status": wal_status}),
            "FP_ORDERS_FILE": "ledger",
            "load_funpay_order_ledger": lambda path, *, read_only: {} if read_only else pytest.fail("must read only"),
            "list_unresolved_deliveries": list_unresolved,
            "FunPayOrderLedgerError": FunPayOrderLedgerError,
            "DeliveryReconciliationError": DeliveryReconciliationError,
            "AssetReleaseTransactionError": AssetReleaseTransactionError,
            "logging": logging,
            "build_admin_keyboard": lambda: None,
            "bot": _bot_stub(lambda *a, **k: sent.append(a)),
        },
    )
    fn(SimpleNamespace(chat=SimpleNamespace(id=1), from_user=SimpleNamespace(id=1)))
    return sent[0][1]


@pytest.mark.parametrize("config", [[], OSError("private-config-error")])
def test_fp_status_reports_unreadable_config_without_echoing_details(config):
    text = _fp_status_text([], config=config)
    assert "КОНФИГУРАЦИЯ НЕДОСТУПНА" in text
    assert "private-config-error" not in text


@pytest.mark.parametrize(
    "unresolved, expected",
    [
        ([], "Заказы, ждущие сверки Steam: нет"),
        ([{"order_key": "a"}, {"order_key": "b"}], "**2** — открой /fpuncertain"),
        (DeliveryReconciliationError("bad"), "журнал не прочитан"),
    ],
)
def test_fp_status_shows_orders_waiting_for_reconciliation(unresolved, expected):
    assert expected in _fp_status_text(unresolved)


@pytest.mark.parametrize("command", ["/fp", "/fp status", "/fp_status", "/fp mock-key", "/fp not a key"])
def test_funpay_status_command_only_dispatches_status(command):
    called = []
    handler = _function_from_bot(
        "funpay_status_command",
        {"bot": _bot_stub(None), "check_fp_status": called.append},
    )
    message = SimpleNamespace(text=command)
    handler(message)
    assert called == [message]


@pytest.mark.parametrize("wal_status", ["recoverable", "ambiguous", "integrity_mismatch"])
def test_fp_status_does_not_report_order_count_when_wal_needs_review(wal_status):
    assert "требует проверки: /fpwaldia" in _fp_status_text([], wal_status)


def test_fp_status_reports_wal_diagnostic_failure_without_echoing_details():
    from asset_release_transactions import AssetReleaseTransactionError
    text = _fp_status_text([], wal_error=AssetReleaseTransactionError("private-wal-error"))
    assert "журнал не прочитан" in text
    assert "private-wal-error" not in text


@pytest.mark.parametrize("config", [{}, {"auto_raise_funpay": False}, {"auto_raise_funpay": "true"}])
def test_funpay_ping_does_not_raise_lots_without_explicit_opt_in(config):
    state = {}
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        return SimpleNamespace(text='<body data-app-data="{&quot;userId&quot;: 7}">')

    ping = _function_from_bot(
        "funpay_ping_and_raise",
        {
            "require_production_operation": lambda *_args: None,
            "get_fp_session": lambda: (SimpleNamespace(get=get, cookies={}), config, None),
            "update_funpay_config": lambda *_args: pytest.fail("must not write config"),
            "fp_state": state,
            "time": time, "re": re, "json": json, "html": __import__("html"),
        },
    )

    assert ping(force_raise=True)[0] is True
    assert urls == ["https://funpay.com/"]
    assert state["online"] is True


@pytest.mark.parametrize("user_id", [True, -1, "0", "not-an-account", {"id": 7}])
def test_funpay_ping_rejects_unconfirmed_account_id(user_id):
    import html

    state = {"online": True, "phpsessid": "previous"}
    payload = html.escape(json.dumps({"userId": user_id}))
    session = SimpleNamespace(
        cookies={"PHPSESSID": "mock-session"},
        get=Mock(return_value=SimpleNamespace(text=f'data-app-data="{payload}"')),
    )
    ping = _function_from_bot("funpay_ping_and_raise", {
        "require_production_operation": lambda *_args: None,
        "get_fp_session": lambda: (session, {}, None),
        "fp_state": state, "re": re, "json": json, "html": html,
    })

    assert ping()[0] is False
    assert state["online"] is False
    assert state["phpsessid"] == "previous"


def test_funpay_ping_failure_clears_stale_online_state():
    class FailedSession:
        cookies = {}

        def get(self, *_args, **_kwargs):
            raise RuntimeError("connection failed")

    state = {
        "online": True, "error": None, "user_id": 7,
        "last_ping": "previous", "last_raise": "previous",
    }
    ping = _function_from_bot(
        "funpay_ping_and_raise",
        {
            "require_production_operation": lambda *_args: None,
            "get_fp_session": lambda: (FailedSession(), {}, None),
            "fp_state": state,
        },
    )

    ok, error = ping()

    assert not ok
    assert error == "Ошибка связи с FunPay: RuntimeError"
    assert "connection failed" not in error
    assert state["online"] is False
    assert state["user_id"] == 7


def test_funpay_session_configuration_error_clears_stale_online_state():
    state = {
        "online": True, "error": None, "user_id": 7,
        "last_ping": "previous", "last_raise": "previous",
    }
    ping = _function_from_bot(
        "funpay_ping_and_raise",
        {
            "require_production_operation": lambda *_args: None,
            "get_fp_session": Mock(side_effect=TypeError("invalid key type")),
            "fp_state": state,
        },
    )

    ok, error = ping()

    assert not ok
    assert "Ошибка подготовки сессии FunPay: TypeError" == error
    assert state["online"] is False


def test_funpay_lot_raise_failure_keeps_confirmed_connection_online():
    class Response:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            raise RuntimeError("profile request failed")

    class Session:
        cookies = {}

        def __init__(self):
            self.requests = 0

        def get(self, *_args, **_kwargs):
            self.requests += 1
            if self.requests == 1:
                return SimpleNamespace(
                    text='<body data-app-data="{&quot;userId&quot;: 7}">',
                )
            return Response("")

    state = {
        "online": False, "error": None, "user_id": None,
        "last_ping": "Never", "last_raise": "Not run",
    }
    ping = _function_from_bot(
        "funpay_ping_and_raise",
        {
            "require_production_operation": lambda *_args: None,
            "get_fp_session": lambda: (Session(), {"auto_raise_funpay": True}, None),
            "update_funpay_config": lambda *_args, **_kwargs: None,
            "re": re, "json": json, "html": __import__("html"),
            "time": time, "logging": logging,
            "fp_state": state,
        },
    )

    ok, error = ping(force_raise=True)

    assert not ok
    assert "Ошибка связи с FunPay" in error
    assert state["online"] is True
    assert state["user_id"] == 7


def test_funpay_worker_recovers_after_temporary_connection_and_polling_errors(caplog):
    import html as html_module

    state = {
        "online": False, "error": None, "user_id": None, "last_ping": "Never",
        "last_raise": "Not run", "csrf_token": None, "phpsessid": None,
    }

    class Clock:
        now = 1000
        sleeps = 0

        def time(self):
            return self.now

        def strftime(self, _format):
            return f"ping-{self.now}"

        def is_set(self):
            return False

        def wait(self, seconds):
            assert seconds == (15, 30, 15)[self.sleeps]
            self.sleeps += 1
            if self.sleeps == 3:
                raise StopIteration
            self.now += 180

    clock = Clock()
    response = SimpleNamespace(text='<body data-app-data="{&quot;userId&quot;: 7}">')
    session = SimpleNamespace(
        cookies={},
        get=Mock(side_effect=[response, RuntimeError("temporary network failure"), response]),
    )
    ping = _function_from_bot(
        "funpay_ping_and_raise",
        {
            "require_production_operation": lambda *_args: None,
            "get_fp_session": lambda: (session, {"last_raise_attempt_ts": 1000}, None),
            "fp_state": state, "re": re, "html": html_module, "json": json,
            "time": clock,
        },
    )
    snapshots = []

    def poll():
        snapshots.append((state["online"], state["error"], state["last_ping"]))
        if len(snapshots) == 2:
            raise RuntimeError("temporary polling failure")

    worker = _function_from_bot(
        "funpay_background_worker",
        {
            "fp_state": {},
            "migrate_funpay_delivery_config": Mock(),
            "recover_interrupted_funpay_deliveries": Mock(),
            "load_json": lambda *_args: {"golden_key": "test-key"},
            "FP_CONFIG_FILE": "unused",
            "funpay_ping_and_raise": ping,
            "funpay_check_unread_chats": poll,
            "funpay_stop_event": clock,
            "time": clock,
            "logging": logging,
        },
    )

    with caplog.at_level(logging.WARNING), pytest.raises(StopIteration):
        worker()

    assert snapshots[0] == (True, None, "ping-1000")
    assert snapshots[1][0] is False and snapshots[1][1] == "Ошибка связи с FunPay: RuntimeError"
    assert snapshots[1][2] == "ping-1000"
    assert snapshots[2] == (True, None, "ping-1360")
    assert session.get.call_count == 3
    assert "Ошибка фонового цикла FunPay" in caplog.text
    assert "temporary polling failure" not in caplog.text


def test_funpay_worker_stops_after_current_poll():
    stop_event = threading.Event()
    poll = Mock(side_effect=stop_event.set)
    load_config = Mock(return_value={"golden_key": "test-key"})
    recovery = Mock()
    worker = _function_from_bot(
        "funpay_background_worker",
        {
            "fp_state": {},
            "migrate_funpay_delivery_config": Mock(),
            "recover_interrupted_funpay_deliveries": recovery,
            "load_json": load_config,
            "FP_CONFIG_FILE": "unused",
            "funpay_ping_and_raise": Mock(),
            "funpay_check_unread_chats": poll,
            "funpay_stop_event": stop_event,
            "time": time,
            "logging": logging,
        },
    )

    worker()

    recovery.assert_called_once()
    poll.assert_called_once_with()
    load_config.assert_called_once()


def test_funpay_worker_does_not_poll_when_recovery_fails(caplog):
    recovery = Mock(side_effect=RuntimeError("recovery failed"))
    load_config = Mock()
    poll = Mock()
    worker = _function_from_bot(
        "funpay_background_worker",
        {
            "fp_state": {},
            "migrate_funpay_delivery_config": Mock(),
            "recover_interrupted_funpay_deliveries": recovery,
            "load_json": load_config,
            "funpay_check_unread_chats": poll,
            "logging": logging,
        },
    )

    with caplog.at_level(logging.ERROR):
        worker()

    recovery.assert_called_once()
    load_config.assert_not_called()
    poll.assert_not_called()
    assert "Не удалось инициализировать безопасный процесс выдачи FunPay" in caplog.text


@pytest.mark.parametrize(
    ("start_fails", "still_running"),
    [(False, False), (False, True), (True, False)],
)
def test_funpay_worker_is_joined_before_instance_mutex_release(start_fails, still_running, caplog):
    source = (ROOT / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    shutdown = next(
        node for node in module.body
        if isinstance(node, ast.Try)
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "release_python_instance_mutex"
            for call in ast.walk(node)
        )
    )
    events = []
    stop_event = threading.Event()

    class Worker:
        def start(self):
            events.append("start")
            if start_fails:
                raise RuntimeError("thread start failed")

        def join(self, timeout=None):
            assert stop_event.is_set()
            events.append(("join", timeout))

        def is_alive(self):
            return still_running

    def release(_handle):
        assert stop_event.is_set()
        events.append("release")

    namespace = {
        "SHARED_DATA_LOCK": __import__("contextlib").nullcontext(),
        "os": SimpleNamespace(path=SimpleNamespace(lexists=lambda path: True)),
        "DB_FILE": "vouchers.json",
        "FP_ORDERS_FILE": "orders.json",
        "threading": SimpleNamespace(Thread=lambda **_kwargs: Worker()),
        "funpay_background_worker": Mock(),
        "funpay_stop_event": stop_event,
        "funpay_worker": None,
        "start_playerok_monitor": Mock(),
        "bot": SimpleNamespace(infinity_polling=Mock(), get_me=lambda: SimpleNamespace(username="mock")),
        "restart_requested": False,
        "stop_accepting_delivery_transports": lambda: events.append("stop_transports"),
        "wait_for_delivery_transports": lambda: events.append("wait_transports"),
        "release_python_instance_mutex": release,
        "_instance_mutex": object(),
        "logging": logging,
    }
    code = compile(ast.Module(body=[shutdown], type_ignores=[]), "bot.py", "exec")

    if start_fails:
        with pytest.raises(RuntimeError, match="thread start failed"):
            exec(code, namespace)
    else:
        exec(code, namespace)

    expected = ["start", "stop_transports", "wait_transports"]
    if not start_fails:
        expected.append(("join", 30))
        if still_running:
            expected.append(("join", None))
    assert ("retaining the instance mutex" in caplog.text) is still_running
    assert events == expected + ["release"]


def test_legacy_delivery_toggle_only_displays_status():
    calls = []
    handler = _function_from_bot(
        "show_funpay_delivery_status",
        {"bot": _bot_stub(None), "check_fp_status": calls.append},
    )
    message = SimpleNamespace(text="🚦 Автовыдача: ВЫКЛ 🔴")
    handler(message)
    assert calls == [message]


def test_admin_start_text_reflects_current_funpay_mode():
    def build(config, policy):
        return _function_from_bot(
            "build_admin_start_text",
            {
                "load_json": lambda *a, **k: config,
                "FP_CONFIG_FILE": "cfg",
                "get_funpay_delivery_policy": lambda: policy,
                "BOT_USERNAME": "shop_bot",
            },
        )()

    on = build({"golden_key": "k"}, {"auto_delivery": True, "allow_chat_trade_url": True})
    off = build({"golden_key": "k"}, {"auto_delivery": False, "allow_chat_trade_url": True})
    none = build({}, {"auto_delivery": False, "allow_chat_trade_url": True})
    assert "Реальная автовыдача приостановлена" in on
    assert on == off
    assert "ключ не задан" in none
    for text in (on, off, none):
        assert "v5.2" not in text
        assert "MULTI-MARKET" not in text
        assert "Playerok" in text


def test_funpay_retry_with_other_steam_account_is_reported_and_not_sent():
    import contextlib

    record = {
        "key": "k1", "node_id": "77", "status": "retry_required", "buyer": "Buyer",
        "buyer_id": "5", "steam_partner_id": "111", "funpay_order_number": "ABC",
        "reservation": {"asset_ids": ["1001"]},
        "delivery_outcome": "failed", "delivery_attempt_id": "attempt",
        "delivery_pre_send_failure_attempt_id": "attempt", "delivery_attempt_finished_at": 1,
    }
    data = {"orders": {"k1": record}}
    saved, transport_calls = [], []
    fn = _function_from_bot(
        "record_funpay_buyer_input",
        {
            "re": re,
            "logging": logging,
            "time": time,
            "extract_steam_trade_url": lambda url: url,
            "funpay_orders_lock": contextlib.nullcontext(),
            "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
            "load_funpay_orders": lambda: data,
            "find_open_order_for_chat": lambda orders, node: record,
            "open_orders_for_chat": lambda orders, node: [record],
            "save_json": lambda *a: saved.append(a),
            "FP_ORDERS_FILE": "orders.json",
            "begin_delivery_attempt": lambda *a, **k: pytest.fail("must not begin"),
            "load_voucher_reservations": lambda: {},
            "reserved_asset_owners": lambda orders, vouchers: {"1001": "FunPay k1"},
            "FunPayOrderLedgerError": RuntimeError,
        },
    )
    result = fn(
        "77",
        "https://steamcommunity.com/tradeoffer/new/?partner=222&token=abc",
        "chat_trade_url",
        buyer_name="Buyer",
        buyer_id="5",
        offer_transport=lambda *a: transport_calls.append(a),
    )
    assert result[1] == "recipient_mismatch"
    assert record["status"] == "retry_required" and record["steam_partner_id"] == "111"
    assert not transport_calls and not saved


@pytest.mark.parametrize(
    ("outcome", "proof", "offer_id"),
    [
        (None, "attempt", None),
        ("unknown", "attempt", None),
        ("uncertain", "attempt", None),
        ("sending", "attempt", None),
        ("created_unconfirmed", "attempt", None),
        ("failed", None, None),
        ("failed", "other-attempt", None),
        ("failed", "attempt", "98765"),
    ],
)
def test_funpay_retry_requires_pre_send_failure_evidence(outcome, proof, offer_id):
    import contextlib
    import funpay_orders

    record = {
        "key": "order", "node_id": "77", "buyer": "Buyer", "buyer_id": "5",
        "status": "retry_required", "delivery_attempt_id": "attempt",
        "delivery_attempt_finished_at": 1, "delivery_outcome": outcome,
        "delivery_pre_send_failure_attempt_id": proof, "steam_trade_offer_id": offer_id,
        "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {"order": record}}
    reserve = Mock()
    transport = Mock()
    save = Mock()
    fn = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": lambda: {
            "allow_chat_trade_url": True, "auto_delivery": True,
        },
        "load_funpay_orders": lambda: data,
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "reserve_funpay_order": reserve, "save_json": save,
    })

    returned, result, _ = fn(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer", buyer_id="5", offer_transport=transport,
        message_id=12,
    )

    assert returned is record
    assert result == ("duplicate" if offer_id else "review")
    assert record["status"] == "retry_required"
    assert record["reservation"]["asset_ids"] == ["1001"]
    reserve.assert_not_called()
    transport.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("outcome", ["failed", "unknown"])
def test_funpay_unproven_transport_failure_is_uncertain(outcome):
    import contextlib
    import delivery_lifecycle
    import funpay_orders

    record = {
        "key": "order", "node_id": "77", "buyer": "Buyer", "buyer_id": "5",
        "status": "reserved", "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {"order": record}}
    reserve = Mock()
    transport = Mock(return_value=(outcome, "unconfirmed", None))
    fn = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging, "time": time,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": lambda: {
            "allow_chat_trade_url": True, "auto_delivery": True,
        },
        "load_funpay_orders": lambda: data, "save_json": Mock(), "FP_ORDERS_FILE": "unused",
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "reserve_funpay_order": reserve,
        "reserved_asset_owners": lambda *_args: {"1001": "FunPay order"},
        "load_voucher_reservations": lambda: {},
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True, "finish_delivery_transport": lambda: None,
    })

    _, result, _ = fn(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer", buyer_id="5", offer_transport=transport,
        message_id=12,
    )
    assert result == "delivery_uncertain"
    assert record["delivery_outcome"] == "unknown"
    assert record["reservation"]["asset_ids"] == ["1001"]
    assert "delivery_pre_send_failure_attempt_id" not in record
    reserve.assert_not_called()
    transport.assert_called_once()


@pytest.mark.parametrize(
    "message_id, payment_chat_id, selected_order_key, expected",
    [
        (100, None, None, "stale_input"),
        (150, None, None, "stale_input"),
        (151, None, None, "recipient_mismatch"),
        (None, None, None, "recipient_mismatch"),
        (151, "88", None, "review"),
        (151, "88", "k2", "review"),
    ],
)
def test_trade_url_respects_paid_event_reference(message_id, payment_chat_id, selected_order_key, expected):
    import contextlib

    record = {
        "key": "k2", "node_id": "77", "status": "awaiting_input", "buyer": "Buyer",
        "buyer_id": "5", "steam_partner_id": "111", "funpay_order_number": "NEW",
        "payment_message_id": 150, "payment_chat_id": payment_chat_id, "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {"k2": record}}
    saved, transport_calls = [], []
    fn = _function_from_bot(
        "record_funpay_buyer_input",
        {
            "re": re,
            "logging": logging,
            "time": time,
            "extract_steam_trade_url": lambda url: url,
            "funpay_orders_lock": contextlib.nullcontext(),
            "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
            "load_funpay_orders": lambda: data,
            "find_open_order_for_chat": lambda orders, node: record,
            "open_orders_for_chat": lambda orders, node: [record],
            "save_json": lambda *a: saved.append(a),
            "FP_ORDERS_FILE": "orders.json",
            "begin_delivery_attempt": lambda *a, **k: pytest.fail("must not begin"),
            "load_voucher_reservations": lambda: {},
            "reserved_asset_owners": lambda orders, vouchers: {"1001": "FunPay k2"},
            "FunPayOrderLedgerError": RuntimeError,
        },
    )
    result = fn(
        "77",
        "https://steamcommunity.com/tradeoffer/new/?partner=222&token=abc",
        "chat_trade_url",
        selected_order_key=selected_order_key,
        buyer_name="Buyer",
        buyer_id="5",
        offer_transport=lambda *a: transport_calls.append(a),
        message_id=message_id,
    )
    assert result[1] == expected
    assert record["status"] == "awaiting_input"
    assert not transport_calls and not saved


@pytest.fixture
def disabled_funpay_polling(tmp_path):
    import contextlib
    import hashlib
    import html as html_module
    import funpay_orders

    config_path = tmp_path / "funpay_config.json"
    config_path.write_text(json.dumps({"seen_msgs": {}}), encoding="utf-8")
    url = "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234"
    messages = [{"id": 11, "author": 555, "html": f'<a href="{url}">trade</a>'}]
    history = {"chat": {"node": {"id": 77, "name": "users-1-555"}, "messages": messages}}
    preview = ["first"]
    enabled = [False]
    sent = []

    def load_json(path, default):
        if path == config_path:
            return json.loads(config_path.read_text(encoding="utf-8"))
        return {"admin_id": 1}

    def save_json(path, data):
        assert path == config_path
        config_path.write_text(json.dumps(data), encoding="utf-8")

    lock = contextlib.nullcontext()
    update = _function_from_bot("update_funpay_config", {
        "SHARED_DATA_LOCK": lock, "load_json": load_json,
        "save_json": save_json, "FP_CONFIG_FILE": config_path,
    })
    update_pending = _function_from_bot("_update_disabled_funpay_input", {
        "SHARED_DATA_LOCK": lock, "load_json": load_json,
        "FP_CONFIG_FILE": config_path, "update_funpay_config": update,
    })
    fingerprint = _function_from_bot("_disabled_funpay_input_fingerprint", {
        "hashlib": hashlib, "json": json,
    })

    class Session:
        cookies = {}

        def get(self, request_url, **kwargs):
            if request_url.endswith("/chat/"):
                page = (
                    '<body data-app-data="{&quot;userId&quot;: 1}">'
                    '<a href="https://funpay.com/chat/?node=77" class="contact-item unread">'
                    '<div class="media-user-name">Buyer1</div>'
                    f'<div class="contact-item-message">{preview[0]}</div></a></body>'
                )
                return SimpleNamespace(text=page, raise_for_status=lambda: None)
            assert request_url.endswith("/chat/history")
            return SimpleNamespace(json=lambda: history, raise_for_status=lambda: None)

    session = Session()
    policy = lambda: {"allow_chat_trade_url": True, "auto_delivery": enabled[0]}
    bot_stub = SimpleNamespace(send_message=lambda *args, **kwargs: sent.append(args))
    notify = _function_from_bot("_notify_disabled_funpay_input_once", {
        "bot": bot_stub, "update_funpay_config": update,
    })
    record = Mock(side_effect=lambda *args, **kwargs: (
        None, "duplicate" if enabled[0] else "disabled", "stubbed"
    ))
    transport = Mock()
    namespace = {
        "re": re, "html": html_module, "json": json, "logging": logging,
        "load_json": load_json, "DB_FILE": "db",
        "get_fp_session": lambda: (session, load_json(config_path, {}), None),
        "get_funpay_delivery_policy": policy,
        "fp_state": {}, "message_signature": funpay_orders.message_signature,
        "parse_funpay_history_payload": funpay_orders.parse_funpay_history_payload,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "extract_text_attachment_href": funpay_orders.extract_text_attachment_href,
        "funpay_input_signature": funpay_orders.funpay_input_signature,
        "_disabled_funpay_input_fingerprint": fingerprint,
        "_update_disabled_funpay_input": update_pending,
        "_notify_disabled_funpay_input_once": notify,
        "_notify_unmatched_funpay_input_once": Mock(),
        "_notify_failed_funpay_input_once": Mock(),
        "_persist_funpay_input_handled": Mock(),
        "_report_funpay_input_result": Mock(),
        "pending_funpay_input_selections": {},
        "pending_funpay_input_selections_lock": lock,
        "record_funpay_buyer_input": record,
        "send_trade_offer": transport,
        "update_funpay_config": update, "bot": bot_stub,
    }
    watcher = _function_from_bot("funpay_check_unread_chats", namespace)
    return SimpleNamespace(
        watcher=watcher, messages=messages, preview=preview, enabled=enabled,
        config=lambda: load_json(config_path, {}), config_path=config_path,
        record=record, transport=transport, fingerprint=fingerprint,
        update_pending=update_pending, namespace=watcher.__globals__, sent=sent,
    )


def test_disabled_funpay_polling_persists_metadata_and_recovers_after_seller_reply(disabled_funpay_polling):
    env = disabled_funpay_polling
    env.watcher()
    saved = env.config()
    pending = saved["disabled_input_events"]["77"]
    assert set(pending) == {"11"}
    assert re.fullmatch(r"[0-9a-f]{64}", pending["11"])
    assert "steamcommunity" not in env.config_path.read_text(encoding="utf-8")
    assert "Fake1234" not in env.config_path.read_text(encoding="utf-8")
    assert '<a href=' not in env.config_path.read_text(encoding="utf-8")
    assert env.record.call_count == 1
    assert "останется доступным" in env.sent[0][1]

    env.messages.append({"id": 12, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    assert env.record.call_count == 2
    assert env.record.call_args.kwargs["message_id"] == 11
    assert env.record.call_args.kwargs["buyer_id"] == 555
    assert env.config()["disabled_input_events"]["77"] == {}
    env.transport.assert_not_called()


def test_disabled_funpay_input_is_saved_before_notification(disabled_funpay_polling):
    env = disabled_funpay_polling

    def fail_notification(*args, **kwargs):
        assert "11" in env.config()["disabled_input_events"]["77"]
        raise RuntimeError("notification failed")

    env.namespace["_notify_disabled_funpay_input_once"] = fail_notification
    env.watcher()
    assert "11" in env.config()["disabled_input_events"]["77"]
    env.messages.append({"id": 12, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    assert env.record.call_args.kwargs["message_id"] == 11
    assert env.config()["disabled_input_events"]["77"] == {}


@pytest.mark.parametrize("change", ["missing", "href", "author", "duplicate"])
def test_disabled_funpay_polling_rejects_unverified_message(disabled_funpay_polling, change):
    env = disabled_funpay_polling
    env.watcher()
    original = env.config()["disabled_input_events"]["77"]["11"]
    if change == "missing":
        env.messages.clear()
    elif change == "href":
        env.messages[0]["html"] = env.messages[0]["html"].replace("Fake1234", "Other123")
    elif change == "author":
        env.messages[0]["author"] = 1
    else:
        env.messages.append(dict(env.messages[0]))
    env.messages.append({"id": 12, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    assert env.record.call_count == 1
    assert env.config()["disabled_input_events"]["77"]["11"] == original
    env.transport.assert_not_called()


def test_disabled_funpay_polling_keeps_multiple_messages(disabled_funpay_polling):
    env = disabled_funpay_polling
    env.watcher()
    env.messages.append({
        "id": 12, "author": 555,
        "html": "https://steamcommunity.com/tradeoffer/new/?partner=333&token=Other123",
    })
    env.preview[0] = "second"
    env.watcher()
    assert set(env.config()["disabled_input_events"]["77"]) == {"11", "12"}
    env.messages.append({"id": 13, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    assert set(env.config()["disabled_input_events"]["77"]) == {"12"}
    env.watcher()
    assert env.config()["disabled_input_events"]["77"] == {}
    assert [call.kwargs["message_id"] for call in env.record.call_args_list] == [11, 12, 11, 12]


def test_disabled_funpay_recovery_keeps_ambiguous_input_pending(disabled_funpay_polling):
    env = disabled_funpay_polling
    env.watcher()
    env.record.return_value = (None, "ambiguous", "multiple orders")
    env.record.side_effect = None
    env.messages.append({"id": 12, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    assert env.record.call_count == 2
    assert "11" in env.config()["disabled_input_events"]["77"]
    env.transport.assert_not_called()


def test_disabled_funpay_review_does_not_block_new_buyer_message(disabled_funpay_polling):
    env = disabled_funpay_polling
    env.watcher()
    env.messages.append({
        "id": 12, "author": 555,
        "html": "https://steamcommunity.com/tradeoffer/new/?partner=333&token=Other123",
    })
    env.preview[0] = "second"
    env.enabled[0] = True
    env.record.side_effect = lambda *args, **kwargs: (
        None, "review" if kwargs["message_id"] == 11 else "duplicate", "stubbed"
    )
    env.watcher()
    assert env.record.call_args.kwargs["message_id"] == 12
    assert "11" in env.config()["disabled_input_events"]["77"]
    env.watcher()
    assert env.record.call_args.kwargs["message_id"] == 11
    assert "11" in env.config()["disabled_input_events"]["77"]
    env.transport.assert_not_called()


@pytest.mark.parametrize("problem", ["missing", "href", "author", "unmatched", "review", "exception"])
def test_disabled_funpay_problem_does_not_starve_next_message(disabled_funpay_polling, problem):
    env = disabled_funpay_polling
    env.watcher()
    env.messages.append({
        "id": 12, "author": 555,
        "html": "https://steamcommunity.com/tradeoffer/new/?partner=333&token=Other123",
    })
    env.preview[0] = "second"
    env.watcher()
    before = env.config()["disabled_input_events"]["77"].copy()
    if problem == "missing":
        env.messages.pop(0)
    elif problem == "href":
        env.messages[0]["html"] = env.messages[0]["html"].replace("Fake1234", "Other123")
    elif problem == "author":
        env.messages[0]["author"] = 1
    env.messages.append({"id": 13, "author": 1, "html": "seller reply"})
    env.enabled[0] = True

    def result(*args, **kwargs):
        if kwargs["message_id"] == 11:
            if problem == "exception":
                raise RuntimeError("simulated failure")
            if problem == "review":
                return None, "review", "manual review required"
            return None, "unmatched", "no order"
        return None, "duplicate", "handled"

    env.record.side_effect = result
    env.watcher()
    env.watcher()
    assert any(call.kwargs["message_id"] == 12 for call in env.record.call_args_list[2:])
    assert env.config()["disabled_input_events"]["77"] == {"11": before["11"]}
    env.transport.assert_not_called()


def test_disabled_funpay_recovery_does_not_retry_failed_attempt_after_restart(disabled_funpay_polling):
    import contextlib
    import copy
    import delivery_lifecycle
    import funpay_orders

    env = disabled_funpay_polling
    order = {
        "key": "order", "node_id": "77", "buyer": "Buyer1", "buyer_id": "555",
        "status": "reserved", "reservation": {"asset_ids": ["1001"]},
    }
    persisted = {"orders": {"order": order}}

    def load_orders():
        return copy.deepcopy(persisted)

    def save_orders(_path, data):
        persisted.clear()
        persisted.update(copy.deepcopy(data))

    transport = Mock(return_value=("failed_before_send", "stubbed failure", None))
    actual_record = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging, "time": time,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": env.namespace["get_funpay_delivery_policy"],
        "load_funpay_orders": load_orders, "save_json": save_orders,
        "FP_ORDERS_FILE": "orders",
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
        "reserved_asset_owners": lambda *_args: {"1001": "FunPay order"},
        "load_voucher_reservations": lambda: {},
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "begin_delivery_attempt": delivery_lifecycle.begin_delivery_attempt,
        "complete_delivery_attempt": delivery_lifecycle.complete_delivery_attempt,
        "begin_delivery_transport": lambda: True,
        "finish_delivery_transport": lambda: None,
    })
    env.namespace["record_funpay_buyer_input"] = actual_record
    env.namespace["send_trade_offer"] = transport
    env.watcher()
    env.enabled[0] = True
    env.messages.append({"id": 12, "author": 1, "html": "seller reply"})

    def crash_before_removal(*args, **kwargs):
        if kwargs.get("remove"):
            raise RuntimeError("simulated crash before queue update")
        return env.update_pending(*args, **kwargs)

    env.namespace["_update_disabled_funpay_input"] = crash_before_removal
    env.watcher()
    assert transport.call_count == 1
    assert persisted["orders"]["order"]["status"] == "retry_required"
    assert persisted["orders"]["order"]["delivery_outcome"] == "failed"
    assert (
        persisted["orders"]["order"]["delivery_pre_send_failure_attempt_id"]
        == persisted["orders"]["order"]["delivery_attempt_id"]
    )
    assert persisted["orders"]["order"]["delivery_input_ids"] == ["77:11"]
    assert "11" in env.config()["disabled_input_events"]["77"]

    env.namespace["_update_disabled_funpay_input"] = env.update_pending
    env.watcher()
    assert transport.call_count == 1
    assert env.config()["disabled_input_events"]["77"] == {}
    _, result, _ = actual_record(
        "77",
        "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer1", buyer_id=555,
        offer_transport=transport, message_id=14,
    )
    assert result == "retry_required"
    assert transport.call_count == 2
    assert persisted["orders"]["order"]["delivery_input_ids"] == ["77:11", "77:14"]


def test_disabled_funpay_legacy_attempt_fails_closed(disabled_funpay_polling):
    import contextlib
    import funpay_orders

    env = disabled_funpay_polling
    data = {"orders": {"order": {
        "key": "order", "node_id": "77", "buyer": "Buyer1", "buyer_id": "555",
        "status": "retry_required", "delivery_attempt_id": "old-attempt",
    }}}
    actual_record = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": env.namespace["get_funpay_delivery_policy"],
        "load_funpay_orders": lambda: data,
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
    })
    env.namespace["record_funpay_buyer_input"] = Mock(wraps=actual_record)
    env.watcher()
    env.enabled[0] = True
    env.watcher()
    assert env.namespace["_report_funpay_input_result"].call_args.args[3] == "review"
    env.transport.assert_not_called()


@pytest.mark.parametrize(
    ("status", "offer_id", "expected"),
    [
        ("delivery_uncertain", None, "uncertain"),
        ("sending", None, "in_progress"),
        ("retry_required", None, "duplicate"),
        ("offer_sent", "123456", "duplicate"),
    ],
)
def test_disabled_funpay_same_message_respects_delivery_state(
    disabled_funpay_polling, status, offer_id, expected
):
    import contextlib
    import funpay_orders

    env = disabled_funpay_polling
    order = {
        "key": "order", "node_id": "77", "buyer": "Buyer1", "buyer_id": "555",
        "status": status, "steam_trade_offer_id": offer_id,
        "delivery_input_ids": ["77:11"],
    }
    data = {"orders": {"order": order}}
    actual_record = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": env.namespace["get_funpay_delivery_policy"],
        "load_funpay_orders": lambda: data,
    })
    env.enabled[0] = True
    record, result, _ = actual_record(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer1", buyer_id=555,
        offer_transport=env.transport, message_id=11, deferred_recovery=True,
    )
    assert result == expected
    if expected in {"uncertain", "in_progress"}:
        assert record is order
    env.transport.assert_not_called()


def test_funpay_uncertain_new_input_with_other_buyer_requires_manual_review():
    import contextlib
    import funpay_orders

    order = {
        "key": "order", "node_id": "77", "buyer": "Buyer1", "buyer_id": "555",
        "status": "delivery_uncertain", "delivery_input_ids": ["77:11"],
        "reservation": {"asset_ids": ["1001"]},
    }
    data = {"orders": {"order": order}}
    reserve = Mock()
    pick = Mock()
    transport = Mock()
    save = Mock()
    actual_record = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": lambda: {
            "allow_chat_trade_url": True, "auto_delivery": True,
        },
        "load_funpay_orders": lambda: data,
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
        "reserve_funpay_order": reserve,
        "pick_cards_for_sets": pick,
        "save_json": save,
    })

    record, result, detail = actual_record(
        "77", "https://steamcommunity.com/tradeoffer/new/?partner=222&token=Fake1234",
        "chat_trade_url", buyer_name="Buyer1", buyer_id=999,
        offer_transport=transport, message_id=12,
    )

    assert record is order
    assert result == "buyer_mismatch"
    assert "ID" in detail
    assert order["status"] == "delivery_uncertain"
    assert order["buyer_id"] == "555"
    assert order["reservation"] == {"asset_ids": ["1001"]}
    reserve.assert_not_called()
    pick.assert_not_called()
    transport.assert_not_called()
    save.assert_not_called()

    sent = []
    report = _function_from_bot(
        "_report_funpay_input_result",
        {"bot": SimpleNamespace(send_message=lambda *args: sent.append(args))},
    )
    report(1, "77", record, result, detail, "chat_trade_url")
    assert len(sent) == 1
    assert "ручная проверка" in sent[0][1]


def test_disabled_funpay_legacy_review_preserves_each_pending_input(disabled_funpay_polling):
    import contextlib
    import funpay_orders

    env = disabled_funpay_polling
    env.watcher()
    env.messages.append({
        "id": 12, "author": 555,
        "html": "https://steamcommunity.com/tradeoffer/new/?partner=333&token=Other123",
    })
    env.preview[0] = "second"
    env.watcher()
    pending = env.config()["disabled_input_events"]["77"].copy()
    data = {"orders": {"order": {
        "key": "order", "node_id": "77", "status": "retry_required",
        "delivery_attempt_id": "old-attempt",
    }}}
    actual_record = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": env.namespace["get_funpay_delivery_policy"],
        "load_funpay_orders": lambda: data,
    })
    record = Mock(wraps=actual_record)
    env.namespace["record_funpay_buyer_input"] = record
    env.messages.append({"id": 13, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    env.watcher()
    assert [call.kwargs["message_id"] for call in record.call_args_list] == [11, 12]
    assert env.config()["disabled_input_events"]["77"] == pending
    assert env.namespace["_report_funpay_input_result"].call_count == 2
    env.transport.assert_not_called()


@pytest.mark.parametrize(
    ("status", "offer_id"),
    [("completed", None), ("sending", None), ("delivery_uncertain", None),
     ("awaiting_input", "123456")],
)
def test_disabled_funpay_recovery_does_not_repeat_delivery(disabled_funpay_polling, status, offer_id):
    import contextlib
    import funpay_orders

    env = disabled_funpay_polling
    order = {
        "key": "order", "node_id": "77", "buyer": "Buyer1", "buyer_id": "555",
        "status": status, "steam_trade_offer_id": offer_id,
    }
    data = {"orders": {"order": order}}
    actual_record = _function_from_bot("record_funpay_buyer_input", {
        "re": re, "logging": logging,
        "extract_steam_trade_url": funpay_orders.extract_steam_trade_url,
        "funpay_orders_lock": contextlib.nullcontext(),
        "get_funpay_delivery_policy": env.namespace["get_funpay_delivery_policy"],
        "load_funpay_orders": lambda: data,
        "find_open_order_for_chat": funpay_orders.find_open_order_for_chat,
        "open_orders_for_chat": funpay_orders.open_orders_for_chat,
    })
    record = Mock(wraps=actual_record)
    env.namespace["record_funpay_buyer_input"] = record
    env.watcher()
    env.messages.append({"id": 12, "author": 1, "html": "seller reply"})
    env.enabled[0] = True
    env.watcher()
    assert record.call_count == 2
    env.transport.assert_not_called()

def test_funpay_dashboard_excludes_voucher_reserved_cards_from_available_sets():
    from contextlib import nullcontext
    from asset_release_transactions import AssetReleaseTransactionError
    from funpay_orders import filter_reserved_assets

    cache = {"games": {"Game": {f"730-{i}": [str(i)] for i in range(1, 6)}}, "card_catalog_version": 1, "card_catalog": {"Game": {"app_id": "730", "card_names": [f"730-{i}" for i in range(1, 6)]}}}
    vouchers = {"voucher": {"delivery_state": "uncertain", "reserved_asset_ids": ["1"]}}
    count = _function_from_bot("count_available_sets", {})
    apply_reservations = _function_from_bot("apply_reserved_assets_to_cache", {
        "load_voucher_reservations": lambda: vouchers,
        "filter_reserved_assets": filter_reserved_assets,
    })
    dashboard = _function_from_bot("build_funpay_dashboard_text", {
        "get_funpay_delivery_policy": lambda: {},
        "funpay_orders_lock": nullcontext(),
        "load_funpay_orders": lambda: {"orders": {}},
        "load_verified_inventory_cache": lambda: (cache, None, None),
        "apply_reserved_assets_to_cache": apply_reservations,
        "count_available_sets": count,
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "fp_state": {},
        "html": __import__("html"),
    })

    assert count(cache)[0] == 1
    assert "Доступно полных сетов в кэше: <b>0</b>" in dashboard()
    assert cache["games"]["Game"]["730-1"] == ["1"]


def test_funpay_dashboard_counts_refund_and_identity_reviews():
    from contextlib import nullcontext
    from asset_release_transactions import AssetReleaseTransactionError

    dashboard = _function_from_bot("build_funpay_dashboard_text", {
        "get_funpay_delivery_policy": lambda: {},
        "funpay_orders_lock": nullcontext(),
        "load_funpay_orders": lambda: {"orders": {
            "refund": {"status": "refund_review"},
            "identity": {"status": "identity_review"},
            "conflict": {"status": "reserved", "buyer_identity_conflict": True},
        }},
        "load_verified_inventory_cache": lambda: (None, None, "unavailable"),
        "apply_reserved_assets_to_cache": lambda cache, orders: cache,
        "count_available_sets": lambda cache: (0, None),
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "logging": logging,
        "fp_state": {},
        "html": __import__("html"),
    })

    assert "🛡 Требуют проверки: <b>3</b>" in dashboard()


@pytest.mark.parametrize("error", [
    FunPayOrderLedgerError("private-ledger-error"),
    __import__("asset_release_transactions").AssetReleaseTransactionError("private-wal-error"),
])
def test_funpay_dashboard_handles_unreadable_ledger_without_false_counts(error):
    from contextlib import nullcontext
    from asset_release_transactions import AssetReleaseTransactionError

    dashboard = _function_from_bot("build_funpay_dashboard_text", {
        "get_funpay_delivery_policy": lambda: {},
        "funpay_orders_lock": nullcontext(),
        "load_funpay_orders": lambda: (_ for _ in ()).throw(error),
        "load_verified_inventory_cache": lambda: (None, None, "unavailable"),
        "apply_reserved_assets_to_cache": lambda cache, orders: cache,
        "count_available_sets": lambda cache: (0, None),
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "logging": logging,
        "fp_state": {},
        "html": __import__("html"),
    })
    text = dashboard()
    assert "Журнал заказов недоступен; проверь /fpwaldia" in text
    assert "Всего заказов в журнале: <b>недоступно</b>" in text
    assert "Ожидают данные: <b>недоступно</b>" in text
    assert "Зарезервировано заказов: <b>недоступно</b>" in text
    assert "Требуют проверки: <b>недоступно</b>" in text
    assert "Steam-предложений создано: <b>недоступно</b>" in text
    assert "Ожидают подтверждения ASF: <b>недоступно</b>" in text
    assert "Сделки вручную подтверждены: <b>недоступно</b>" in text
    assert "Отменены: <b>недоступно</b>" in text
    assert "private-ledger-error" not in text and "private-wal-error" not in text


def test_sales_dashboard_excludes_order_reserved_cards_from_available_sets():
    import time
    from asset_release_transactions import AssetReleaseTransactionError
    from funpay_orders import FunPayOrderLedgerError, filter_reserved_assets
    from sales_analytics import summarize_sales

    cache = {
        "games": {"Game": {f"730-{i}": [str(i)] for i in range(1, 6)}},
        "card_catalog_version": 1,
        "card_catalog": {"Game": {"app_id": "730", "card_names": [f"730-{i}" for i in range(1, 6)]}},
        "updated_at": 1700000000,
    }
    orders = {
        "fp-order-1": {
            "status": "identity_review",
            "reservation": {"asset_ids": ["1"]},
        }
    }
    analytics = _function_from_bot("build_sales_analytics_text", {
        "DB_FILE": "vouchers.json",
        "load_json": lambda *_args: {"vouchers": {}},
        "load_verified_inventory_cache": lambda: (cache, "inventory.json", None),
        "apply_reserved_assets_to_cache": lambda data: filter_reserved_assets(
            data, orders, {}
        ),
        "count_available_sets": _function_from_bot("count_available_sets"),
        "summarize_sales": lambda vouchers, sets, updated_at: summarize_sales(
            vouchers, sets, updated_at, now=1700000000
        ),
        "time": time,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
    })

    text = analytics()

    assert "Доступных полных сетов: **0**" in text
    assert "Полных сетов в кэше: **1**" not in text


def test_identity_review_blocks_order_selection_without_storing_input():
    from contextlib import nullcontext

    sent = []
    pending = {}
    queue = _function_from_bot("_queue_funpay_order_selection", {
        "time": time,
        "pending_funpay_input_selections": pending,
        "pending_funpay_input_selections_lock": nullcontext(),
        "bot": SimpleNamespace(send_message=lambda *args, **kwargs: sent.append((args, kwargs))),
        "uuid": __import__("uuid"),
        "types": SimpleNamespace(
            InlineKeyboardMarkup=lambda *args, **kwargs: None,
            InlineKeyboardButton=lambda *args, **kwargs: None,
        ),
    })

    queue(
        1, "77", "Buyer", "555",
        "https://steamcommunity.com/tradeoffer/new/?partner=222&token=abc",
        "chat_trade_url",
        [
            {"key": "ok", "status": "reserved"},
            {"key": "identity", "status": "identity_review"},
        ],
    )

    assert pending == {}
    assert len(sent) == 1
    assert "конфликт личности покупателя" in sent[0][0][1]
    assert "reply_markup" not in sent[0][1]


    sent.clear()
    queue(
        1, "77", "Buyer", "555",
        "https://steamcommunity.com/tradeoffer/new/?partner=222&token=def",
        "chat_trade_url",
        [{"key": "reserved-conflict", "status": "reserved", "buyer_identity_conflict": True}],
    )
    assert pending == {}
    assert len(sent) == 1
    assert "конфликт личности покупателя" in sent[0][0][1]
    assert "reply_markup" not in sent[0][1]


def test_supplier_dashboard_in_safe_mode_does_not_call_api(monkeypatch):
    import html
    import os
    import logging

    monkeypatch.setenv("CARD_BOT_MODE", "test")
    monkeypatch.setenv("LITTLEFOX_API_KEY", "test-only-key")
    monkeypatch.setenv("GENGINE_API_KEY", "test-only-key")
    client = Mock(side_effect=AssertionError("no network in test mode"))
    dashboard = _function_from_bot("build_supplier_dashboard_text", {
        "os": os,
        "html": html,
        "logging": logging,
        "LittleFoxClient": client,
        "LittleFoxApiError": RuntimeError,
        "GEngineClient": client,
        "GEngineApiError": RuntimeError,
    })

    text = dashboard()

    assert "внешний запрос заблокирован безопасным режимом" in text
    client.assert_not_called()


def test_supplier_dashboard_renders_read_only_account_and_catalog(monkeypatch):
    import html
    import os
    import logging
    from types import SimpleNamespace

    monkeypatch.setenv("CARD_BOT_MODE", "production")
    monkeypatch.setenv("LITTLEFOX_API_KEY", "test-only-key")
    client = Mock()
    client.return_value.get_account.return_value = SimpleNamespace(
        api_access="enabled", balance="100.00", held="20.00", currency="RUB",
        requests_per_minute=60,
    )
    client.return_value.list_products.return_value = SimpleNamespace(
        total=1, has_more=False,
        items=[SimpleNamespace(
            name="<Product>", category="Cards", stock=4, stock_unlimited=False,
            price="10.00", currency="RUB",
        )],
    )
    dashboard = _function_from_bot("build_supplier_dashboard_text", {
        "os": os,
        "html": html,
        "logging": logging,
        "LittleFoxClient": client,
        "LittleFoxApiError": RuntimeError,
    })

    text = dashboard()

    assert "100.00 RUB" in text
    assert "&lt;Product&gt;" in text
    assert "Покупки и списания отключены" in text
    client.return_value.get_account.assert_called_once_with(currency="RUB")
    client.return_value.list_products.assert_called_once_with(
        limit=10, lang="ru", currency="RUB"
    )


def test_supplier_dashboard_renders_gengine_catalog_read_only(monkeypatch):
    import html
    import os
    import logging
    from types import SimpleNamespace

    monkeypatch.setenv("CARD_BOT_MODE", "production")
    monkeypatch.delenv("LITTLEFOX_API_KEY", raising=False)
    monkeypatch.setenv("GENGINE_API_KEY", "test-only-key")
    client = Mock()
    client.return_value.get_balance.return_value = ("150.00", "RUB")
    client.return_value.list_products.return_value = SimpleNamespace(
        total=1, has_more=False,
        items=[SimpleNamespace(product_id=9, name="<Game>", price="99.00")],
    )
    dashboard = _function_from_bot("build_supplier_dashboard_text", {
        "os": os,
        "html": html,
        "logging": logging,
        "GEngineClient": client,
        "GEngineApiError": RuntimeError,
    })

    text = dashboard()

    assert "150.00 RUB" in text
    assert "&lt;Game&gt;" in text
    assert "ID 9" in text
    assert "Покупки и списания отключены" in text
    client.return_value.get_balance.assert_called_once_with()
    client.return_value.list_products.assert_called_once_with(limit=10)


@pytest.mark.parametrize("guard_rejected", [False, True])
@pytest.mark.parametrize("poll_expires", [False, True])
def test_steam_login_uses_matching_mafile_when_asf_cannot_provide_code(monkeypatch, tmp_path, guard_rejected, poll_expires):
    import base64
    import json
    import logging
    import os
    import re
    from types import SimpleNamespace

    monkeypatch.setenv("CARD_BOT_MODE", "production")
    monkeypatch.setenv("STEAM_MAFILE_PATH", "private-account.mafile")
    saved = {}
    post_calls = []
    transfer_calls = []
    clock = [0.0]

    def advance_clock(seconds):
        clock[0] += seconds

    class FakeResponse:
        def __init__(self, payload, rejected=False):
            self.payload = payload
            self.rejected = rejected

        def json(self):
            return self.payload

        def raise_for_status(self):
            if self.rejected:
                raise RuntimeError("private-server-response-test")
            return None

    class FakeRequests:
        @staticmethod
        def get(*_args, **_kwargs):
            return FakeResponse({"response": {
                "publickey_mod": "aabb", "publickey_exp": "10001", "timestamp": "1",
            }})

        @staticmethod
        def post(url, **kwargs):
            post_calls.append((url, kwargs))
            if "BeginAuthSessionViaCredentials" in url:
                return FakeResponse({"response": {
                    "client_id": "client-test", "request_id": "request-test",
                    "steamid": "76561198000000001",
                }})
            if "PollAuthSessionStatus" in url:
                if poll_expires:
                    advance_clock(kwargs["timeout"])
                    return FakeResponse({"response": {}})
                return FakeResponse({"response": {
                    "access_token": "access-test", "refresh_token": "refresh-test",
                }})
            return FakeResponse({"response": {}}, rejected=guard_rejected)

    class FakeWebResponse:
        def raise_for_status(self):
            return None

    class FakeWebSession:
        def __init__(self):
            self.headers = {}
            self.cookies = [SimpleNamespace(
                name="steamLoginSecure",
                value="76561198000000001%7C%7Cweb-session-test",
            )]

        def post(self, url, **kwargs):
            if "finalizelogin" in url:
                return FakeResponse({"transfer_info": [{
                    "url": "https://steamcommunity.com/login/settoken",
                    "params": {"nonce": "private-refresh-test"},
                }]})
            transfer_calls.append((url, kwargs))
            return FakeWebResponse()

        def get(self, url, **kwargs):
            transfer_calls.append((url, kwargs))
            return FakeWebResponse()

    FakeRequests.Session = FakeWebSession

    class FakeRsa:
        @staticmethod
        def PublicKey(_mod, _exp):
            return object()

        @staticmethod
        def encrypt(_password, _key):
            return b"encrypted-test-password"

    guard = Mock(return_value="ABCDE")
    finalize = _function_from_bot("_finalize_steam_web_session", {
        "requests": FakeRequests, "random": random, "logging": logging,
        "cookie_steam_id": lambda cookie: cookie.split("%7C%7C")[0],
    })
    session, error = _function_from_bot("get_steam_session", {
        "os": os,
        "time": SimpleNamespace(time=lambda: 1000, monotonic=lambda: clock[0], sleep=advance_clock),
        "json": json,
        "base64": base64,
        "rsa": FakeRsa,
        "requests": FakeRequests,
        "re": re,
        "logging": logging,
        "load_json": lambda *_args: {},
        "save_json": lambda path, value: saved.update({path: value}),
        "asf_command": lambda _command: (False, "offline"),
        "steam_guard_code_from_mafile": guard,
        "SteamGuardMafileError": RuntimeError,
        "STEAM_LOGIN": "account-test",
        "STEAM_ID": "76561198000000001",
        "STEAM_PASSWORD": "test-only-password",
        "SESSION_FILE": str(tmp_path / "steam_session.json"),
        "_finalize_steam_web_session": finalize,
    })()

    if guard_rejected:
        assert session is None
        assert "RuntimeError" in error
        assert "private-server-response-test" not in error
        assert not saved
        assert not any("PollAuthSessionStatus" in url for url, _ in post_calls)
        return
    if poll_expires:
        assert session is None
        assert "60 секунд" in error
        assert not saved
        assert clock[0] == 60
        assert len([url for url, _ in post_calls if "PollAuthSessionStatus" in url]) == 5
        return
    assert error is None
    assert session == "76561198000000001%7C%7Cweb-session-test"
    assert saved[str(tmp_path / "steam_session.json")]["steamLoginSecure"] == session
    assert "access-test" not in json.dumps(saved)
    assert len(transfer_calls) == 1
    assert transfer_calls[0][0] == "https://steamcommunity.com/login/settoken"
    assert "data" in transfer_calls[0][1]
    guard.assert_called_once_with(
        "private-account.mafile",
        expected_steam_id="76561198000000001",
        expected_login="account-test",
    )
    update_request = next(
        kwargs for url, kwargs in post_calls
        if "UpdateAuthSessionWithSteamGuardCode" in url
    )
    assert json.loads(update_request["data"]["input_json"])["code"] == "ABCDE"

def test_operator_sees_storage_failure_during_inventory_refresh():
    from asset_release_transactions import AssetReleaseTransactionError

    messages = []
    refresh = _function_from_bot("handle_refresh_cache", {
        "bot": _bot_stub(lambda chat_id, text: messages.append(text)),
        "update_inventory_cache": Mock(side_effect=FunPayOrderLedgerError("private details")),
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
    })

    refresh(SimpleNamespace(chat=SimpleNamespace(id=1)))

    assert len(messages) == 2
    assert "/fpwaldia" in messages[-1]
    assert "private details" not in messages[-1]

@pytest.mark.parametrize("platform", [{}, {"platform": "funpay"}])
def test_funpay_voucher_blocks_real_transport_before_reservation(platform):
    from contextlib import nullcontext

    voucher = {"sets": 1, **platform}
    messages = []
    transport = Mock(side_effect=AssertionError("real transport must not run"))
    execute = _function_from_bot("execute_delivery", {
        "bot": _bot_stub(lambda chat_id, text: messages.append(text)),
        "extract_steam_trade_url": lambda value: value,
        "re": re,
        "delivery_lock": nullcontext(),
        "load_voucher_database": lambda: {"vouchers": {"code": voucher}},
        "send_trade_offer": transport,
    })

    assert execute(1, "code", "https://steamcommunity.com/tradeoffer/new/?partner=1&token=test",
                   offer_transport=transport) is False
    transport.assert_not_called()
    assert voucher == {"sets": 1, **platform}
    assert "приостановлена" in messages[-1]

def test_operator_reconciliation_view_does_not_read_partial_ledger():
    from contextlib import nullcontext
    from asset_release_transactions import AssetReleaseTransactionError

    bot_stub = _bot_stub(Mock())
    read_ledger = Mock()
    show = _function_from_bot("show_funpay_unresolved_deliveries", {
        "bot": bot_stub,
        "_is_wal_admin_message": lambda message: True,
        "funpay_orders_lock": nullcontext(),
        "ASSET_RELEASE_JOURNAL": SimpleNamespace(diagnose=lambda: {"status": "recoverable"}),
        "load_funpay_order_ledger": read_ledger,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "DeliveryReconciliationError": DeliveryReconciliationError,
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
    })
    show(SimpleNamespace(chat=SimpleNamespace(id=1)))

    read_ledger.assert_not_called()
    assert "/fpwaldia" in bot_stub.send_message.call_args.args[1]


def test_operator_reconciliation_view_reads_confirmed_ledger_without_recovery():
    from contextlib import nullcontext
    from asset_release_transactions import AssetReleaseTransactionError
    from delivery_reconciliation import list_unresolved_deliveries

    ledger = {"orders": {"test-order": {
        "status": "identity_review",
        "updated_at": 1_700_000_000,
        "delivery_attempt_started_at": 10**30,
        "reservation": {
            "asset_ids": ["501"],
            "account_id": "stock-a",
            "steam_id": "76561198000012345",
        },
    }}}
    bot_stub = _bot_stub(Mock())
    read_ledger = Mock(return_value=ledger)
    render = _function_from_bot("_format_funpay_reconciliation_pages", {
        "html": __import__("html"),
        "time": time,
    })
    show = _function_from_bot("show_funpay_unresolved_deliveries", {
        "bot": bot_stub,
        "_is_wal_admin_message": lambda message: True,
        "funpay_orders_lock": nullcontext(),
        "ASSET_RELEASE_JOURNAL": SimpleNamespace(diagnose=lambda: {"status": "completed"}),
        "FP_ORDERS_FILE": "orders.json",
        "load_funpay_order_ledger": read_ledger,
        "list_unresolved_deliveries": list_unresolved_deliveries,
        "_format_funpay_reconciliation_pages": render,
        "FunPayOrderLedgerError": FunPayOrderLedgerError,
        "DeliveryReconciliationError": DeliveryReconciliationError,
        "AssetReleaseTransactionError": AssetReleaseTransactionError,
    })
    show(SimpleNamespace(chat=SimpleNamespace(id=1)))

    read_ledger.assert_called_once_with("orders.json", read_only=True)
    page = bot_stub.send_message.call_args_list[0].args[1]
    assert "identity_review" in page and "stock-a" in page and "2345" in page
    assert "76561198000012345" not in page
    assert "2023-11-14 22:13:20 UTC" in page
    assert "Попытка:</b> не зафиксировано" in page
    assert "сверь покупателя с событием оплаты в FunPay" in page

def test_funpay_worker_limits_poll_backoff_and_resets_after_success():
    delays = []
    statuses = []
    state = {}
    poll = Mock(side_effect=[False] * 5 + [True])

    def wait(delay):
        delays.append(delay)
        statuses.append(state['poll_status'])
        if len(delays) == 6:
            raise StopIteration

    worker = _function_from_bot("funpay_background_worker", {
        "fp_state": state,
        "migrate_funpay_delivery_config": Mock(),
        "recover_interrupted_funpay_deliveries": Mock(),
        "load_json": lambda *_args: {"golden_key": "mock"},
        "FP_CONFIG_FILE": "unused",
        "funpay_ping_and_raise": Mock(),
        "funpay_check_unread_chats": poll,
        "funpay_stop_event": SimpleNamespace(is_set=lambda: False, wait=wait),
        "time": SimpleNamespace(time=lambda: 1000),
    })

    with pytest.raises(StopIteration):
        worker()
    assert delays == [30, 60, 120, 180, 180, 15]
    assert statuses[0] == "Ошибка чтения, повтор через 30 с"
    assert statuses[-1] == "Последний опрос успешен"


@pytest.mark.parametrize("runtime_state", ["fresh", "ready", "interrupted"])
def test_windows_bot_reaches_polling_and_shuts_down_without_real_network(tmp_path, runtime_state):
    import os
    import subprocess
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows bot entry point uses the Win32 process mutex")

    interrupted = runtime_state == "interrupted"
    order_path = tmp_path / "funpay_orders.json"
    reservation = {
        "asset_ids": ["501"],
        "asset_locations": [{"game": "Game", "card": "Card", "asset_id": "501"}],
    }
    orders = {"test-order": {
        "status": "sending",
        "delivery_attempt_id": "test-attempt",
        "reservation": reservation,
    }} if interrupted else {}
    if runtime_state != "fresh":
        order_path.write_text(json.dumps({"orders": orders}), encoding="utf-8")
        (tmp_path / "vouchers.json").write_text('{"admin_id": 42, "vouchers": {}}', encoding="utf-8")
    probe = """
import os
from pathlib import Path
import runpy
import socket
import sys
from types import SimpleNamespace
import telebot

def unexpected(*args, **kwargs):
    raise AssertionError("network access in startup smoke test")

socket.socket.connect = unexpected
telebot.TeleBot.send_message = lambda *args, **kwargs: None
def get_me(self):
    assert (Path(os.environ["CARDBOT_DATA_DIR"]) / "funpay_orders.json").is_file()
    return SimpleNamespace(username="offline_bot")

telebot.TeleBot.get_me = get_me
def finish_polling(self, **kwargs):
    assert kwargs == {"timeout": 45, "skip_pending": False}
    print("POLLING_REACHED")

telebot.TeleBot.infinity_polling = finish_polling
result = runpy.run_path(sys.argv[1], run_name="__main__")
assert result["BOT_USERNAME"] == "offline_bot"
assert not result["funpay_worker"].is_alive()
assert result["fp_state"]["poll_status"] == "Остановлен"
print("CLEAN_SHUTDOWN")
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(ROOT / "bot.py")],
        cwd=ROOT,
        env={
            **os.environ,
            "CARD_BOT_MODE": "production",
            "CARDBOT_DATA_DIR": str(tmp_path),
            "TG_TOKEN": "12345:synthetic",
            "TG_ADMIN_ID": "42",
            "STEAM_LOGIN": "",
            "STEAM_PASSWORD": "",
            "PLAYEROK_TOKEN": "",
        },
        capture_output=True,
        text=True,
        timeout=20,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["POLLING_REACHED", "CLEAN_SHUTDOWN"]
    assert (tmp_path / ".funpay_orders.json.initialized").is_file()
    assert (tmp_path / ".vouchers.json.initialized").is_file()
    if runtime_state == "fresh":
        assert json.loads(order_path.read_text(encoding="utf-8")) == {"orders": {}}
        assert json.loads((tmp_path / "vouchers.json").read_text(encoding="utf-8")) == {
            "admin_id": None, "vouchers": {},
        }

    if interrupted:
        record = json.loads(order_path.read_text(encoding="utf-8"))["orders"]["test-order"]
        assert record["status"] == "delivery_uncertain"
        assert record["delivery_attempt_id"] == "test-attempt"
        assert record["reservation"] == reservation

def test_payment_conflicting_with_prior_refund_cannot_create_order(caplog):
    from contextlib import nullcontext

    ledger = {"orders": {}, "refunds": {"ABC123": {"node_id": "77", "refunded_at": 10}}}
    register = Mock()
    write = Mock()
    payment = _function_from_bot("register_funpay_payment", {
        "extract_order_number": lambda text: "ABC123",
        "funpay_orders_lock": nullcontext(),
        "load_funpay_orders": lambda: ledger,
        "register_payment": register,
        "save_json": write,
        "logging": logging,
    })

    assert payment("88", "Buyer", "payment", 1, 1) == (None, False)
    assert "different chats" in caplog.text
    assert "ABC123" not in caplog.text
    assert not ledger["orders"]
    register.assert_not_called()
    write.assert_not_called()


@pytest.mark.parametrize("payload,http_error", [(None, False), ([], False), ({}, True)])
def test_inventory_invalid_response_preserves_cache_and_hides_transport_details(payload, http_error):
    from steam_inventory import collect_inventory_pages, SteamInventoryPaginationError, SteamInventoryRateLimitError
    secret = "private-cookie-in-transport-error"
    response = SimpleNamespace(
        status_code=503 if http_error else 200,
        raise_for_status=Mock(side_effect=RuntimeError(secret) if http_error else None),
        json=lambda: payload,
    )
    save = Mock()
    refresh = _function_from_bot("update_inventory_cache", {
        "require_production_operation": lambda *_a: None,
        "get_verified_steam_session": lambda: ({"steam_id": "76561198000000001", "cookie": secret}, None),
        "random": random,
        "requests": SimpleNamespace(get=Mock(return_value=response)),
        "collect_inventory_pages": collect_inventory_pages,
        "SteamInventoryPaginationError": SteamInventoryPaginationError,
        "SteamInventoryRateLimitError": SteamInventoryRateLimitError,
        "save_json": save,
    })
    cache, error = refresh()
    assert cache is None and error
    assert secret not in error
    save.assert_not_called()


def test_windows_console_symbols_do_not_interrupt_runtime():
    import io

    output = io.BytesIO()
    console = io.TextIOWrapper(output, encoding="cp1251")
    source = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8-sig"))
    setup = next(node for node in source.body if isinstance(node, ast.For)
                 and isinstance(node.target, ast.Name)
                 and node.target.id == "_console_stream")
    exec(compile(ast.Module(body=[setup], type_ignores=[]), "bot.py", "exec"),
         {"sys": SimpleNamespace(stdout=console, stderr=io.StringIO())})
    console.write("Steam \u2713 \u2717")
    console.flush()
    assert console.encoding == "cp1251"
    assert output.getvalue() == b"Steam \\u2713 \\u2717"


def test_known_unavailable_card_type_blocks_false_complete_set():
    import copy
    from funpay_orders import filter_reserved_assets
    cache = _cache_for("acc_a", STEAM_A)
    cache["games"]["Game"]["730-unavailable_type"] = []
    cache["card_catalog"]["Game"]["card_names"].append("730-unavailable_type")
    filtered = filter_reserved_assets(cache, {}, {})
    assert "730-unavailable_type" in filtered["games"]["Game"]
    before = copy.deepcopy(filtered)
    count, details = _function_from_bot("count_available_sets")(filtered)
    assert count == 0 and details == []
    assets, bundle, error = _pick_cards_for(filtered, "acc_a")(1)
    assert assets is None and bundle is None and error
    assert filtered == before


def test_pick_updates_card_count_and_cannot_select_same_assets_twice():
    cache = _cache_for("acc_a", STEAM_A)
    cache["total_cards"] = 5
    assets, bundle, error = _pick_cards_for(cache, "acc_a")(1)
    assert error is None and len(assets) == 5
    updated, _, _ = bundle
    assert updated["total_cards"] == 0
    assert sum(len(ids) for cards in updated["games"].values() for ids in cards.values()) == 0
    again, _, error = _pick_cards_for(updated, "acc_a")(1)
    assert again is None and error


@pytest.mark.parametrize("assets", [["1", "invalid"], ["1", "1"], [1, "1"], [True], ["0"], ["01"], ["١"], "123", None, []])
def test_trade_rejects_invalid_asset_list_without_sending_partial_offer(assets):
    session = Mock(side_effect=AssertionError("must reject before authentication"))
    post = Mock(side_effect=AssertionError("must not send"))
    send = _function_from_bot("send_trade_offer", {
        "require_production_operation": lambda *_: None,
        "extract_steam_trade_url": lambda value: value,
        "urllib": urllib, "re": re,
        "get_verified_steam_session": session,
        "requests": SimpleNamespace(post=post),
    })
    outcome, message, offer = send("https://steamcommunity.com/tradeoffer/new/?partner=123&token=test", assets, "test-order", report_pre_send_failure=True)
    assert outcome == "failed_before_send" and offer is None
    session.assert_not_called()
    post.assert_not_called()


@pytest.mark.parametrize("payload", [[], None, {}, {"success": True},
    {"tradeofferid": None}, {"tradeofferid": True}, {"tradeofferid": "0"},
    {"tradeofferid": "invalid-private-response"}, {"tradeofferid": "١٢٣"}])
@pytest.mark.parametrize("http_status", [200, 307])
def test_ambiguous_steam_success_response_never_confirms_or_reports_sent(payload, http_status):
    response = Mock(status_code=http_status)
    response.json.return_value = payload
    post = Mock(return_value=response)
    confirm = Mock(side_effect=AssertionError("unidentified offer must not be confirmed"))
    send = _function_from_bot("send_trade_offer", {
        "require_production_operation": lambda *_: None,
        "requests": SimpleNamespace(post=post), "urllib": urllib,
        "random": random, "json": json, "time": SimpleNamespace(sleep=Mock()),
        "extract_steam_trade_url": lambda value: value,
        "get_verified_steam_session": lambda: ({"cookie":"test-cookie","asf_bot":"test"}, None),
        "asf_command": confirm,
    })
    outcome, message, offer = send("https://steamcommunity.com/tradeoffer/new/?partner=123&token=test", ["123"], "test-order")
    assert outcome == "unknown" and offer is None
    assert "invalid-private-response" not in message
    post.assert_called_once()
    confirm.assert_not_called()
    assert post.call_args.kwargs["allow_redirects"] is False
