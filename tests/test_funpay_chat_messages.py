import ast
import html
import json
import logging
from pathlib import Path
import re
from unittest.mock import Mock

import pytest
import requests


@pytest.mark.parametrize("http_error", (False, True))
def test_chat_message_requires_successful_page_before_posting(http_error):
    from funpay_orders import message_signature

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "send_funpay_chat_message"
    )
    page = Mock()
    page.text = '<div data-app-data="{&quot;userId&quot;: 123, &quot;csrf-token&quot;: &quot;test-csrf&quot;}"></div>'
    if http_error:
        page.raise_for_status.side_effect = requests.HTTPError("test HTTP 503")
    session = Mock()
    session.get.return_value = page
    session.post.return_value.json.return_value = {"response": {"error": 0}}
    config = {"golden_key": "test-key", "seen_msgs": {}}
    save = Mock()

    def update_config(mutator):
        mutator(config)
        save("config.json", config)
        return config

    namespace = {
        "get_fp_session": lambda: (session, config, None),
        "re": re, "json": json, "html": html, "logging": logging,
        "message_signature": message_signature,
        "save_json": save, "update_funpay_config": update_config,
        "FP_CONFIG_FILE": "config.json",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    ok, detail = namespace["send_funpay_chat_message"]("node-1", "Support message")

    assert ok is not http_error
    if http_error:
        assert "HTTPError" in detail
        assert "test HTTP 503" not in detail
        session.post.assert_not_called()
        save.assert_not_called()
        assert config == {"golden_key": "test-key", "seen_msgs": {}}
    else:
        session.post.assert_called_once()
        save.assert_called_once_with("config.json", config)
        stored_signature = config["seen_msgs"]["node-1"]
        assert stored_signature.startswith("sha256:")
        assert "Support message" not in stored_signature
        assert "Support message" not in repr(config)


def test_chat_message_does_not_echo_upstream_error_payload():
    function = next(
        node for node in ast.parse((Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")).body
        if isinstance(node, ast.FunctionDef) and node.name == "send_funpay_chat_message"
    )
    session = Mock()
    session.get.return_value.text = '<div data-app-data="{&quot;userId&quot;: 123, &quot;csrf-token&quot;: &quot;test-csrf&quot;}"></div>'
    session.post.return_value.json.return_value = {
        "response": {"error": "GOLDEN_SECRET csrf private buyer text"},
    }
    save = Mock()
    config = {"golden_key": "test-key", "seen_msgs": {}}

    def update_config(mutator):
        mutator(config)
        save("config.json", config)
        return config

    namespace = {
        "get_fp_session": lambda: (session, config, None),
        "re": re, "json": json, "html": html, "logging": logging,
        "save_json": save, "update_funpay_config": update_config,
        "FP_CONFIG_FILE": "config.json",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    ok, detail = namespace["send_funpay_chat_message"]("node-1", "Support message")

    assert not ok
    assert "GOLDEN_SECRET" not in detail
    assert "private buyer text" not in detail
    assert "не подтвердил отправку" in detail
    save.assert_not_called()


def test_unread_chat_poll_fails_closed_on_non_object_database():
    from types import SimpleNamespace

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_check_unread_chats"
    )
    get_session = Mock()
    namespace = {
        "DB_FILE": "db.json",
        "load_json": Mock(return_value=[]),
        "get_fp_session": get_session,
        "bot": SimpleNamespace(send_message=Mock()),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["funpay_check_unread_chats"]()

    get_session.assert_not_called()


@pytest.mark.parametrize(
    "config",
    (
        {"golden_key": "synthetic", "seen_msgs": []},
        {"golden_key": "synthetic", "seen_input_events": {"123": None}},
    ),
)
def test_unread_chat_poll_skips_invalid_tracking_state_before_network(config):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_check_unread_chats"
    )
    session = Mock()
    get_session = Mock(return_value=(session, config, None))
    save = Mock()
    namespace = {
        "DB_FILE": "db.json",
        "load_json": lambda *_args: {"admin_id": 7},
        "get_fp_session": get_session,
        "save_json": save,
        "FP_CONFIG_FILE": "config.json",
        "logging": logging,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["funpay_check_unread_chats"]()

    get_session.assert_called_once()
    session.get.assert_not_called()
    session.post.assert_not_called()
    save.assert_not_called()


def test_funpay_attachment_network_diagnostic_uses_exception_type_only():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_check_unread_chats"
    )
    handlers = [
        node for node in ast.walk(function)
        if isinstance(node, ast.ExceptHandler)
        and ast.unparse(node.type) == "requests.RequestException"
        and node.name == "exc"
    ]

    assert handlers
    attachment_handler = next(
        node for node in handlers
        if "FunPay text attachment failed for chat" in ast.unparse(node)
    )
    source_fragment = ast.unparse(attachment_handler)
    assert "type(exc).__name__" in source_fragment
    assert "str(exc)" not in source_fragment


def test_funpay_attachment_value_error_is_redacted_and_bounded():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_check_unread_chats"
    )
    handlers = [
        node for node in ast.walk(function)
        if isinstance(node, ast.ExceptHandler)
        and ast.unparse(node.type) == "ValueError"
        and node.name == "exc"
    ]

    attachment_handler = next(
        node for node in handlers
        if "Не удалось безопасно прочитать текстовый файл" in ast.unparse(node)
    )
    source_fragment = ast.unparse(attachment_handler)
    assert "redact_text(str(exc))[:180]" in source_fragment
