import ast
import logging
import re
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace


BOT_SOURCE = Path(__file__).resolve().parents[1] / "bot.py"


class _Bot:
    def __init__(self):
        self.messages = []

    def send_message(self, chat_id, text, **kwargs):
        self.messages.append((chat_id, text, kwargs))


def _isolated_start_handler(database, configured_admin_id):
    module = ast.parse(BOT_SOURCE.read_text(encoding="utf-8-sig"))
    handler = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "start_cmd"
    )
    handler.decorator_list = []
    bot = _Bot()
    writes = []
    monitor_starts = []
    namespace = {
        "delivery_lock": nullcontext(),
        "load_voucher_database": lambda: database,
        "save_json": lambda filename, data: writes.append((filename, data.copy())),
        "DB_FILE": "vouchers.json",
        "TG_ADMIN_ID": configured_admin_id,
        "BOT_USERNAME": "test-bot",
        "logging": logging,
        "re": re,
        "bot": bot,
        "build_admin_start_text": lambda: "admin start",
        "build_admin_keyboard": lambda: "admin-keyboard",
        "build_customer_keyboard": lambda: "customer-keyboard",
        "start_playerok_monitor": lambda: monitor_starts.append("started"),
    }
    exec(
        compile(ast.Module(body=[handler], type_ignores=[]), "bot.py", "exec"),
        namespace,
    )
    return namespace["start_cmd"], bot, writes, monitor_starts


def _message(*, user_id, chat_id=None, chat_type="private"):
    return SimpleNamespace(
        chat=SimpleNamespace(
            id=user_id if chat_id is None else chat_id,
            type=chat_type,
        ),
        from_user=SimpleNamespace(id=user_id),
    )


def test_unconfigured_first_start_does_not_grant_admin_to_arbitrary_user():
    database = {"admin_id": None, "vouchers": {}}
    handler, bot, writes, monitor_starts = _isolated_start_handler(database, "")

    handler(_message(user_id=101))

    assert database["admin_id"] is None
    assert writes == []
    assert monitor_starts == []
    assert bot.messages
    assert "TG_ADMIN_ID" in bot.messages[0][1]


def test_only_configured_owner_in_private_chat_can_initialize_admin():
    database = {"admin_id": None, "vouchers": {}}
    handler, bot, writes, monitor_starts = _isolated_start_handler(database, "202")

    handler(_message(user_id=101))
    handler(_message(user_id=202, chat_id=-100202, chat_type="group"))
    assert database["admin_id"] is None
    assert writes == []

    handler(_message(user_id=202))

    assert database["admin_id"] == 202
    assert len(writes) == 1
    assert monitor_starts == ["started"]
    assert bot.messages[-1][2]["reply_markup"] == "admin-keyboard"


def test_invalid_configured_admin_id_never_bootstraps_privileges():
    for configured_id in ("0", "-1", "owner", " 202 "):
        database = {"admin_id": None, "vouchers": {}}
        handler, _bot, writes, monitor_starts = _isolated_start_handler(database, configured_id)

        handler(_message(user_id=202))

        assert database["admin_id"] is None
        assert writes == []
        assert monitor_starts == []


def test_existing_admin_remains_available_only_in_private_chat():
    database = {"admin_id": 202, "vouchers": {}}
    handler, bot, _writes, monitor_starts = _isolated_start_handler(database, "")

    handler(_message(user_id=202, chat_id=-100202, chat_type="group"))
    assert bot.messages[-1][2]["reply_markup"] == "customer-keyboard"

    handler(_message(user_id=202))
    assert bot.messages[-1][2]["reply_markup"] == "admin-keyboard"
    assert monitor_starts == []
