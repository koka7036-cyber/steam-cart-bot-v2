import ast
import asyncio
import base64
import json
import logging
import random
import re
import time
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from delivery_reconciliation import DeliveryReconciliationError
from funpay_orders import FunPayOrderLedgerError

from operation_guard import (
    OperationBlockedError,
    get_operation_mode,
    require_production_operation,
)
from playerok_monitor import PlayerokMonitor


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
        "require_production_operation": require_production_operation,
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
        "Steam не подтвердил создание trade offer.",
        None,
    )
    assert "PRIVATE_SERVER_RESPONSE" not in outcome[1]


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
            "get_fp_session": lambda: (_Session(), {}, None),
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
    assert "ответ FunPay: Подождите 3 часа" in status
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
    assert watcher() is None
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
    assert mode_gate < telegram_client < telegram_request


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


def test_inventory_refresh_reports_only_aggregated_counters():
    import logging
    import random
    import time
    from contextlib import nullcontext

    def tag(name):
        return {"internal_name": name, "category": "Game", "localized_tag_name": "Game A"}

    assets = [{"assetid": str(i), "classid": c, "instanceid": "0"} for i, c in enumerate(["1", "2", "3", "4"], 1)]
    descriptions = {
        "1_0": {"tags": [tag("item_class_2"), tag("cardborder_0")], "name": "Card 1"},
        "2_0": {"tags": [tag("item_class_2"), tag("cardborder_1")], "name": "Card 2"},
        "3_0": {"tags": [tag("item_class_2"), tag("cardborder_0")], "name": "Card 3"},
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

    assert error is None and cache["total_cards"] == 2
    assert diagnostics == {
        "items_count": 4,
        "descriptions_count": 4,
        "card_candidates_count": 3,
        "normal_cards_count": 2,
        "total_cards": 2,
    }
    assert "secret-cookie" not in repr(diagnostics)
    assert len(saved) == 1 and saved[0]["total_cards"] == 2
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


def test_foreign_saved_session_is_not_reused_for_selected_account():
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
        },
    )
    account = {"asf_bot": "acc_a", "session_file": "acc_a.json", "steam_id": STEAM_A}

    cookie, error = get_steam_session(account=account)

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
    games = {"Game": {f"c{i}": ["a%d" % i] for i in range(5)}}
    return {"updated_at": time.time(), "games": games, "steam_account": {"account_id": account_id, "steam_id": steam_id}}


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

    def transport(url, assets, label):
        # SAFE CHECKPOINT: the attempt exists and nothing has been sent yet.
        checkpoint.append({
            "url": url, "assets": list(assets), "label": label,
            "status": record["status"], "attempt": record.get("delivery_attempt_id"),
            "partner": record.get("steam_partner_id"), "offer": record.get("steam_trade_offer_id"),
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
        offer_transport=transport, message_id=buyer_message["id"],
    )

    assert len(checkpoint) == 1
    point = checkpoint[0]
    assert point["status"] == "sending" and point["attempt"]
    assert point["partner"] == "222" and point["offer"] is None
    assert point["assets"] == ["1001", "1002"] and point["label"] == "FunPay-ABC123"
    assert result_record is record and record["delivery_buyer_name"] == "buyer1"
    # The stub reported an unknown outcome, so the order fails closed (no second send).
    assert result == "delivery_uncertain"


def test_funpay_polling_happy_path_reaches_transport_checkpoint():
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
                return FakeResponse(payload=history)
            raise AssertionError(f"unexpected FunPay request: {url}")

    data = {"orders": {}}
    saved_config, sent = [], []
    checkpoint = []

    def reserve(record, ledger):
        record["reservation"] = {"asset_ids": ["1001", "1002"]}
        record["status"] = "reserved"
        return True, "ok"

    def transport(url, assets, label):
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
    watcher()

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

    def transport(trade_url, assets, label):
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
        offer_transport=transport, message_id=11,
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

    def transport(trade_url, assets, label):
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


def _fp_status_text(unresolved):
    import contextlib

    sent = []

    def list_unresolved(_ledger):
        if isinstance(unresolved, Exception):
            raise unresolved
        return unresolved

    fn = _function_from_bot(
        "check_fp_status",
        {
            "load_json": lambda path, default=None: {"admin_id": 1} if path == "db" else {"golden_key": "k"},
            "DB_FILE": "db",
            "FP_CONFIG_FILE": "cfg",
            "fp_state": {"online": True, "user_id": 7, "last_ping": "-", "last_raise": "-", "error": None},
            "is_autostart_enabled": lambda: False,
            "funpay_orders_lock": contextlib.nullcontext(),
            "load_funpay_orders": lambda: {},
            "list_unresolved_deliveries": list_unresolved,
            "FunPayOrderLedgerError": FunPayOrderLedgerError,
            "DeliveryReconciliationError": DeliveryReconciliationError,
            "logging": logging,
            "build_admin_keyboard": lambda: None,
            "bot": _bot_stub(lambda *a, **k: sent.append(a)),
        },
    )
    fn(SimpleNamespace(chat=SimpleNamespace(id=1)))
    return sent[0][1]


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


def _fp_cmd(message_text, config, called):
    import contextlib

    saved, sent = [], []
    fn = _function_from_bot(
        "set_fp_key",
        {
            "load_json": lambda path, default=None: {"admin_id": 1} if path == "db" else config,
            "DB_FILE": "db",
            "FP_CONFIG_FILE": "cfg",
            "SHARED_DATA_LOCK": contextlib.nullcontext(),
            "save_json": lambda *a: saved.append(a),
            "check_fp_status": lambda m: called.append(m),
            "bot": _bot_stub(lambda *a, **k: sent.append(a)),
            "funpay_ping_and_raise": lambda **k: pytest.fail("must not ping"),
            "build_admin_keyboard": lambda: None,
            "fp_state": {},
        },
    )
    message = SimpleNamespace(
        text=message_text,
        chat=SimpleNamespace(id=1),
        from_user=SimpleNamespace(id=1),
    )
    fn(message)
    return saved, sent


@pytest.mark.parametrize("arg", ["status", "STATUS", "статус"])
def test_fp_status_argument_never_overwrites_golden_key(arg):
    config = {"golden_key": "a" * 32}
    called = []
    saved, _sent = _fp_cmd(f"/fp {arg}", config, called)
    assert len(called) == 1
    assert not saved
    assert config["golden_key"] == "a" * 32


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
    assert "Ошибка связи с FunPay" in error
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
            "get_fp_session": lambda: (Session(), {}, None),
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


def test_fp_key_with_whitespace_is_rejected_without_saving():
    config = {"golden_key": "a" * 32}
    called = []
    saved, sent = _fp_cmd("/fp not a key", config, called)
    assert not saved
    assert not called
    assert config["golden_key"] == "a" * 32
    assert "не изменён" in sent[0][1]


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
    assert "ВКЛЮЧЕНА" in on
    assert "ВЫКЛЮЧЕНА" in off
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
    "message_id, expected",
    [(100, "stale_input"), (150, "stale_input"), (151, "recipient_mismatch"), (None, "recipient_mismatch")],
)
def test_trade_url_sent_before_payment_is_not_bound_to_new_order(message_id, expected):
    import contextlib

    record = {
        "key": "k2", "node_id": "77", "status": "awaiting_input", "buyer": "Buyer",
        "buyer_id": "5", "steam_partner_id": "111", "funpay_order_number": "NEW",
        "payment_message_id": 150, "reservation": {"asset_ids": ["1001"]},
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

    transport = Mock(return_value=("failed", "stubbed failure", None))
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
