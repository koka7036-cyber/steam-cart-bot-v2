"""Exercise registered handlers through the real Telegram SDK dispatcher."""
import ast
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import telebot
from telebot import types
from delivery_reconciliation import is_reconciliation_admin

ROOT = Path(__file__).resolve().parents[1]


def register(namespace, *names):
    source = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8-sig"))
    nodes = [n for n in source.body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(nodes) == len(names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), namespace)


def sdk_bot():
    bot = telebot.TeleBot("123456:TEST_ONLY_TOKEN", threaded=False)
    bot.send_message = Mock()
    bot.answer_callback_query = Mock()
    return bot


@pytest.mark.parametrize("command", ["/fp", "/fp status", "/fp_status"])
def test_registered_funpay_commands_reach_status_service(command):
    bot = sdk_bot()
    service = Mock()
    register({"bot": bot, "check_fp_status": service}, "funpay_status_command")
    message = types.Message.de_json({"message_id": 1, "date": 1,
        "chat": {"id": 11, "type": "private"},
        "from": {"id": 11, "is_bot": False, "first_name": "test"}, "text": command})
    bot.process_new_messages([message])
    service.assert_called_once_with(message)


@pytest.mark.parametrize("user,chat,kind,data,allowed", [
    (11, 11, "private", "fpreply_42", True),
    (11, 11, "private", "fpreply_42_buyer", True),
    (12, 11, "private", "fpreply_42", False),
    (11, 12, "private", "fpreply_42", False),
    (11, 11, "group", "fpreply_42", False),
    (12, 12, "private", "fpreply_42", False),
    (11, 11, "private", "fpreply_", False),
    (11, 11, "private", "fpreply_0", False),
    (11, 11, "private", "fpreply_42/path", False),
])
def test_reply_callback_dispatch_checks_owner_before_state_change(user, chat, kind, data, allowed):
    bot = sdk_bot()
    state = {}
    register({"bot": bot, "re": re, "DB_FILE": "unused",
        "read_funpay_status_json": lambda *_: {"admin_id": 11},
        "is_reconciliation_admin": is_reconciliation_admin,
        "active_reply_target": state}, "callback_fp_reply")
    callback = types.CallbackQuery.de_json({"id": "callback-test",
        "from": {"id": user, "is_bot": False, "first_name": "test"},
        "chat_instance": "test", "data": data,
        "message": {"message_id": 1, "date": 1,
            "chat": {"id": chat, "type": kind}, "text": "test"}})
    bot.process_new_callback_query([callback])
    bot.answer_callback_query.assert_called_once()
    if allowed:
        assert state == {11: "42"}
        bot.send_message.assert_called_once()
    else:
        assert state == {}
        bot.send_message.assert_not_called()
        assert bot.answer_callback_query.call_args.kwargs["show_alert"] is True


@pytest.mark.parametrize("user,chat,kind,admin_view", [
    (11, 11, "private", True), (12, 12, "private", False),
    (12, 11, "private", False), (11, 11, "group", False),
])
def test_start_dispatch_separates_owner_and_customer(user, chat, kind, admin_view):
    from contextlib import nullcontext
    bot = sdk_bot()
    save = Mock(side_effect=AssertionError("existing owner must not change"))
    register({"bot": bot, "delivery_lock": nullcontext(),
        "load_voucher_database": lambda: {"admin_id": 11, "vouchers": {}},
        "save_json": save, "build_admin_start_text": lambda: "OWNER_SCREEN",
        "build_admin_keyboard": lambda: None,
        "build_customer_keyboard": lambda: None}, "start_cmd")
    message = types.Message.de_json({"message_id": 1, "date": 1,
        "chat": {"id": chat, "type": kind},
        "from": {"id": user, "is_bot": False, "first_name": "test"}, "text": "/start"})
    bot.process_new_messages([message])
    bot.send_message.assert_called_once()
    assert (bot.send_message.call_args.args[1] == "OWNER_SCREEN") is admin_view
    save.assert_not_called()
