import ast
from contextlib import contextmanager, nullcontext
import html
import json
from pathlib import Path
import re
import time
from unittest.mock import Mock

import pytest
import requests
from services.funpay_order_service import панель_funpay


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
    assert '"golden_key": key' in key_handler
    assert "update_funpay_config(" in key_handler
    assert "funpay_ping_and_raise(raise_lots=False)" in key_handler
    assert "force_raise=True" not in key_handler
    assert key_handler.index("bot.delete_message") < key_handler.index("update_funpay_config(")


def _isolated_fp_key_handler():
    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "set_fp_key"
    )
    function.decorator_list = []
    return function


def _apply_test_funpay_update(loader, mutator, save):
    config = loader("config.json", {})
    if isinstance(config, Exception):
        raise config
    if not isinstance(config, dict) or (
        "golden_key" in config and not isinstance(config["golden_key"], str)
    ):
        raise ValueError("malformed synthetic FunPay config")
    mutator(config)
    save("config.json", config)
    return config


def test_fp_set_key_deletes_command_before_persisting_secret():
    from types import SimpleNamespace

    events = []
    config = {"other_setting": "preserve"}
    secret = "SYNTHETIC_FUNPAY_KEY"
    send = Mock(side_effect=lambda *_args, **_kwargs: events.append("notify"))
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else config,
        "load_json_for_update": lambda _path, _default: config,
        "update_funpay_config": lambda mutator: (mutator(config), events.append("save"), config)[-1],
        "save_json": lambda *_args: pytest.fail("handler must use serialized config updater"),
        "funpay_ping_and_raise": lambda **_kwargs: (events.append("ping") or (True, "ok")),
        "fp_state": {"user_id": 7},
        "build_admin_keyboard": lambda: None,
        "logging": Mock(),
        "bot": SimpleNamespace(
            delete_message=lambda *_args: events.append("delete"),
            send_message=send,
        ),
    }
    exec(compile(ast.Module(body=[_isolated_fp_key_handler()], type_ignores=[]), "bot.py", "exec"), namespace)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=7, type="private"), from_user=SimpleNamespace(id=7),
        message_id=55, text=f"/fp_set_key {secret}",
    )

    namespace["set_fp_key"](message)

    assert events[:3] == ["delete", "save", "notify"]
    assert events.index("delete") < events.index("save") < events.index("ping")
    assert config["golden_key"] == secret
    assert secret not in " ".join(call.args[1] for call in send.call_args_list)


def test_fp_set_key_does_not_persist_if_command_message_cannot_be_deleted():
    from types import SimpleNamespace

    config = {"other_setting": "preserve"}
    secret = "SYNTHETIC_FUNPAY_KEY"
    send = Mock()
    save = Mock()
    ping = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else config,
        "save_json": save,
        "update_funpay_config": lambda _mutator: pytest.fail("deleted command must not update config"),
        "funpay_ping_and_raise": ping,
        "logging": Mock(),
        "bot": SimpleNamespace(
            delete_message=Mock(side_effect=RuntimeError("synthetic deletion failure")),
            send_message=send,
        ),
    }
    exec(compile(ast.Module(body=[_isolated_fp_key_handler()], type_ignores=[]), "bot.py", "exec"), namespace)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=7, type="private"), from_user=SimpleNamespace(id=7),
        message_id=55, text=f"/fp_set_key {secret}",
    )

    namespace["set_fp_key"](message)

    save.assert_not_called()
    ping.assert_not_called()
    assert "golden_key" not in config
    assert send.call_count == 1
    assert secret not in send.call_args.args[1]
    assert secret not in str(namespace["logging"].mock_calls)


@pytest.mark.parametrize(
    "malformed_config",
    (
        ValueError("synthetic malformed config"),
        [],
        {"golden_key": []},
    ),
)
def test_fp_set_key_refuses_to_overwrite_malformed_config(malformed_config):
    from copy import deepcopy
    from types import SimpleNamespace

    secret = "SYNTHETIC_FUNPAY_KEY"
    if isinstance(malformed_config, Exception):
        original = malformed_config

        def load_config(_path, _default):
            raise original
    else:
        original = deepcopy(malformed_config)
        load_config = lambda _path, _default: malformed_config
    save = Mock()
    ping = Mock()
    send = Mock()
    delete = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else {},
        "load_json_for_update": load_config,
        "save_json": save,
        "update_funpay_config": lambda mutator: _apply_test_funpay_update(load_config, mutator, save),
        "funpay_ping_and_raise": ping,
        "logging": Mock(),
        "bot": SimpleNamespace(delete_message=delete, send_message=send),
    }
    exec(compile(ast.Module(body=[_isolated_fp_key_handler()], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["set_fp_key"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
            message_id=55,
            text=f"/fp_set_key {secret}",
        )
    )

    delete.assert_called_once_with(7, 55)
    save.assert_not_called()
    ping.assert_not_called()
    send.assert_called_once()
    assert "не изменены" in send.call_args.args[1].casefold()
    assert secret not in send.call_args.args[1]
    if not isinstance(malformed_config, Exception):
        assert malformed_config == original


def test_fp_set_key_redacts_connection_error_before_telegram_notification():
    from types import SimpleNamespace
    from log_redaction import redact_text, register_secret

    secret = "synthetic-funpay-ping-secret"
    register_secret("test_fp_set_key_ping", secret)
    send = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else {"golden_key": "test-key"},
        "load_json_for_update": lambda _path, _default: {"golden_key": "test-key"},
        "save_json": Mock(),
        "update_funpay_config": lambda mutator: (mutator({"golden_key": "test-key"}), namespace["save_json"]("config.json", {"golden_key": "test-key"})),
        "funpay_ping_and_raise": lambda **_kwargs: (False, f"upstream error {secret}"),
        "fp_state": {"user_id": 7},
        "build_admin_keyboard": lambda: None,
        "logging": Mock(),
        "redact_text": redact_text,
        "bot": SimpleNamespace(delete_message=Mock(), send_message=send),
    }
    exec(compile(ast.Module(body=[_isolated_fp_key_handler()], type_ignores=[]), "bot.py", "exec"), namespace)
    try:
        namespace["set_fp_key"](
            SimpleNamespace(
                chat=SimpleNamespace(id=7, type="private"),
                from_user=SimpleNamespace(id=7),
                message_id=55,
                text="/fp_set_key test-key",
            )
        )
    finally:
        register_secret("test_fp_set_key_ping", "")

    assert send.call_count == 2
    status_text = send.call_args_list[-1].args[1]
    assert secret not in status_text
    assert "[REDACTED]" in status_text


@pytest.mark.parametrize("configured_value", [None, "true", 1, False])
def test_funpay_delivery_policy_defaults_off_for_missing_or_non_boolean_setting(configured_value):
    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_funpay_delivery_policy"
    )
    function.decorator_list = []
    config = {} if configured_value is None else {"auto_delivery_funpay": configured_value}
    loaded = []
    namespace = {
        "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, default: loaded.append(path) or config,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    policy = namespace["get_funpay_delivery_policy"]()

    assert policy["auto_delivery"] is False
    assert policy["input_mode"] == "chat_only"
    assert loaded == ["config.json"]
    assert config == ({} if configured_value is None else {"auto_delivery_funpay": configured_value})


def test_funpay_delivery_policy_only_reports_explicit_boolean_true():
    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_funpay_delivery_policy"
    )
    function.decorator_list = []
    namespace = {
        "FP_CONFIG_FILE": "config.json",
        "load_json": lambda _path, _default: {"auto_delivery_funpay": True},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    assert namespace["get_funpay_delivery_policy"]()["auto_delivery"] is True


@pytest.mark.parametrize("config", ([], "invalid", None))
def test_funpay_delivery_policy_fails_closed_for_non_object_config(config):
    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_funpay_delivery_policy"
    )
    namespace = {
        "FP_CONFIG_FILE": "config.json",
        "load_json": lambda *_args: config,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    policy = namespace["get_funpay_delivery_policy"]()

    assert policy == {
        "input_mode": "chat_only",
        "allow_chat_trade_url": False,
        "auto_delivery": False,
    }


@pytest.mark.parametrize(
    "config",
    (
        {"golden_key": "test-key", "last_raise_ts": -1},
        {"golden_key": "test-key", "last_raise_attempt_ts": "not-a-time"},
        {"golden_key": "test-key", "last_raise_ts": "NaN"},
        {"golden_key": "test-key", "last_raise_attempt_ts": "Infinity"},
        {"golden_key": "test-key", "last_raise_ts": True},
    ),
)
def test_invalid_raise_timestamps_stop_before_profile_request(config):
    from copy import deepcopy
    import math

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_ping_and_raise"
    )
    response = Mock()
    response.text = '<div data-app-data="{&quot;userId&quot;: 123}"></div>'
    session = Mock(cookies={})
    session.get.return_value = response
    config_before = deepcopy(config)
    update = Mock()
    state = {"online": False, "error": None}
    namespace = {
        "get_fp_session": lambda: (session, config, None),
        "update_funpay_config": update,
        "fp_state": state,
        "re": re, "json": json, "html": html, "time": time, "math": math,
        "logging": Mock(),
        "requests": requests,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    ok, detail = namespace["funpay_ping_and_raise"](force_raise=True)

    assert not ok
    assert "timestamps" in detail
    assert session.get.call_args_list == [(("https://funpay.com/",), {"timeout": 15})]
    session.post.assert_not_called()
    update.assert_not_called()
    assert config == config_before

def test_readonly_funpay_ping_skips_raise_and_config_timestamp_mutations():
    source = read_project_file("bot.py")
    start = source.index("def funpay_ping_and_raise(force_raise=False, raise_lots=True):")
    end = source.index("def send_funpay_chat_message(", start)
    function = source[start:end]

    assert "if not raise_lots:" in function
    readonly_index = function.index("if not raise_lots:")
    raise_timestamp_index = function.index('"last_raise_attempt_ts": attempt_time')
    assert readonly_index < raise_timestamp_index
    assert 'return True, "Подключение FunPay подтверждено."' in function


def test_funpay_status_documented_commands_do_not_trigger_lot_raise():
    source = read_project_file("bot.py")
    assert '@bot.message_handler(commands=["fp"])' in source
    assert '@bot.message_handler(commands=["fp_status"])' in source
    assert '@bot.message_handler(commands=["fp_set_key"])' in source
    assert "Для установки/замены Golden Key используй `/fp_set_key`." in source


@pytest.mark.parametrize("text", ("/fp", "/fp status", "/fp@ShopBot", "/fp@ShopBot status"))
def test_funpay_status_accepts_telegram_addressed_command_forms(text):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_status_cmd"
    )
    function.decorator_list = []
    send = Mock()
    readonly = Mock()
    namespace = {
        "bot": SimpleNamespace(send_message=send),
        "_send_funpay_readonly_status": readonly,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    message = SimpleNamespace(text=text, chat=SimpleNamespace(id=1))

    namespace["funpay_status_cmd"](message)

    readonly.assert_called_once_with(message)
    send.assert_not_called()


@pytest.mark.parametrize("text", ("/fp garbage", "/fp@ShopBot garbage", "/fp status extra"))
def test_funpay_status_rejects_unsupported_arguments_without_ping(text):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_status_cmd"
    )
    function.decorator_list = []
    send = Mock()
    readonly = Mock()
    namespace = {
        "bot": SimpleNamespace(send_message=send),
        "_send_funpay_readonly_status": readonly,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["funpay_status_cmd"](
        SimpleNamespace(text=text, chat=SimpleNamespace(id=1)),
    )

    send.assert_called_once()
    readonly.assert_not_called()


@pytest.mark.parametrize("corrupt_cache", (False, True))
@pytest.mark.parametrize("corrupt_voucher_state", (False, True))
@pytest.mark.parametrize("cache_age_seconds", (60, 7 * 3600, None))
def test_funpay_dashboard_counts_only_unreserved_available_sets(
    corrupt_cache, corrupt_voucher_state, cache_age_seconds,
):
    import contextlib
    from funpay_orders import filter_reserved_assets

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_funpay_dashboard_text"
    )
    function.decorator_list = []
    game_cards = {f"Card {index}": [str(index)] for index in range(1, 6)}
    if corrupt_cache:
        game_cards["Duplicate"] = ["1"]
    cache = {"games": {"Game": game_cards}, "total_cards": 5}
    if cache_age_seconds is not None:
        cache["updated_at"] = time.time() - cache_age_seconds
    ledger = {"orders": {"sold": {
        "status": "completed",
        "reservation": None,
        "consumed_asset_ids": ["1"],
    }}, "consumed_asset_ids": []}

    def count_available_sets(cache_data):
        cards = cache_data["games"]["Game"]
        ids = [asset_id for card_ids in cards.values() for asset_id in card_ids]
        if len(ids) != len(set(ids)):
            raise ValueError("corrupt cache")
        return min((len(ids) for ids in cards.values()), default=0), []

    def load_voucher_state(*_args, **_kwargs):
        if corrupt_voucher_state:
            raise ValueError("synthetic duplicate voucher key")
        return {"vouchers": {}}

    namespace = {
        "get_funpay_delivery_policy": lambda: {"input_mode": "chat_only", "auto_delivery": False},
        "панель_funpay": панель_funpay,
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: ledger,
        "load_json": lambda path, _default=None: cache if path == "cache.json" else {"vouchers": {}},
        "load_json_for_update": load_voucher_state,
        "CACHE_FILE": "cache.json",
        "DB_FILE": "db.json",
        "apply_reserved_assets_to_cache": lambda value, orders=None, vouchers=None, consumed_asset_ids=None: filter_reserved_assets(
            value, orders, vouchers, consumed_asset_ids or (),
        ),
        "count_available_sets": count_available_sets,
        "inventory_cache_freshness_error": __import__("funpay_orders").inventory_cache_freshness_error,
        "fp_state": {"online": False, "error": "HTTPError synthetic-secret"},
        "_funpay_connection_is_fresh": lambda: False,
        "redact_text": lambda value: value.replace("synthetic-secret", "***REDACTED***"),
        "html": html,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    dashboard = namespace["build_funpay_dashboard_text"]()
    assert "***REDACTED***" in dashboard
    assert "synthetic-secret" not in dashboard

    if corrupt_cache or corrupt_voucher_state:
        assert "Доступно полных сетов в кэше: <b>неизвестно</b>" in dashboard
        assert "Свежесть кэша не подтверждена" in dashboard
    else:
        assert "Доступно полных сетов в кэше: <b>0</b>" in dashboard
        if cache_age_seconds is None:
            assert "нет достоверного времени обновления" in dashboard
        elif cache_age_seconds > 6 * 3600:
            assert "Кэш склада устарел" in dashboard
        else:
            assert "Свежесть кэша подтверждена" in dashboard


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
        session.get.side_effect = requests.Timeout("test timeout GoldenKey_SECRET")
    elif failure == "http_error":
        response.raise_for_status.side_effect = requests.HTTPError("test HTTP 503 GoldenKey_SECRET")
    elif failure == "invalid_json":
        response.text = '<div data-app-data="{broken"></div>'
    config = {"golden_key": "test-key", "last_raise_ts": 1}
    save = Mock()
    state = {
        "online": True, "error": None, "last_raise": "unchanged",
        "last_ping": "12:00:00", "last_ping_monotonic": 123.0,
    }
    namespace = {
        "get_fp_session": lambda: (session, config, None),
        "fp_state": state,
        "re": re, "json": json, "html": html, "time": time,
        "logging": Mock(),
        "save_json": save,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    ok, detail = namespace["funpay_ping_and_raise"](raise_lots=False)

    assert ok is (failure is None)
    assert namespace["fp_state"]["online"] is (failure is None)
    if failure:
        assert namespace["fp_state"]["last_ping_monotonic"] is None
        assert detail == namespace["fp_state"]["error"]
        assert detail
        assert "test HTTP 503" not in detail
        assert "test timeout" not in detail
        assert "GoldenKey_SECRET" not in detail
    else:
        assert namespace["fp_state"]["last_ping_monotonic"] is not None
        assert namespace["fp_state"]["user_id"] == 123
        assert namespace["fp_state"]["error"] is None
    session.post.assert_not_called()
    session.get.assert_called_once_with("https://funpay.com/", timeout=15)
    save.assert_not_called()
    assert config == {"golden_key": "test-key", "last_raise_ts": 1}
    assert state["last_raise"] == "unchanged"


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
    diagnostic = "ReadTimeout: synthetic-secret upstream_node[503] <retry> & `details"
    send = Mock()
    ping = Mock(return_value=(False, diagnostic))
    config = {"golden_key": "test-key"}
    save = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else config,
        "funpay_ping_and_raise": ping,
        "redact_text": lambda value: value.replace("synthetic-secret", "***REDACTED***"),
        "fp_state": {
            "online": False, "error": diagnostic, "user_id": 123,
            "last_ping": "12:00", "last_raise": "not confirmed",
        },
        "_funpay_connection_is_fresh": lambda: False,
        "bot": SimpleNamespace(send_message=send),
        "build_admin_keyboard": lambda: None,
        "is_autostart_enabled": lambda: False,
        "save_json": save,
        "html": html,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace[handler](
        SimpleNamespace(chat=SimpleNamespace(id=7, type="private"), from_user=SimpleNamespace(id=7)),
    )

    send.assert_called_once()
    assert send.call_args.kwargs["parse_mode"] == "HTML"
    rendered = ElementTree.fromstring(f"<message>{send.call_args.args[1]}</message>")
    assert "ReadTimeout:" in "".join(rendered.itertext())
    assert "***REDACTED***" in "".join(rendered.itertext())
    assert "synthetic-secret" not in send.call_args.args[1]
    assert all(node.tag in {"message", "b", "code"} for node in rendered.iter())
    assert "test-key" not in send.call_args.args[1]
    if handler == "_send_funpay_readonly_status":
        ping.assert_called_once_with(raise_lots=False)
    else:
        ping.assert_not_called()
    save.assert_not_called()
    assert config == {"golden_key": "test-key"}


@pytest.mark.parametrize("config", ([], {"golden_key": None}, {"golden_key": []}))
def test_legacy_funpay_status_handles_malformed_config_without_side_effects(config):
    from copy import deepcopy
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "check_fp_status"
    )
    function.decorator_list = []
    original_config = deepcopy(config)
    send = Mock()
    save = Mock()
    ping = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else config,
        "_funpay_connection_is_fresh": lambda: False,
        "is_autostart_enabled": lambda: False,
        "fp_state": {"user_id": 7, "last_ping": "неизвестно", "last_raise": "неизвестно"},
        "funpay_ping_and_raise": ping,
        "build_admin_keyboard": lambda: None,
        "bot": SimpleNamespace(send_message=send),
        "save_json": save,
        "html": html,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["check_fp_status"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
        )
    )

    send.assert_called_once()
    assert "конфигурац" in send.call_args.args[1].casefold()
    assert "не измен" in send.call_args.args[1].casefold()
    ping.assert_not_called()
    save.assert_not_called()
    assert config == original_config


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
            SimpleNamespace(chat=SimpleNamespace(id=7, type="private"), from_user=SimpleNamespace(id=7)),
        )
        send.assert_called_once()
        guidance = send.call_args.args[1]

    assert "/fp_set_key" in guidance
    assert "/fp " not in guidance
    session.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("config_data", ([], {"golden_key": []}))
def test_funpay_session_refuses_malformed_config_without_network_or_write(config_data):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_fp_session"
    )
    session = Mock()
    save = Mock()
    namespace = {
        "FP_CONFIG_FILE": "config.json",
        "load_json": lambda *_args: config_data,
        "requests": SimpleNamespace(Session=session),
        "save_json": save,
        "fp_state": {},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    client, config, error = namespace["get_fp_session"]()

    assert client is None
    assert config is None
    assert error
    session.assert_not_called()
    save.assert_not_called()


def test_funpay_worker_pauses_on_malformed_config_without_repeated_errors():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_background_worker"
    )
    function.decorator_list = []
    sends = {"count": 0}

    class StopWorker(Exception):
        pass

    def sleep(_seconds):
        sends["count"] += 1
        if sends["count"] == 2:
            raise StopWorker

    log_error = Mock()
    ping = Mock()
    chat_poll = Mock()
    logging_mock = Mock()
    namespace = {
        "migrate_funpay_delivery_config": Mock(),
        "recover_interrupted_funpay_deliveries": Mock(),
        "_publish_funpay_core_outbox": Mock(),
        "_store_operation_gate": SimpleNamespace(operation=nullcontext),
        "_log_funpay_exception": log_error,
        "_check_low_stock_and_notify": Mock(),
        "FP_CONFIG_FILE": "config.json",
        "load_json": Mock(return_value=[]),
        "funpay_ping_and_raise": ping,
        "funpay_check_unread_chats": chat_poll,
        "logging": logging_mock,
        "time": SimpleNamespace(monotonic=iter((1.0, 2.0)).__next__, time=lambda: 10.0, sleep=sleep),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    with pytest.raises(StopWorker):
        namespace["funpay_background_worker"]()

    assert log_error.call_count == 0
    logging_mock.warning.assert_called_once()
    ping.assert_not_called()
    chat_poll.assert_not_called()


@pytest.mark.parametrize(
    ("ping_result", "expected_chat_poll_count"),
    (((False, "connection unavailable"), 0), ((True, "connected"), 1)),
)
def test_funpay_worker_polls_chats_only_after_successful_connection_check(
    ping_result, expected_chat_poll_count,
):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_background_worker"
    )
    function.decorator_list = []

    class StopWorker(Exception):
        pass

    active = False

    @contextmanager
    def operation():
        nonlocal active
        active = True
        try:
            yield
        finally:
            active = False

    def check_connection(**_kwargs):
        assert not active
        return ping_result

    def check_operation():
        assert active

    ping = Mock(side_effect=check_connection)
    chat_poll = Mock(side_effect=check_operation)
    recover = Mock(side_effect=check_operation)
    publish = Mock(side_effect=check_operation)
    sleep = Mock(side_effect=StopWorker)
    namespace = {
        "migrate_funpay_delivery_config": Mock(),
        "recover_interrupted_funpay_deliveries": recover,
        "_publish_funpay_core_outbox": publish,
        "_store_operation_gate": SimpleNamespace(operation=operation),
        "_log_funpay_exception": Mock(),
        "_check_low_stock_and_notify": Mock(),
        "FP_CONFIG_FILE": "config.json",
        "load_json": Mock(return_value={"golden_key": "synthetic-test-key"}),
        "funpay_ping_and_raise": ping,
        "funpay_check_unread_chats": chat_poll,
        "logging": Mock(),
        "time": SimpleNamespace(monotonic=lambda: 1.0, time=lambda: 10_000.0, sleep=sleep),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    with pytest.raises(StopWorker):
        namespace["funpay_background_worker"]()

    ping.assert_called_once_with(force_raise=False)
    recover.assert_called_once_with()
    publish.assert_called_once_with()
    assert chat_poll.call_count == expected_chat_poll_count
    namespace["_log_funpay_exception"].assert_not_called()
    assert not active


def test_readonly_status_rejects_admin_identity_from_group_chat():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_send_funpay_readonly_status"
    )
    function.decorator_list = []
    send = Mock()
    ping = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda _path, _default: {"admin_id": 7},
        "funpay_ping_and_raise": ping,
        "fp_state": {},
        "bot": SimpleNamespace(send_message=send),
        "build_admin_keyboard": lambda: None,
        "html": html,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["_send_funpay_readonly_status"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="group"),
            from_user=SimpleNamespace(id=7),
        )
    )

    ping.assert_not_called()
    send.assert_not_called()


def test_readonly_status_rejects_non_object_database_before_ping():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_send_funpay_readonly_status"
    )
    function.decorator_list = []
    send = Mock()
    ping = Mock()
    namespace = {
        "DB_FILE": "db.json",
        "load_json": lambda *_args: [],
        "funpay_ping_and_raise": ping,
        "bot": SimpleNamespace(send_message=send),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["_send_funpay_readonly_status"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
        )
    )

    ping.assert_not_called()
    send.assert_not_called()


def test_readonly_status_reports_malformed_config_without_ping_or_key_change():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_send_funpay_readonly_status"
    )
    function.decorator_list = []
    send = Mock()
    ping = Mock(return_value=(False, "invalid config"))
    reads = []

    def load_json(path, default):
        reads.append(path)
        return {"admin_id": 7} if path == "db.json" else []

    namespace = {
        "DB_FILE": "db.json",
        "FP_CONFIG_FILE": "config.json",
        "load_json": load_json,
        "funpay_ping_and_raise": ping,
        "bot": SimpleNamespace(send_message=send),
        "build_admin_keyboard": lambda: None,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["_send_funpay_readonly_status"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
        )
    )

    ping.assert_not_called()
    assert reads == ["db.json", "config.json"]
    send.assert_called_once()


def test_funpay_key_status_rejects_non_object_database_without_reading_config():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "show_funpay_key_status"
    )
    function.decorator_list = []
    send = Mock()
    config_read = Mock(side_effect=AssertionError("must not read FunPay config"))
    namespace = {
        "DB_FILE": "db.json",
        "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: [] if path == "db.json" else config_read(path),
        "bot": SimpleNamespace(send_message=send),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["show_funpay_key_status"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
        )
    )

    config_read.assert_not_called()
    send.assert_not_called()


def test_funpay_key_status_rejects_malformed_config_without_claiming_key_state():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "show_funpay_key_status"
    )
    function.decorator_list = []
    send = Mock()
    namespace = {
        "DB_FILE": "db.json",
        "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else {"golden_key": []},
        "bot": SimpleNamespace(send_message=send),
        "build_admin_keyboard": lambda: "keyboard",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["show_funpay_key_status"](
        SimpleNamespace(
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
        )
    )

    send.assert_called_once()
    assert "не удалось проверить" in send.call_args.args[1].casefold()
    assert "Golden Key и настройки не изменены" in send.call_args.args[1]


@pytest.mark.parametrize(
    ("chat_type", "chat_id", "sender_id", "authorized"),
    [("group", 7, 7, False), ("private", 99, 7, False), ("private", 7, 99, False), ("private", 7, 7, True)],
)
def test_funpay_dashboard_command_requires_private_owner_context(chat_type, chat_id, sender_id, authorized):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "show_funpay_dashboard"
    )
    function.decorator_list = []
    send = Mock()
    build_text = Mock(return_value="dashboard")
    build_markup = Mock(return_value="markup")
    namespace = {
        "DB_FILE": "db.json",
        "load_json": lambda *_args: {"admin_id": 7},
        "load_json_for_update": lambda *_args: {"admin_id": 7, "vouchers": {}},
        "bot": SimpleNamespace(send_message=send),
        "build_funpay_dashboard_text": build_text,
        "build_funpay_dashboard_markup": build_markup,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["show_funpay_dashboard"](
        SimpleNamespace(
            chat=SimpleNamespace(id=chat_id, type=chat_type),
            from_user=SimpleNamespace(id=sender_id) if sender_id is not None else None,
        )
    )

    if authorized:
        send.assert_called_once_with(7, "dashboard", reply_markup="markup", parse_mode="HTML")
        build_text.assert_called_once_with()
        build_markup.assert_called_once_with()
    else:
        send.assert_not_called()
        build_text.assert_not_called()
        build_markup.assert_not_called()


def test_funpay_key_status_never_discloses_key_fragments_or_mutates_config():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "show_funpay_key_status"
    )
    function.decorator_list = []
    secret = "FUNPAY_GOLDEN_KEY_PRIVATE_MARKER"
    config = {"golden_key": secret, "other_setting": "preserve"}
    send = Mock()
    save = Mock()
    namespace = {
        "DB_FILE": "db.json", "FP_CONFIG_FILE": "config.json",
        "load_json": lambda path, _default: {"admin_id": 7} if path == "db.json" else config,
        "bot": SimpleNamespace(send_message=send),
        "build_admin_keyboard": lambda: None,
        "save_json": save,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["show_funpay_key_status"](
        SimpleNamespace(chat=SimpleNamespace(id=7, type="private"), from_user=SimpleNamespace(id=7)),
    )

    send.assert_called_once()
    assert secret not in send.call_args.args[1]
    assert "PRIVATE_MARKER" not in send.call_args.args[1]
    save.assert_not_called()
    assert config == {"golden_key": secret, "other_setting": "preserve"}


@pytest.mark.parametrize("chat_type,sender_id", [("group", 7), ("private", 8)])
def test_fpdiag_rejects_non_owner_or_non_private_context(chat_type, sender_id):
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_chat_diagnostic_cmd"
    )
    function.decorator_list = []
    send = Mock()
    get_session = Mock()
    namespace = {
        "DB_FILE": "db.json",
        "load_json": lambda *_args: {"admin_id": 7},
        "load_json_for_update": lambda *_args: {"admin_id": 7, "vouchers": {}},
        "bot": SimpleNamespace(send_message=send),
        "get_fp_session": get_session,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["funpay_chat_diagnostic_cmd"](
        SimpleNamespace(
            text="/fpdiag 123",
            chat=SimpleNamespace(id=7, type=chat_type),
            from_user=SimpleNamespace(id=sender_id),
        )
    )

    send.assert_not_called()
    get_session.assert_not_called()


def test_fpdiag_reports_exception_type_without_echoing_exception_or_network_side_effects():
    from types import SimpleNamespace

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_chat_diagnostic_cmd"
    )
    function.decorator_list = []
    secret = "synthetic-diagnostic-secret"
    session = Mock()
    session.get.side_effect = RuntimeError(secret)
    send = Mock()
    fp_state = {"online": False, "error": None}
    namespace = {
        "DB_FILE": "db.json",
        "load_json": lambda *_args: {"admin_id": 7},
        "bot": SimpleNamespace(send_message=send),
        "get_fp_session": Mock(return_value=(session, {}, None)),
        "fp_state": fp_state,
        "logging": Mock(),
        "re": re,
        "html": html,
        "json": json,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["funpay_chat_diagnostic_cmd"](
        SimpleNamespace(
            text="/fpdiag 123",
            chat=SimpleNamespace(id=7, type="private"),
            from_user=SimpleNamespace(id=7),
        )
    )

    assert send.call_count == 2
    final_text = send.call_args.args[1]
    assert "RuntimeError" in final_text
    assert secret not in final_text
    assert "Никаких изменений заказа, склада или Steam" in final_text
    session.get.assert_called_once_with("https://funpay.com/", timeout=15)
    assert fp_state == {"online": False, "error": None}
