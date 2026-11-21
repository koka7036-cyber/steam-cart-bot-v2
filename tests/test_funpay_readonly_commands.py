import ast
import html
import json
from pathlib import Path
import re
import time
from unittest.mock import Mock

import pytest
import requests


ROOT = Path(__file__).resolve().parents[1]


def read_project_file(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8-sig")


def _handler_block(source: str, decorator: str, next_marker: str) -> str:
    start = source.index(decorator)
    end = source.index(next_marker, start)
    return source[start:end]


def test_fp_commands_are_read_only_and_key_setting_is_separate():
    source = read_project_file("bot.py")

    fp_handler = _handler_block(
        source,
        '@bot.message_handler(commands=["fp"])',
        '@bot.message_handler(commands=["fp_status"])',
    )
    assert "funpay_status_cmd" in fp_handler
    assert "_send_funpay_readonly_status(message)" in fp_handler
    assert "save_json(" not in fp_handler
    assert 'golden_key"] =' not in fp_handler
    assert "force_raise=True" not in fp_handler

    fp_status_handler = _handler_block(
        source,
        '@bot.message_handler(commands=["fp_status"])',
        '@bot.message_handler(commands=["fp_set_key"])',
    )
    assert "_send_funpay_readonly_status(message)" in fp_status_handler
    assert "save_json(" not in fp_status_handler

    key_handler = _handler_block(
        source,
        '@bot.message_handler(commands=["fp_set_key"])',
        "def build_funpay_dashboard_text():",
    )
    assert 'config["golden_key"] = key' in key_handler
    assert "save_json(FP_CONFIG_FILE, config)" in key_handler
    assert "funpay_ping_and_raise(raise_lots=False)" in key_handler
    assert "force_raise=True" not in key_handler


def test_readonly_funpay_ping_skips_raise_and_config_timestamp_mutations():
    source = read_project_file("bot.py")
    start = source.index("def funpay_ping_and_raise(force_raise=False, raise_lots=True):")
    end = source.index("def send_funpay_chat_message(", start)
    function = source[start:end]

    assert "if not raise_lots:" in function
    readonly_index = function.index("if not raise_lots:")
    raise_timestamp_index = function.index("cfg[\"last_raise_attempt_ts\"]")
    assert readonly_index < raise_timestamp_index
    assert 'return True, "Подключение FunPay подтверждено."' in function


def test_funpay_status_documented_commands_do_not_trigger_lot_raise():
    source = read_project_file("bot.py")
    assert '@bot.message_handler(commands=["fp"])' in source
    assert '@bot.message_handler(commands=["fp_status"])' in source
    assert '@bot.message_handler(commands=["fp_set_key"])' in source
    assert "Для установки/замены Golden Key используй `/fp_set_key`." in source


@pytest.mark.parametrize("failure", ("timeout", "http_error", "invalid_json", None))
def test_readonly_ping_reports_current_connection_without_writing_config(failure):
    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_ping_and_raise"
    )
    response = Mock()
    response.text = '<div data-app-data="{&quot;userId&quot;: 123}"></div>'
    session = Mock(cookies={})
    session.get.return_value = response
    if failure == "timeout":
        session.get.side_effect = requests.Timeout("test timeout")
    elif failure == "http_error":
        response.raise_for_status.side_effect = requests.HTTPError("test HTTP 503")
    elif failure == "invalid_json":
        response.text = '<div data-app-data="{broken"></div>'
    config = {"golden_key": "test-key", "last_raise_ts": 1}
    save = Mock()
    namespace = {
        "get_fp_session": lambda: (session, config, None),
        "fp_state": {"online": True, "error": None},
        "re": re, "json": json, "html": html, "time": time,
        "save_json": save,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    ok, detail = namespace["funpay_ping_and_raise"](raise_lots=False)

    assert ok is (failure is None)
    assert namespace["fp_state"]["online"] is (failure is None)
    if failure:
        assert detail == namespace["fp_state"]["error"]
        assert detail
    else:
        assert namespace["fp_state"]["user_id"] == 123
        assert namespace["fp_state"]["error"] is None
    session.post.assert_not_called()
    save.assert_not_called()
    assert config == {"golden_key": "test-key", "last_raise_ts": 1}


@pytest.mark.parametrize("handler", ("_send_funpay_readonly_status", "check_fp_status"))
def test_readonly_status_preserves_error_text_without_telegram_markup(handler):
    from types import SimpleNamespace
    from xml.etree import ElementTree

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == handler
    )
    function.decorator_list = []
    diagnostic = "ReadTimeout: upstream_node[503] <retry> & `details"
    send = Mock()
    ping = Mock(return_value=(False, diagnostic))
    config = {"golden_key": "test-key"}
    save = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else config,
        "funpay_ping_and_raise": ping,
        "fp_state": {
            "online": False, "error": diagnostic, "user_id": 123,
            "last_ping": "12:00", "last_raise": "not confirmed",
        },
        "bot": SimpleNamespace(send_message=send),
        "build_admin_keyboard": lambda: None,
        "is_autostart_enabled": lambda: False,
        "funpay_monitor_status_text": lambda: "Worker: STOPPED\nМониторинг: не работает",
        "save_json": save,
        "html": html,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace[handler](
        SimpleNamespace(chat=SimpleNamespace(id=7), from_user=SimpleNamespace(id=7)),
    )

    send.assert_called_once()
    assert send.call_args.kwargs["parse_mode"] == "HTML"
    rendered = ElementTree.fromstring(f"<message>{send.call_args.args[1]}</message>")
    assert diagnostic in "".join(rendered.itertext())
    assert all(node.tag in {"message", "b", "code"} for node in rendered.iter())
    assert "test-key" not in send.call_args.args[1]
    if handler == "_send_funpay_readonly_status":
        ping.assert_called_once_with(raise_lots=False)
    else:
        ping.assert_not_called()
    save.assert_not_called()
    assert config == {"golden_key": "test-key"}


@pytest.mark.parametrize("handler,text", [
    ("funpay_status_cmd", "/fp"),
    ("funpay_status_cmd", "/fp status"),
    ("funpay_status_alias_cmd", "/fp_status"),
    ("check_fp_status", ""),
    ("build_funpay_dashboard_text", ""),
])
def test_status_distinguishes_online_api_from_stopped_worker(handler, text):
    import threading
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    names = {
        "funpay_monitor_status_text", "_send_funpay_readonly_status",
        "funpay_status_cmd", "funpay_status_alias_cmd", "check_fp_status",
        "build_funpay_dashboard_text",
    }
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    for function in functions:
        function.decorator_list = []
    send, save, ping = Mock(), Mock(), Mock(return_value=(True, "ok"))
    config = {"golden_key": "synthetic"}
    namespace = {
        "DB_FILE": "db", "FP_CONFIG_FILE": "cfg", "CACHE_FILE": "cache",
        "load_json": lambda path, default: {"admin_id": 7} if path == "db" else (config if path == "cfg" else {}),
        "funpay_ping_and_raise": ping, "save_json": save,
        "fp_state": {"online": True, "error": None, "user_id": 123, "last_ping": "12:00", "last_raise": "—"},
        "funpay_worker_state": {
            "status": "STOPPED", "error": None, "last_poll": "2026-01-01 12:00:00",
            "last_poll_monotonic": 99, "last_poll_ok": True,
        },
        "funpay_worker_thread": None, "time": SimpleNamespace(monotonic=lambda: 100),
        "get_funpay_delivery_policy": lambda: {}, "funpay_orders_lock": threading.Lock(),
        "load_funpay_orders": lambda: {"orders": {}},
        "bot": SimpleNamespace(send_message=send), "build_admin_keyboard": lambda: None,
        "is_autostart_enabled": lambda: False, "html": html,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
    if handler == "build_funpay_dashboard_text":
        result = namespace[handler]()
    else:
        message = SimpleNamespace(chat=SimpleNamespace(id=7), from_user=SimpleNamespace(id=7), text=text)
        namespace[handler](message)
        result = send.call_args.args[1]
    assert "API FunPay:" in result
    assert "🟢" in result
    assert "Worker: STOPPED" in result
    assert "Мониторинг: не работает" in result
    assert "Последний успешный опрос чатов: 2026-01-01 12:00:00" in result
    assert "ОНЛАЙН АКТИВЕН" not in result
    save.assert_not_called()
    if handler in {"funpay_status_cmd", "funpay_status_alias_cmd"}:
        ping.assert_called_once_with(raise_lots=False)
    else:
        ping.assert_not_called()
    assert config == {"golden_key": "synthetic"}


def test_monitoring_freshness_requires_alive_worker_and_successful_recent_poll():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "funpay_monitor_status_text")
    state = {
        "status": "RUNNING", "error": None, "last_poll": "2026-01-01 12:00:00",
        "last_poll_monotonic": 100, "last_poll_ok": True,
    }
    thread = Mock()
    thread.is_alive.return_value = True
    namespace = {"funpay_worker_state": state, "funpay_worker_thread": thread, "time": SimpleNamespace(monotonic=lambda: 200)}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    status = namespace["funpay_monitor_status_text"]

    assert "недавний опрос; полнота обработки не подтверждена" in status()
    state["last_poll_ok"] = False
    assert "не подтверждён" in status()
    state["last_poll_ok"] = True
    namespace["time"].monotonic = lambda: 220
    assert "недавний опрос" in status()
    namespace["time"].monotonic = lambda: 221
    assert "опрос устарел" in status()
    thread.is_alive.return_value = False
    assert "Worker: STOPPED" in status()
    assert "Мониторинг: не работает" in status()
    state.update(status="ERROR", error="восстановление: ValueError")
    assert "Worker: ERROR" in status()
    assert "Ошибка worker: восстановление: ValueError" in status()


@pytest.mark.parametrize("outcome", ("success", "missing_admin", "chat_failure", "history_failure", "unauthenticated", "invalid_app_data"))
def test_chat_poll_timestamp_only_records_complete_success(outcome):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "funpay_check_unread_chats")
    authenticated_page = '<div data-app-data="{&quot;userId&quot;: 123}"></div>'
    response = Mock(text=authenticated_page)
    session = Mock(cookies={})
    session.get.return_value = response
    if outcome == "chat_failure":
        session.get.side_effect = requests.Timeout("synthetic")
    elif outcome == "history_failure":
        response.text += '<a href="https://funpay.com/chat/?node=12" class="unread">'
        session.get.side_effect = [response, requests.Timeout("synthetic")]
    elif outcome == "unauthenticated":
        response.text = "<html>login</html>"
    elif outcome == "invalid_app_data":
        response.text = '<div data-app-data="{broken"></div>'
    state = {"last_poll": "previous", "last_poll_monotonic": 10, "last_poll_ok": True}
    config = {"seen_msgs": {}, "seen_input_events": {}}
    namespace = {
        "funpay_worker_state": state, "DB_FILE": "db", "FP_CONFIG_FILE": "cfg",
        "load_json": lambda path, default: {"admin_id": None if outcome == "missing_admin" else 7},
        "get_fp_session": lambda: (session, config, None), "save_json": Mock(),
        "logging": SimpleNamespace(exception=Mock(), warning=Mock()),
        "time": SimpleNamespace(strftime=lambda fmt: "2026-01-01 12:00:00", monotonic=lambda: 100),
        "message_signature": lambda *args: "synthetic", "re": re, "html": html, "json": json,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["funpay_check_unread_chats"]()

    if outcome == "success":
        assert state == {"last_poll": "2026-01-01 12:00:00", "last_poll_monotonic": 100, "last_poll_ok": True}
        namespace["logging"].exception.assert_not_called()
        namespace["logging"].warning.assert_not_called()
    else:
        assert state == {"last_poll": "previous", "last_poll_monotonic": 10, "last_poll_ok": False}
    if outcome == "history_failure":
        assert session.get.call_count == 2
        namespace["logging"].warning.assert_called_once()
    session.post.assert_not_called()
    namespace["save_json"].assert_not_called()


@pytest.mark.parametrize("handler", ("get_fp_session", "show_funpay_key_status"))
def test_missing_funpay_key_guidance_uses_explicit_setup_command(handler):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == handler
    )
    function.decorator_list = []
    send = Mock()
    session = Mock()
    save = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else {},
        "bot": SimpleNamespace(send_message=send),
        "requests": SimpleNamespace(Session=session),
        "build_admin_keyboard": lambda: None,
        "save_json": save,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    if handler == "get_fp_session":
        result_session, config, guidance = namespace[handler]()
        assert result_session is config is None
    else:
        namespace[handler](
            SimpleNamespace(chat=SimpleNamespace(id=7), from_user=SimpleNamespace(id=7)),
        )
        send.assert_called_once()
        guidance = send.call_args.args[1]

    assert "/fp_set_key" in guidance
    assert "/fp " not in guidance
    session.assert_not_called()
    save.assert_not_called()
