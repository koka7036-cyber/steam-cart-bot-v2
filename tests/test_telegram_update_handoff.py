from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def read_project_file(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8-sig")


def test_telegram_update_handoff_is_written_before_bot_exits():
    source = read_project_file("bot.py")
    assert 'UPDATE_REQUEST_PATH = os.path.join(BASE_DIR, ".bot_update_expected_sha.txt")' in source
    assert "os.replace(temp_request, UPDATE_REQUEST_PATH)" in source
    assert "update_restart_requested = True" in source
    assert "raise SystemExit(43 if update_restart_requested else 42)" in source

    callback_start = source.index(
        '@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("bot_update_"))'
    )
    callback_end = source.index("# --- МОДУЛЬ 2:", callback_start)
    callback = source[callback_start:callback_end]
    assert "pending_bot_update_by_chat.get(chat_id) != expected_sha" in callback
    assert "subprocess.Popen(" not in callback


@pytest.mark.parametrize("invalid_context", ("group", "missing_sender"))
def test_update_confirmation_callback_rejects_non_admin_context(invalid_context):
    import ast
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = read_project_file("bot.py")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "bot_update_callback"
    )
    function.decorator_list = []
    answer = Mock()
    namespace = {
        "load_json": lambda *_args, **_kwargs: {"admin_id": 42},
        "DB_FILE": "db.json",
        "bot": SimpleNamespace(answer_callback_query=answer),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    sender = None if invalid_context == "missing_sender" else SimpleNamespace(id=42)
    chat_type = "group" if invalid_context == "group" else "private"
    callback = SimpleNamespace(
        id="callback-id",
        data="bot_update_confirm:" + "a" * 40,
        from_user=sender,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=42, type=chat_type),
            message_id=1,
        ),
    )

    namespace["bot_update_callback"](callback)

    answer.assert_called_once_with("callback-id", "Недостаточно прав.")


def test_windows_controller_updates_only_after_python_exits_and_restarts():
    runner = read_project_file("run_bot.ps1")
    python_launch = runner.index("& py -3 (Join-Path $PSScriptRoot 'bot.py')")
    update_branch = runner.index("if ($exitCode -eq 43)")
    updater_call = runner.index("-File $updateScript -WaitForBot -ExpectedSha $expectedSha")
    assert python_launch < update_branch < updater_call
    assert "while ($exitCode -eq 42)" in runner
    assert "Remove-Item -LiteralPath $requestFile" in runner


def test_launcher_handoff_never_forces_updates_over_dirty_local_changes():
    updater = read_project_file("update_bot.ps1")
    runner = read_project_file("run_bot.ps1")
    launcher = read_project_file("start.bat")

    guard = updater.index("Assert-CardBotWorkingTreeSafe -Path $Root -Force:$Force -CheckOnly:$CheckOnly")
    credential_access = updater.index("$githubToken =")
    assert guard < credential_access

    runner_update = runner.index("-File $updateScript -WaitForBot -ExpectedSha $expectedSha")
    runner_update_line = runner[runner.rfind("& powershell.exe", 0, runner_update):runner.find("\n", runner_update)]
    assert "-Force" not in runner_update_line
    assert "if ($updateExitCode -ne 0)" in runner
    assert "Automatic restart is suppressed" in runner

    startup_guard = launcher.index('if exist "%~dp0.bot_update_recovery_required"')
    launcher_update = launcher.index('powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_bot.ps1"')
    launcher_warning = launcher.index("if errorlevel 1 (")
    current_version_fallback = launcher.index("continuing with the current installed version")
    assert startup_guard < launcher_update < launcher_warning < current_version_fallback
    assert "-Force" not in launcher[launcher_update:launcher_warning]


def test_updater_revalidates_expected_sha_and_has_a_check_only_mode():
    updater = read_project_file("update_bot.ps1")
    assert "if ($ExpectedSha -and $remoteSha -ne $ExpectedSha)" in updater
    assert "if ($CheckOnly)" in updater
    assert "UPDATE_AVAILABLE:" in updater
    assert "CURRENT:" in updater
    assert "GitHub returned an invalid commit SHA." in updater


def test_updater_checks_candidate_files_before_copy_and_preserves_rollback():
    updater = read_project_file("update_bot.ps1")
    assert "py -3 -m compileall -q $source.FullName" in updater
    assert "[System.Management.Automation.Language.Parser]::ParseFile" in updater
    assert "function Restore-CardBotFiles(" in updater
    assert "Write-CardBotRevisionMarker -Path $Marker -Revision $remoteSha" in updater
    assert "'steam_inventory.py'" in updater
    assert "$RequiredDeploymentFiles = @(" in updater
    assert "Restore-CardBotFiles -InstallRoot $Root" in updater
    assert "$suppressRestart = $true" in updater
    assert "if ($Restart -and -not $suppressRestart)" in updater
    assert "Rollback incomplete; automatic restart suppressed." in updater
    backup_call = updater.index("$preExisting = Backup-CardBotFiles")
    deployment_copy = updater.index("Copy-Item -LiteralPath (Join-Path $source.FullName $relative)")
    assert backup_call < deployment_copy
    assert "if ($sourceHash -ne $backupHash)" in updater
    assert "[IO.File]::Replace($temporary, $Path, $replacementBackup)" in updater
    assert "'steam_inventory.py'" in updater
    assert "foreach ($required in $RequiredDeploymentFiles)" in updater


def test_incomplete_rollback_marker_blocks_launcher_and_watchdog_restarts():
    updater = read_project_file("update_bot.ps1")
    runner = read_project_file("run_bot.ps1")
    watchdog = read_project_file("watchdog_runner.py")

    assert "$RecoveryMarker = Join-Path $Root '.bot_update_recovery_required'" in updater
    backup = updater.index("$preExisting = Backup-CardBotFiles")
    marker_create = updater.index("New-Item -ItemType File -LiteralPath $RecoveryMarker")
    deploy = updater.index("Copy-Item -LiteralPath (Join-Path $source.FullName $relative)")
    assert backup < marker_create < deploy
    assert "Restore-CardBotFiles -InstallRoot $Root -BackupRoot $Backup -Paths $available -PreExisting $preExisting" in updater
    rollback_complete_check = updater.index("if ($rollbackErrors.Count -gt 0)")
    rollback_marker_clear = updater.index("Remove-Item -LiteralPath $RecoveryMarker", rollback_complete_check)
    raise_original_update_failure = updater.index("throw $updateFailure", rollback_marker_clear)
    assert rollback_complete_check < rollback_marker_clear < raise_original_update_failure

    assert "if (Test-Path -LiteralPath $RecoveryMarker)" in updater
    startup_marker_check = runner.index("if (Test-Path -LiteralPath $recoveryMarker)")
    python_launch = runner.index("& py -3 (Join-Path $PSScriptRoot 'bot.py')")
    assert startup_marker_check < python_launch
    startup_guard_end = runner.index("} else {", startup_marker_check)
    startup_guard = runner[startup_marker_check:startup_guard_end]
    assert "$exitCode = 24" in startup_guard
    assert "& py -3" not in startup_guard
    update_call = runner.index("-File $updateScript -WaitForBot -ExpectedSha $expectedSha")
    post_update_marker_check = runner.index("if (Test-Path -LiteralPath $recoveryMarker)", update_call)
    post_update_guard_end = runner.index("} else {", post_update_marker_check)
    post_update_guard = runner[post_update_marker_check:post_update_guard_end]
    assert "$exitCode = 24" in post_update_guard
    assert "Start-Sleep" not in post_update_guard
    restart_loop = runner.index("while ($exitCode -eq 42)")
    assert update_call < post_update_marker_check < restart_loop

    assert "UPDATE_RECOVERY_MARKER = BASE_DIR / \".bot_update_recovery_required\"" in watchdog
    assert "args.recovery_marker.lstat()" in watchdog
    assert ".bot_update_recovery_required" in (ROOT / ".gitignore").read_text(encoding="utf-8-sig")
    verifier = read_project_file("scripts/verify_no_tracked_runtime_files.py")
    assert '".bot_update_recovery_required"' in verifier


def test_updater_serializes_deploy_and_backup_with_windows_mutex():
    updater = read_project_file("update_bot.ps1")

    mutex_create = updater.index(
        "New-Object System.Threading.Mutex($false, 'Local\\SteamCartBotV2Updater')"
    )
    mutex_acquire = updater.index("$UpdaterMutex.WaitOne(0)")
    recovery_gate = updater.index("if (Test-Path -LiteralPath $RecoveryMarker)")
    backup = updater.index("$preExisting = Backup-CardBotFiles")
    deploy = updater.index("Copy-Item -LiteralPath (Join-Path $source.FullName $relative)")
    mutex_release = updater.index("$UpdaterMutex.ReleaseMutex()")
    mutex_dispose = updater.index("$UpdaterMutex.Dispose()")

    assert mutex_create < mutex_acquire < recovery_gate < backup < deploy < mutex_release < mutex_dispose
    assert "$suppressRestart = $true" in updater[mutex_acquire:recovery_gate]
    assert "AbandonedMutexException" in updater


def test_new_github_token_is_saved_only_after_api_and_sha_validation():
    updater = read_project_file("update_bot.ps1")
    api_index = updater.index("Invoke-RestMethod -Uri $commitUrl")
    sha_index = updater.index("GitHub returned an invalid commit SHA.")
    save_index = updater.index(
        "[CardBot.CredentialManager]::Write($CredentialTarget, 'github-readonly', $githubToken)"
    )
    assert api_index < sha_index < save_index
    assert "SteamCardsBot-GitHubReadOnly" in updater


def test_autostart_embedded_helper_matches_utf8_bom_script_and_refreshes_stale_copy():
    bot_source = read_project_file("bot.py")
    helper_file = read_project_file("toggle_autostart_task.ps1")
    marker = '_AUTOSTART_HELPER_FALLBACK = r"""'
    start = bot_source.index(marker) + len(marker)
    end = bot_source.index('"""', start)
    embedded = bot_source[start:end].replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    deployed = helper_file.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")

    assert embedded == deployed
    assert 'encoding="utf-8-sig"' in bot_source
    assert "os.replace(temp_path, helper_path)" in bot_source
    assert "New-Object System.Text.UTF8Encoding($false)" in deployed


def test_update_check_lock_is_released_on_startup_and_worker_failures():
    source = read_project_file("bot.py")
    start = source.index("def _release_bot_update_lock()")
    end = source.index("@bot.callback_query_handler", start)
    update_block = source[start:end]
    assert "def _release_bot_update_lock()" in update_block
    assert "finally:\n        release_once()" in update_block
    assert "status = bot.send_message(" in update_block
    assert "worker.start()" in update_block
    assert "except Exception:\n        _release_bot_update_lock()" in update_block


def test_legacy_warehouse_button_label_routes_to_stock_menu():
    source = read_project_file("bot.py")
    assert '"📦 Склад": "stock"' in source


def test_funpay_watcher_uses_trusted_history_and_bounds_telegram_notice():
    source = read_project_file("bot.py")
    start = source.index("def funpay_check_unread_chats")
    end = source.index("def handle_funpay_order_selection", start)
    watcher = source[start:end]
    assert '"https://funpay.com/chat/history"' in watcher
    assert "parse_funpay_history_payload(" in watcher
    assert 'timeline["system_events"]' in watcher
    assert 'timeline["latest_buyer_message"]' in watcher
    assert 'message_id=latest_buyer_message.get("id")' in watcher
    assert "extract_paid_order_events(" not in watcher
    assert "extract_last_customer_message_fragment(" not in watcher
    assert "if not latest_buyer_message or (not full_text.strip() and not attachment_href and not has_file):" in watcher
    assert "_safe_funpay_buyer_text(full_text)" in watcher
    assert "download_text_attachment(" in watcher
    assert 'input_kind = "text_attachment"' in watcher
    assert "seen_input_events[node_id] = input_signature" in watcher
    assert "is_funpay_refund_notification(payment_text)" in watcher



def test_funpay_order_flow_supports_text_attachments_refunds_and_exact_admin_selection():
    source = read_project_file("bot.py")
    assert "def register_funpay_refund(" in source
    assert "restore_reservation_to_cache(reservation)" in source
    assert 'record["status"] = "refund_review"' in source
    assert "selected_order_key=selected_order_key" in source
    assert 'call.data.startswith("fporderselect:")' in source
    assert "pending_funpay_input_selections" in source
    assert "Вложение не распознано как текстовый файл FunPay" in source


def test_telegram_polling_uses_supported_sync_timeout_arguments():
    source = read_project_file("bot.py")
    polling_line = next(line for line in source.splitlines() if "bot.infinity_polling(" in line)
    assert "timeout=45" in polling_line
    assert "skip_pending=False" in polling_line
    assert "request_timeout" not in polling_line
    assert "apihelper.SESSION_TIME_TO_LIVE = 5 * 60" in source


def test_refunded_orders_are_not_recreated_from_later_payment_history():
    source = read_project_file("bot.py")
    start = source.index("def register_funpay_payment")
    end = source.index("def register_funpay_refund", start)
    payment = source[start:end]
    assert 'if order_number and str(order_number).upper() in refunds:' in payment
    assert 'return None, False' in payment


def test_funpay_watcher_uses_structured_history_and_numeric_author_filtering():
    source = read_project_file("bot.py")
    start = source.index("def funpay_check_unread_chats")
    end = source.index("def handle_funpay_order_selection", start)
    watcher = source[start:end]

    assert 'https://funpay.com/chat/history' in watcher
    assert "parse_funpay_history_payload(" in watcher
    assert 'timeline["system_events"]' in watcher
    assert 'timeline["latest_buyer_message"]' in watcher
    assert 'message_id=latest_buyer_message.get("id")' in watcher
    assert "extract_paid_order_events(" not in watcher
    assert "extract_last_customer_message_fragment(" not in watcher


def test_funpay_payment_events_are_only_accepted_from_structured_system_author():
    source = read_project_file("funpay_orders.py")
    parser_start = source.index("def parse_funpay_history_payload")
    parser_end = source.index("def extract_last_customer_message_fragment", parser_start)
    parser = source[parser_start:parser_end]

    assert "author_id == 0" in parser
    assert "author_id == buyer_id" in parser
    assert 'latest = messages[-1]' in parser
    assert 'latest_buyer = latest if latest and latest["is_buyer"] else None' in parser




def test_funpay_watcher_extracts_plain_text_or_anchor_href_trade_url():
    source = read_project_file("bot.py")
    start = source.index("def funpay_check_unread_chats")
    end = source.index("def handle_funpay_order_selection", start)
    watcher = source[start:end]
    assert "extract_steam_trade_url(full_text) or extract_steam_trade_url(last_message_html)" in watcher




def test_telegram_diagnostics_show_verified_installed_commit_marker():
    source = read_project_file("bot.py")
    assert 'UPDATE_COMMIT_MARKER = os.path.join(BASE_DIR, ".bot_update_commit.txt")' in source
    assert "def get_installed_revision():" in source
    assert 're.fullmatch(r"[0-9a-f]{40}", revision)' in source
    assert 'installed_revision = get_installed_revision()' in source
    assert 'revision_text = installed_revision[:12] if installed_revision else "не определена"' in source
    updater = read_project_file("update_bot.ps1")
    assert "$Marker = Join-Path $Root '.bot_update_commit.txt'" in updater



def test_funpay_chat_diagnostic_is_admin_only_and_read_only():
    source = read_project_file("bot.py")
    start = source.index('def funpay_chat_diagnostic_cmd(message):')
    end = source.index('@bot.message_handler(commands=["fporders"])', start)
    diagnostic = source[start:end]

    assert '@bot.message_handler(commands=["fpdiag"])' in source
    assert 'message.chat.type != "private"' in diagnostic
    assert "message.from_user.id != db.get('admin_id')" in diagnostic or "message.from_user.id != db.get(" in diagnostic
    assert 'https://funpay.com/chat/history' in diagnostic
    assert "summarize_funpay_chat_diagnostics(" in diagnostic
    assert "получатель_подтверждён_для_предпросмотра(" in diagnostic
    assert 'ссылка_проверена=bool(buyer_input.get("has_trade_url") and получатель_проверен)' in diagnostic
    assert "_count_available_sets_after_reservation_filter(" in diagnostic
    assert "apply_reserved_assets_to_cache(" not in diagnostic
    assert "send_trade_offer(" not in diagnostic
    assert "record_funpay_buyer_input(" not in diagnostic
    assert "register_funpay_payment(" not in diagnostic
    assert "register_funpay_refund(" not in diagnostic
    assert "reserve_funpay_order(" not in diagnostic
    assert "save_json(" not in diagnostic
    assert "PRIVATE_SECRET" not in diagnostic
    assert 'callback_data="fpdiag_help"' in source


def test_funpay_dashboard_explains_text_attachment_input_mode():
    panel_source = read_project_file("services/funpay_order_service.py")
    bot_source = read_project_file("bot.py")
    assert '"chat_only": "💬 Чат + 📎 текстовый файл"' in panel_source
    assert "небольшой .txt/.csv/.log" in bot_source



def test_interrupted_funpay_delivery_is_persisted_as_uncertain_before_watching():
    source = read_project_file("bot.py")
    recovery_start = source.index("def recover_interrupted_funpay_deliveries")
    recovery_end = source.index("def restore_reservation_to_cache", recovery_start)
    recovery = source[recovery_start:recovery_end]
    assert 'record.get("status") == "sending"' in recovery
    assert 'record["status"] = "delivery_uncertain"' in recovery
    assert "save_json(FP_ORDERS_FILE, data)" in recovery
    assert '"reservation"' not in recovery

    worker_start = source.index("def funpay_background_worker")
    worker_end = source.index("# --- МОДУЛЬ 3:", worker_start)
    worker = source[worker_start:worker_end]
    assert worker.index("recover_interrupted_funpay_deliveries()") < worker.index(
        "funpay_check_unread_chats()"
    )

    delivery_start = source.index("def record_funpay_buyer_input")
    delivery_end = source.index("MAX_FUNPAY_TEXT_ATTACHMENT_BYTES", delivery_start)
    delivery = source[delivery_start:delivery_end]
    assert 'if record.get("status") == "sending":' in delivery
    assert 'if record.get("status") == "delivery_uncertain":' in delivery
    sending_index = delivery.index('record["status"] = "sending"')
    persist_index = delivery.index("save_json(FP_ORDERS_FILE, data)", sending_index)
    request_index = delivery.index("send_trade_offer(", sending_index)
    assert sending_index < persist_index < request_index


def test_interrupted_funpay_delivery_recovery_preserves_reservation_and_persists_state():
    import ast
    import time

    source = read_project_file("bot.py")
    start = source.index("def recover_interrupted_funpay_deliveries")
    end = source.index("def restore_reservation_to_cache", start)
    function_source = source[start:end]
    tree = ast.parse(function_source)
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef))

    data = {
        "orders": {
            "fp-order-1": {
                "status": "sending",
                "reservation": {"asset_ids": ["asset-1"]},
                "expected_steam_partner_id": "123",
            },
            "fp-order-2": {
                "status": "offer_sent",
                "reservation": {"asset_ids": ["asset-2"]},
            },
        }
    }
    saved = []

    class FakeLock:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    def load_orders():
        return data

    def save_orders(filename, value):
        saved.append((filename, value))

    namespace = {
        "load_funpay_orders": load_orders,
        "load_json": lambda filename, default: default,
        "load_json_for_update": lambda filename, default: default,
        "save_json": save_orders,
        "funpay_orders_lock": FakeLock(),
        "delivery_lock": FakeLock(),
        "time": time,
        "FP_ORDERS_FILE": "funpay_orders.json",
        "DB_FILE": "vouchers.json",
        "bot": type("FakeBot", (), {"send_message": lambda *args, **kwargs: None})(),
        "log_funpay_audit": lambda *args, **kwargs: None,
    }
    exec(
        compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"),
        namespace,
    )

    namespace["recover_interrupted_funpay_deliveries"]()

    assert data["orders"]["fp-order-1"]["status"] == "delivery_uncertain"
    assert data["orders"]["fp-order-1"]["reservation"] == {"asset_ids": ["asset-1"]}
    assert data["orders"]["fp-order-1"]["expected_steam_partner_id"] == "123"
    assert data["orders"]["fp-order-2"]["status"] == "offer_sent"
    assert len(saved) == 1
    assert saved[0][0] == "funpay_orders.json"

    namespace["recover_interrupted_funpay_deliveries"]()

    assert data["orders"]["fp-order-1"]["status"] == "delivery_uncertain"
    assert data["orders"]["fp-order-1"]["reservation"] == {"asset_ids": ["asset-1"]}
    assert len(saved) == 1


@pytest.mark.parametrize("failed_path", ("orders.json", "db.json"))
def test_interrupted_delivery_recovery_reports_save_failure_without_exposing_pin(failed_path):
    import ast
    import logging
    import time
    from copy import deepcopy
    from pathlib import Path
    from unittest.mock import Mock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("def recover_interrupted_funpay_deliveries")
    end = source.index("def restore_reservation_to_cache", start)
    function = next(
        node for node in ast.parse(source[start:end]).body
        if isinstance(node, ast.FunctionDef)
    )
    order_key = "fp-order-synthetic"
    pin_code = "SET1-PRIVATE"
    persisted_orders = {"orders": {order_key: {
        "status": "sending",
        "reservation": {"asset_ids": ["123"]},
    }}}
    persisted_db = {"admin_id": 7, "vouchers": {
        pin_code: {"delivery_state": "sending", "reserved_asset_ids": ["456"]},
    }}
    writes = []
    audit = Mock()
    send_message = Mock()
    error_log = Mock()
    failed = False

    def save_json(path, data):
        nonlocal failed, persisted_orders, persisted_db
        writes.append(path)
        if path == failed_path and not failed:
            failed = True
            raise OSError("synthetic disk failure SECRET")
        if path == "orders.json":
            persisted_orders = deepcopy(data)
        else:
            persisted_db = deepcopy(data)

    namespace = {
        "load_funpay_orders": lambda: deepcopy(persisted_orders),
        "load_json": lambda path, _default: deepcopy(persisted_db) if path == "db.json" else _default,
        "load_json_for_update": lambda path, default: deepcopy(persisted_db) if path == "db.json" else default,
        "save_json": save_json,
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "time": time,
        "FP_ORDERS_FILE": "orders.json",
        "DB_FILE": "db.json",
        "bot": type("FakeBot", (), {"send_message": send_message})(),
        "log_funpay_audit": audit,
        "logging": type("FakeLogging", (), {"error": error_log})(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["recover_interrupted_funpay_deliveries"]()

    assert send_message.call_count == 1
    notification = send_message.call_args.args[1]
    assert pin_code not in notification
    assert "SECRET" not in notification
    assert "сохранение recovery не подтверждено" in notification.lower()
    assert "Повторная отправка заблокирована" in notification
    assert error_log.call_count == 1
    assert "SECRET" not in str(error_log.call_args)
    if failed_path == "orders.json":
        recovered_order = persisted_orders["orders"][order_key]
        assert recovered_order["status"] == "sending"
        assert recovered_order["reservation"] == {"asset_ids": ["123"]}
        assert persisted_db["vouchers"][pin_code]["delivery_state"] == "uncertain"
        assert persisted_db["vouchers"][pin_code]["reserved_asset_ids"] == ["456"]
        audit.assert_not_called()
        assert writes == ["orders.json", "db.json"]
    else:
        recovered_order = persisted_orders["orders"][order_key]
        assert recovered_order["status"] == "delivery_uncertain"
        assert recovered_order["reservation"] == {"asset_ids": ["123"]}
        assert persisted_db["vouchers"][pin_code]["delivery_state"] == "sending"
        assert persisted_db["vouchers"][pin_code]["reserved_asset_ids"] == ["456"]
        audit.assert_called_once_with(
            order_key, "recovery", "sending", "recover_interrupted_delivery", "delivery_uncertain",
        )
        assert writes == ["orders.json", "db.json"]


def test_bot_module_import_does_not_start_polling_or_telegram_network():
    source = read_project_file("bot.py")
    assert "BOT_USERNAME = os.getenv" in source
    assert "bot.get_me()" not in source
    assert "def run_bot():" in source
    assert source.rstrip().endswith('if __name__ == "__main__":\n    run_bot()')
    assert source.count("bot.infinity_polling(") == 1
    run_at = source.index("def run_bot():")
    polling_at = source.index("bot.infinity_polling(")
    guard_at = source.index('if __name__ == "__main__":')
    assert run_at < polling_at < guard_at


def test_windows_launcher_and_python_polling_each_hold_single_instance_guards():
    runner = read_project_file("run_bot.ps1")
    mutex_create = runner.index("New-Object System.Threading.Mutex($false, 'Local\\CardBotBotSingleInstance')")
    wait = runner.index("$held = $mutex.WaitOne(0)")
    launch = runner.index("& py -3 (Join-Path $PSScriptRoot 'bot.py')")
    duplicate_message = runner.index("Bot already running; duplicate launch skipped.")
    finalizer = runner.index("} finally {")
    release = runner.index("$mutex.ReleaseMutex()")
    assert mutex_create < wait < launch
    assert duplicate_message < finalizer < release
    assert "while ($exitCode -eq 42)" in runner
    assert "$mutex.Dispose()" in runner

    source = read_project_file("bot.py")
    run_start = source.index("def run_bot():")
    run_end = source.index('\n\nif __name__ == "__main__":', run_start)
    run_bot = source[run_start:run_end]
    initial_marker = run_bot.index("_update_recovery_marker_blocks_startup()")
    python_mutex = run_bot.index("acquire_python_instance_mutex()")
    deployment_mutex = run_bot.index("acquire_deployment_guard()")
    second_marker = run_bot.index("_update_recovery_marker_blocks_startup()", initial_marker + 1)
    assert initial_marker < python_mutex < deployment_mutex < second_marker < run_bot.index("bot.infinity_polling(")
    assert "if _instance_mutex is None:" in run_bot
    assert "kernel32.CloseHandle(_instance_mutex)" in run_bot
    assert "kernel32.ReleaseMutex(deployment_mutex)" in run_bot
    assert "return acquire_polling_instance(BASE_DIR)" in source
    process_guards = read_project_file("runtime/process_guards.py")
    assert 'return acquire_posix_file_lock("telegram-polling", project_dir)' in process_guards
    assert 'acquire_posix_file_lock("deployment", BASE_DIR, timeout_ms=timeout_ms)' in source
    assert "deployment_mutex.close()" in run_bot
    assert "_instance_mutex.close()" in run_bot

    updater = read_project_file("update_bot.ps1")
    deployment_acquire = updater.index("$DeploymentMutex = Enter-CardBotDeploymentMutex")
    backup = updater.index("$preExisting = Backup-CardBotFiles", deployment_acquire)
    copy = updater.index("Copy-Item -LiteralPath (Join-Path $source.FullName $relative)", backup)
    recovery_start = updater.index("New-Item -ItemType File -LiteralPath $RecoveryMarker", backup)
    release_before_restart = updater.index("Exit-CardBotDeploymentMutex", updater.index("Write-Output ('UPDATED:'"))
    restart = updater.index("if ($Restart)", release_before_restart)
    assert deployment_acquire < backup < recovery_start < copy < release_before_restart < restart
    assert "WaitOne(0)" in updater[updater.index("function Enter-CardBotDeploymentMutex"):deployment_acquire]
    assert "Exit-CardBotDeploymentMutex" in updater[updater.index("} catch {", copy):]


@pytest.mark.parametrize(
    ("lstat_result", "raises", "blocks"),
    [(object(), None, True), (None, FileNotFoundError, False), (None, PermissionError, True)],
)
def test_python_entrypoint_recovery_marker_gate_fails_closed(lstat_result, raises, blocks):
    import ast
    from unittest.mock import Mock

    source = read_project_file("bot.py")
    start = source.index("def _update_recovery_marker_blocks_startup")
    end = source.index("def run_bot():", start)
    function = next(
        node for node in ast.parse(source[start:end]).body
        if isinstance(node, ast.FunctionDef)
    )
    lstat = Mock(return_value=lstat_result)
    if raises:
        lstat.side_effect = raises
    namespace = {
        "os": type("FakeOS", (), {"lstat": staticmethod(lstat)}),
        "logging": Mock(),
        "UPDATE_RECOVERY_MARKER": ".bot_update_recovery_required",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    assert namespace["_update_recovery_marker_blocks_startup"]() is blocks
    lstat.assert_called_once_with(".bot_update_recovery_required")


def test_batch_launcher_blocks_before_updater_and_never_starts_asf_automatically():
    launcher = read_project_file("start.bat")
    marker_check = launcher.index('if exist "%~dp0.bot_update_recovery_required"')
    marker_exit = launcher.index("exit /b 24", marker_check)
    updater = launcher.index('powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_bot.ps1"')
    bot_runner = launcher.index('powershell.exe -NoProfile -NoExit -ExecutionPolicy Bypass -File "%~dp0run_bot.ps1"')
    assert marker_check < marker_exit < updater < bot_runner
    assert 'start "ArchiSteamFarm"' not in launcher
    assert "ArchiSteamFarm.exe" not in launcher

    autostart = read_project_file("install_autostart.ps1")
    toggle = read_project_file("toggle_autostart_task.ps1")
    assert "$startFile = Join-Path $botRoot 'start.bat'" in autostart
    assert "$startFile = Join-Path $PSScriptRoot 'start.bat'" in toggle
    assert "call \"' + $startFile + '\"" in autostart
    assert "call \"' + $startFile + '\"" in toggle

    watchdog = read_project_file("watchdog_runner.py")
    assert 'UPDATE_RECOVERY_MARKER = BASE_DIR / ".bot_update_recovery_required"' in watchdog
    assert "args.recovery_marker.lstat()" in watchdog
    assert "str(args.run_script)" in watchdog


def test_inventory_rate_limit_uses_persistent_cooldown_before_retry():
    source = read_project_file("bot.py")
    assert 'INVENTORY_COOLDOWN_FILE = os.path.join(DATA_DIR, "steam_inventory_cooldown.json")' in source
    assert "def _inventory_cooldown_remaining():" in source
    assert "if remaining:" in source
    assert "_set_inventory_cooldown(retry_after)" in source
    assert "os.remove(INVENTORY_COOLDOWN_FILE)" in source


def test_old_saved_steam_cookie_is_validated_before_forced_reauth():
    source = read_project_file("bot.py")
    assert "def _steam_session_cookie_is_valid(cookie_value):" in source
    assert "g_rgProfileData" in source
    assert 'sess["timestamp"] = time.time()' in source
    assert "[Steam] [OK]" in source
    assert "\u2713" not in source
