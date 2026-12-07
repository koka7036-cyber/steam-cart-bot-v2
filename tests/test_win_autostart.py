from pathlib import Path

import pytest


BOT_SOURCE = Path(__file__).resolve().parents[1] / "bot.py"


def test_windows_auto_start_uses_scheduled_task_helper_not_registry_toggle():
    source = BOT_SOURCE.read_text(encoding="utf-8")
    section = source.split("# --- МОДУЛЬ 1: АВТОЗАПУСК WINDOWS ---", 1)[1].split(
        "# --- МОДУЛЬ 2:", 1
    )[0]

    assert 'AUTOSTART_TASK_NAME = "CardBot - AutoStart"' in section
    assert "AUTOSTART_PS_SCRIPT_PATH" in section and "toggle_autostart_task.ps1" in section
    assert "Get-ScheduledTask" in section
    assert "winreg.DeleteValue" not in section
    assert "toggle_autostart()" in section


def test_autostart_installer_requires_opt_in_and_disables_tasks_by_default():
    installer = Path(__file__).resolve().parents[1] / "install_autostart.ps1"
    source = installer.read_text(encoding="utf-8-sig")

    default_start = source.index("if (-not $Enable)")
    default_end = source.index("return", default_start)
    default_branch = source[default_start:default_end]
    enable_branch = source[default_end:]

    assert "[switch]$Enable" in source
    assert enable_branch.count("Register-ScheduledTask") == 2
    assert "foreach ($name in @($taskName, $watchdogTaskName))" in default_branch
    assert "Disable-ScheduledTask -TaskName $name" in default_branch
    assert "Remove-LegacyAutostartValue" in default_branch
    assert "Register-ScheduledTask" not in default_branch


def test_autostart_command_checks_admin_chat_and_user_identity():
    source = BOT_SOURCE.read_text(encoding="utf-8")
    handler = source.split('def handle_toggle_autostart(message):', 1)[1].split(
        '@bot.message_handler(commands=["fp"])', 1
    )[0]

    assert 'message.chat.id != db.get("admin_id")' in handler
    assert 'message.from_user.id != db.get("admin_id")' in handler


def test_task_helper_removes_only_legacy_autostart_registry_value():
    helper = Path(__file__).resolve().parents[1] / "toggle_autostart_task.ps1"
    source = helper.read_text(encoding="utf-8")

    assert "Software\\Microsoft\\Windows\\CurrentVersion\\Run" in source
    assert "CardBotFarmAutostart" in source
    assert "DeleteValue" in source
    assert "DeleteSubKey" not in source
    assert "Register-ScheduledTask" in source
    assert "Disable-ScheduledTask" in source


def test_status_recognizes_legacy_registry_autostart_when_task_is_missing():
    source = BOT_SOURCE.read_text(encoding="utf-8")
    section = source.split("# --- МОДУЛЬ 1: АВТОЗАПУСК WINDOWS ---", 1)[1].split(
        "# --- МОДУЛЬ 2:", 1
    )[0]

    assert "CardBotFarmAutostart" in section
    assert "CurrentVersion\\\\Run" in section


def test_task_helper_turns_off_legacy_autostart_before_creating_new_task():
    helper = Path(__file__).resolve().parents[1] / "toggle_autostart_task.ps1"
    source = helper.read_text(encoding="utf-8")

    assert "$legacyEnabled" in source
    assert "$null -eq $existing -and $legacyEnabled" in source


def test_funpay_status_handler_checks_chat_and_user_identity():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index('def check_fp_status(message):')
    end = source.index('@bot.', start)
    handler = source[start:end]
    assert 'message.chat.id != db.get("admin_id")' in handler
    assert 'message.from_user.id != db.get("admin_id")' in handler


def test_funpay_reply_callback_checks_sender_identity():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index('def callback_fp_reply(call):')
    end = source.index('@bot.', start)
    handler = source[start:end]
    assert 'call.message.chat.id != db.get("admin_id")' in handler
    assert 'call.from_user.id != db.get("admin_id")' in handler


def test_sensitive_admin_message_handlers_check_sender_identity():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    for name in ("show_funpay_dashboard", "handle_refresh_cache", "handle_show_cache"):
        start = source.index(f"def {name}(")
        end = source.index("@bot.", start)
        handler = source[start:end]
        assert 'message.from_user.id != db.get("admin_id")' in handler


def test_funpay_order_admin_commands_check_sender_identity():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    for name in ("reset_voucher_cmd", "funpay_orders_cmd", "funpay_release_cmd"):
        start = source.index(f"def {name}(")
        end = source.index("@bot.", start)
        handler = source[start:end]
        assert 'message.from_user.id != db.get("admin_id")' in handler


def test_admin_navigation_requires_private_chat_and_sender_identity():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("# Admin navigation is handled here")
    end = source.index("        if text ==", start)
    block = source[start:end]
    assert 'message.chat.type == "private"' in block
    assert 'message.from_user.id == db.get("admin_id")' in block


def test_general_admin_routes_require_private_admin_identity():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("# Route admin actions only from the private chat")
    end = source.index("    # 2. Поиск пин-кода", start)
    block = source[start:end]
    assert 'message.chat.type == "private"' in block
    assert 'message.from_user.id == db.get("admin_id")' in block
    assert 'and admin_private' in block


def test_legacy_admin_handlers_require_private_chat_and_safe_sender_presence():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    for name in (
        "funpay_cold_start_cmd", "funpay_orders_cmd", "funpay_offer_resolve_cmd",
        "handle_toggle_autostart", "show_funpay_key_status",
        "_send_funpay_readonly_status", "статус_asf_cmd", "set_fp_key",
        "toggle_funpay_auto_delivery", "toggle_funpay_link_input",
    ):
        start = source.index(f"def {name}(")
        end = source.find("@bot.", start)
        handler = source[start:] if end < 0 else source[start:end]
        assert 'message.chat.type != "private"' in handler
        assert "not message.from_user" in handler


def test_start_does_not_bootstrap_admin_from_group_chat():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("def start_cmd(message):")
    end = source.index("@bot.", start)
    handler = source[start:end]
    assert 'message.chat.type == "private"' in handler
    assert "message.from_user" in handler


@pytest.mark.parametrize(
    "configured_admin,chat_id,user_id,chat_type,expected_admin,expected_saves",
    [
        ("123", 123, 123, "private", 123, 1),
        ("123", 456, 456, "private", None, 0),
        ("123", 123, 456, "private", None, 0),
        ("123", 123, 123, "group", None, 0),
        ("", 123, 123, "private", None, 0),
        ("１２３", 123, 123, "private", None, 0),
        ("9" * 5000, 123, 123, "private", None, 0),
        ("0", 0, 0, "private", None, 0),
    ],
)
def test_start_bootstraps_only_configured_private_admin(
    configured_admin, chat_id, user_id, chat_type, expected_admin, expected_saves,
):
    import ast
    from types import SimpleNamespace

    tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "start_cmd"
    )
    function.decorator_list = []
    db = {"admin_id": None, "vouchers": {}}
    saves = []
    messages = []
    fake_os = SimpleNamespace(getenv=lambda key, default="": configured_admin if key == "TG_ADMIN_ID" else default)
    namespace = {
        "os": fake_os,
        "DB_FILE": "vouchers.json",
        "load_json": lambda _path, _default: db,
        "load_json_for_update": lambda _path, _default: db,
        "save_json": lambda path, value: saves.append((path, value.copy())),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "bot": SimpleNamespace(send_message=lambda *args, **kwargs: messages.append((args, kwargs))),
        "BOT_USERNAME": "test_bot",
        "build_admin_keyboard": lambda: "admin-keyboard",
        "build_customer_keyboard": lambda: "customer-keyboard",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["start_cmd"](SimpleNamespace(
        chat=SimpleNamespace(id=chat_id, type=chat_type),
        from_user=SimpleNamespace(id=user_id),
    ))

    assert db["admin_id"] == expected_admin
    assert len(saves) == expected_saves
    if expected_admin is None:
        assert messages[0][1]["reply_markup"] == "customer-keyboard"
    else:
        assert messages[0][1]["reply_markup"] == "admin-keyboard"


def test_start_admin_bootstrap_reloads_shared_voucher_state_under_delivery_lock():
    import ast
    from copy import deepcopy
    from types import SimpleNamespace

    tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "start_cmd"
    )
    function.decorator_list = []
    lock_state = {"held": False}

    class DeliveryLock:
        def __enter__(self):
            assert not lock_state["held"]
            lock_state["held"] = True

        def __exit__(self, *_args):
            lock_state["held"] = False

    initial = {"admin_id": None, "vouchers": {}}
    latest = {"admin_id": None, "vouchers": {
        "PIN": {"delivery_state": "sending", "reserved_asset_ids": ["asset-1"]}
    }}
    snapshots = iter((initial, latest))
    reads = []
    writes = []
    messages = []

    def load_json(path, _default):
        reads.append((path, lock_state["held"]))
        return deepcopy(next(snapshots))

    def save_json(path, data):
        writes.append((path, deepcopy(data), lock_state["held"]))

    namespace = {
        "os": SimpleNamespace(getenv=lambda key, default="": "123" if key == "TG_ADMIN_ID" else default),
        "DB_FILE": "vouchers.json",
        "load_json": load_json,
        "load_json_for_update": load_json,
        "save_json": save_json,
        "delivery_lock": DeliveryLock(),
        "bot": SimpleNamespace(send_message=lambda *args, **kwargs: messages.append((args, kwargs))),
        "BOT_USERNAME": "test_bot",
        "build_admin_keyboard": lambda: "admin-keyboard",
        "build_customer_keyboard": lambda: "customer-keyboard",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["start_cmd"](SimpleNamespace(
        chat=SimpleNamespace(id=123, type="private"),
        from_user=SimpleNamespace(id=123),
    ))

    assert reads == [("vouchers.json", False), ("vouchers.json", True)]
    assert writes[0][0] == "vouchers.json"
    assert writes[0][2] is True
    assert writes[0][1]["admin_id"] == 123
    assert writes[0][1]["vouchers"]["PIN"]["delivery_state"] == "sending"
    assert writes[0][1]["vouchers"]["PIN"]["reserved_asset_ids"] == ["asset-1"]


@pytest.mark.parametrize("invalid_state", ("corrupt", "invalid_structure", "non_object"))
def test_start_admin_bootstrap_refuses_invalid_voucher_store_without_save(invalid_state):
    import ast
    from types import SimpleNamespace
    from unittest.mock import Mock

    tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "start_cmd"
    )
    function.decorator_list = []
    send_message = Mock()
    save_json = Mock()
    if invalid_state == "corrupt":
        load_for_update = lambda *_args: (_ for _ in ()).throw(ValueError("damaged JSON"))
    elif invalid_state == "non_object":
        load_for_update = Mock()
    else:
        load_for_update = lambda *_args: {"admin_id": None, "vouchers": []}
    namespace = {
        "os": SimpleNamespace(getenv=lambda key, default="": "123" if key == "TG_ADMIN_ID" else default),
        "DB_FILE": "vouchers.json",
        "load_json": lambda _path, default: [] if invalid_state == "non_object" else default,
        "load_json_for_update": load_for_update,
        "save_json": save_json,
        "delivery_lock": __import__("contextlib").nullcontext(),
        "bot": SimpleNamespace(send_message=send_message),
        "BOT_USERNAME": "test_bot",
        "build_admin_keyboard": lambda: "admin-keyboard",
        "build_customer_keyboard": lambda: "customer-keyboard",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["start_cmd"](SimpleNamespace(
        chat=SimpleNamespace(id=123, type="private"),
        from_user=SimpleNamespace(id=123),
    ))

    save_json.assert_not_called()
    send_message.assert_called_once()
    assert "данные не перезаписаны" in send_message.call_args.args[1]
    if invalid_state == "non_object":
        load_for_update.assert_not_called()


def test_launcher_never_starts_or_searches_for_asf_automatically():
    launcher = Path(__file__).resolve().parents[1] / "start.bat"
    source = launcher.read_text(encoding="utf-8")
    assert 'start "ArchiSteamFarm"' not in source
    assert "ArchiSteamFarm.exe" not in source
    assert "CARD_BOT_ASF_DIR" not in source


def test_scheduled_task_auto_restart_is_bounded():
    source = (Path(__file__).resolve().parents[1] / "install_autostart.ps1").read_text(encoding="utf-8")
    assert "-RestartCount 3" in source
    assert "-RestartCount 999" not in source


def test_bot_runner_mutex_gates_start_and_is_released_in_finally():
    runner = Path(__file__).resolve().parents[1] / "run_bot.ps1"
    source = runner.read_text(encoding="utf-8")

    mutex_index = source.index("System.Threading.Mutex")
    acquire_index = source.index("$mutex.WaitOne(0)")
    required_environment_index = source.index("$requiredNames =")
    bot_launch_index = source.index("& py -3")
    duplicate_branch_index = source.index("Bot already running; duplicate launch skipped.")
    finally_index = source.index("finally {")

    assert mutex_index < acquire_index < required_environment_index < bot_launch_index
    assert "$held = $true" in source[source.index("catch [System.Threading.AbandonedMutexException]"):required_environment_index]
    assert "$mutex.ReleaseMutex()" in source[finally_index:]
    assert "$mutex.Dispose()" in source[finally_index:]
    assert duplicate_branch_index > acquire_index
