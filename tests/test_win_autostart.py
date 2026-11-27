from pathlib import Path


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


def test_start_prefers_project_local_asf_before_cached_path():
    launcher = Path(__file__).resolve().parents[1] / "start.bat"
    source = launcher.read_text(encoding="utf-8")
    local_copy = source.index(r'ASF-win-x64 (1)\ArchiSteamFarm.exe')
    cached_copy = source.index(r'set /p ASF_EXE=<"%CACHE%"')
    assert local_copy < cached_copy
    assert r'if not defined ASF_EXE if exist "%CACHE%"' in source
