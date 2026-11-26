from pathlib import Path
import re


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


def test_windows_controller_updates_only_after_python_exits_and_restarts():
    runner = read_project_file("run_bot.ps1")
    python_launch = runner.index("& $pythonCommand @pythonArguments (Join-Path $PSScriptRoot 'bot.py')")
    update_branch = runner.index("if ($exitCode -eq 43)")
    updater_call = runner.index("-File $updateScript -WaitForBot -ExpectedSha $expectedSha")
    assert python_launch < update_branch < updater_call
    assert "while ($exitCode -eq 42)" in runner
    assert "Remove-Item -LiteralPath $requestFile" in runner


def test_windows_preflight_only_exits_before_bot_launch():
    runner = read_project_file("run_bot.ps1")
    assert "if ($missing.Count -gt 0 -and -not $PreflightOnly)" in runner
    start = runner.index("if ($PreflightOnly)")
    launch = runner.index("& $pythonCommand @pythonArguments (Join-Path $PSScriptRoot 'bot.py')")
    preflight = runner[start:launch]
    assert "$env:CARDBOT_DATA_DIR" in preflight
    assert "'production_preflight.py'" in preflight
    assert "exit $LASTEXITCODE" in preflight


def test_updater_revalidates_expected_sha_and_has_a_check_only_mode():
    updater = read_project_file("update_bot.ps1")
    assert "if ($ExpectedSha -and $remoteSha -ne $ExpectedSha)" in updater
    assert "if ($CheckOnly)" in updater
    assert "UPDATE_AVAILABLE:" in updater
    assert "CURRENT:" in updater
    assert "GitHub returned an invalid commit SHA." in updater


def test_updater_checks_candidate_files_before_copy_and_preserves_rollback():
    updater = read_project_file("update_bot.ps1")
    assert "$pythonCommand @pythonArguments -m compileall -q $source.FullName" in updater
    assert "[System.Management.Automation.Language.Parser]::ParseFile" in updater
    assert "Copy failed; rolling back from" in updater
    assert "WriteAllText($markerTemp" in updater
    assert "'steam_inventory.py'" in updater
    assert "$RequiredDeploymentFiles = @(" in updater
    assert "'steam_inventory.py'" in updater
    assert "foreach ($required in $RequiredDeploymentFiles)" in updater
    assert "Test-LocalDeploymentFilesUnmodified" in updater
    assert "Local changes were preserved; update stopped before installation:" in updater
    assert "$available.Count -ne $DeploymentFiles.Count" in updater


def test_deployment_manifest_contains_runtime_modules_and_excludes_development_files():
    updater = read_project_file("update_bot.ps1")
    deployment_start = updater.index("$DeploymentFiles = @(")
    deployment_end = updater.index("\n)", deployment_start)
    deployment = updater[deployment_start:deployment_end]
    required_start = updater.index("$RequiredDeploymentFiles = @(")
    required_end = updater.index("\n)", required_start)
    required = updater[required_start:required_end]

    runtime_modules = {
        path.name
        for path in ROOT.glob("*.py")
    }
    deployment_files = set(re.findall(r"'([^']+)'", deployment))
    required_files = set(re.findall(r"'([^']+)'", required))
    assert all(f"'{name}'" in deployment for name in runtime_modules)
    assert all(f"'{name}'" in required for name in runtime_modules)
    assert deployment_files == required_files
    assert "tests" not in deployment
    assert "requirements-dev.txt" not in deployment
    for data_file in (
        "vouchers.json",
        "inventory_cache.json",
        "funpay_orders.json",
        "asset_release_transactions.json",
        "asset_release_recovery_audit.json",
    ):
        assert data_file not in deployment


def test_update_failure_stops_startup_and_does_not_restart_the_old_bot():
    updater = read_project_file("update_bot.ps1")
    launcher = read_project_file("start.bat")
    runner = read_project_file("run_bot.ps1")
    failure_branch = updater.index("Write-Output ('ERROR:'")
    assert "Old installed version restart requested after update failure." not in updater
    assert "Update failed; startup blocked." in launcher
    assert "exit /b 1" in launcher
    assert "$updateFailed = $true" in runner
    assert "$exitCode = 2" in runner
    assert failure_branch < updater.index("exit 1", failure_branch)


def test_safe_and_test_modes_skip_asf_and_preserve_existing_process():
    launcher = read_project_file("start.bat")
    mode_check = launcher.index("GetEnvironmentVariable('CARD_BOT_MODE', 'Process')")
    safe_branch = launcher.index("if errorlevel 1 (", mode_check)
    safe_process_check = launcher.index("Get-CimInstance Win32_Process", safe_branch)
    already_running_warning = launcher.index(
        "ASF is already running and will be left untouched.", safe_process_check
    )
    safe_check_error = launcher.index("ASF state check failed; startup skipped.", safe_process_check)
    launch_command = launcher.index("Start-Process -FilePath $path", safe_process_check)
    ready_label = launcher.index(":ASF_READY")

    assert "-ceq 'production'" in launcher
    assert safe_branch < safe_process_check < already_running_warning
    assert safe_process_check < safe_check_error
    assert safe_check_error < launch_command < ready_label
    assert launcher.index("goto ASF_READY", safe_branch) < launch_command
    assert "Safe/test mode: ASF will not be started." in launcher
    assert "Safe/test mode: existing ASF process left untouched." in launcher
    assert "taskkill" not in launcher.lower()
    assert "stop-process" not in launcher.lower()
    assert "catch { exit 2 }" in launcher


def test_safe_and_test_modes_skip_updater_network_access():
    launcher = read_project_file("start.bat")
    mode_check = launcher.index("GetEnvironmentVariable('CARD_BOT_MODE', 'Process')")
    safe_jump = launcher.index("goto UPDATE_CHECK_COMPLETE", mode_check)
    updater_execution = launcher.index(
        'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_bot.ps1"'
    )
    update_complete = launcher.index(":UPDATE_CHECK_COMPLETE")
    asf_mode_check = launcher.index(
        "GetEnvironmentVariable('CARD_BOT_MODE', 'Process')", update_complete
    )
    assert mode_check < safe_jump < updater_execution < update_complete < asf_mode_check
    assert "Safe/test mode: updater network access is skipped." in launcher


def test_direct_updater_and_recovery_entry_points_require_production_before_network():
    updater = read_project_file("update_bot.ps1")
    repair = read_project_file("repair_updater.bat")
    updater_mode_check = updater.index(
        "GetEnvironmentVariable('CARD_BOT_MODE', 'Process')"
    )
    updater_network = updater.index("Invoke-RestMethod -Uri $commitUrl")
    updater_install = updater.index("Copy-Item -LiteralPath (Join-Path $source.FullName")
    repair_mode_check = repair.index("GetEnvironmentVariable('CARD_BOT_MODE', 'Process')")
    repair_network = repair.index("git -C $repo fetch")
    repair_replace = repair.index("Copy-Item -LiteralPath $source -Destination $current")

    assert "-cne 'production'" in updater
    assert "updater network access is disabled outside production mode." in updater
    assert updater_mode_check < updater_network < updater_install
    assert "-ceq 'production'" in repair
    assert "exit /b 1" in repair
    assert repair_mode_check < repair_network < repair_replace


def test_dependency_installers_remain_manual_and_are_not_called_by_runtime_entry_points():
    setup = read_project_file("setup_windows.ps1")
    playerok_setup = read_project_file("configure_playerok.ps1")
    playerok_wrapper = read_project_file("configure_playerok.bat")
    assert "$pythonCommand @pythonArguments -m pip install" in setup
    assert playerok_setup.index("if ($consent -cne 'YES')") < playerok_setup.index(
        "$pythonCommand @pythonArguments -m pip install"
    )
    assert "configure_playerok.ps1" in playerok_wrapper

    invocation = re.compile(
        r"""(?i)(?:-File\s+|&\s*)["']?(?:[^ "'\r\n]*[\\/])?(?:setup_windows|configure_playerok)\.ps1\b"""
    )
    automatic_entry_points = (
        "start.bat",
        "run_bot.ps1",
        "update_bot.ps1",
        "repair_updater.bat",
        "install_autostart.ps1",
        "toggle_autostart_task.ps1",
        "bot.py",
    )
    for name in automatic_entry_points:
        assert not invocation.search(read_project_file(name)), name

    readme = read_project_file("README.md")
    assert "отдельное исключение из этой сетевой изоляции" in readme
    assert "независимо от `CARD_BOT_MODE`" in readme
    assert "updater только переносит их файлы" in readme


def test_asf_process_probe_errors_fail_closed_and_final_launch_is_serialized():
    launcher = read_project_file("start.bat")
    assert launcher.count("catch { exit 2 }") >= 3
    assert "could not verify ASF process state; ASF startup is blocked." in launcher
    assert "could not verify ASF process state; no ASF process will be started." in launcher

    start_call = launcher.index("Start-Process -FilePath $path")
    launch_command_start = launcher.rfind("powershell.exe", 0, start_call)
    mutex_creation = launcher.index("Global\\CardBotASFStart", launch_command_start)
    mutex_wait = launcher.index("$mutex.WaitOne(0)", mutex_creation)
    process_recheck = launcher.index("Get-CimInstance Win32_Process", mutex_wait)
    mode_recheck = launcher.index(
        "CARD_BOT_MODE', 'Process') -cne 'production'", mutex_creation
    )
    assert mutex_creation < mode_recheck < mutex_wait < process_recheck < start_call
    assert "ASF_START_RESULT=!ERRORLEVEL!" in launcher
    assert 'if "!ASF_START_RESULT!"=="0"' in launcher


def test_production_asf_start_still_checks_for_existing_process_first():
    launcher = read_project_file("start.bat")
    production_gate = launcher.index("-ceq 'production'")
    asf_process_check = launcher.index(
        "Get-CimInstance Win32_Process", production_gate
    )
    launch_command = launcher.index("Start-Process -FilePath $path", asf_process_check)
    assert production_gate < asf_process_check < launch_command
    assert "Production mode: ASF is already running; leaving it untouched." in launcher
    assert "ASF process state or launch could not be verified; startup is blocked." in launcher
    assert "Another launcher is checking ASF; no second process was started." in launcher
    assert "Global\\CardBotASFStart" in launcher
    assert "CARD_BOT_MODE', 'Process') -cne 'production'" in launcher
    assert "tasklist" not in launcher.lower()
    assert launcher.count("Get-CimInstance Win32_Process") >= 3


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
    assert "compact_funpay_text(safe_text, max_chars=900)" in watcher
    assert "download_text_attachment(" in watcher
    assert 'input_kind = "text_attachment"' in watcher
    assert "seen_input_events[node_id] = input_signature" in watcher
    assert "is_funpay_refund_notification(payment_text)" in watcher



def test_funpay_order_flow_supports_text_attachments_refunds_and_exact_admin_selection():
    source = read_project_file("bot.py")
    assert "def register_funpay_refund(" in source
    assert "restore_reservation_to_cache(reservation, data," in source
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
    assert "get_active_steam_account()" in diagnostic
    assert "cookie_steam_id(steam_cookie)" in diagnostic
    assert "Steam-сессия {session_label}" in diagnostic
    assert "send_trade_offer(" not in diagnostic
    assert "record_funpay_buyer_input(" not in diagnostic
    assert "register_funpay_payment(" not in diagnostic
    assert "register_funpay_refund(" not in diagnostic
    assert "reserve_funpay_order(" not in diagnostic
    assert "save_json(" not in diagnostic
    assert "PRIVATE_SECRET" not in diagnostic
    assert 'callback_data="fpdiag_help"' in source


def test_funpay_dashboard_explains_text_attachment_input_mode():
    source = read_project_file("bot.py")
    assert '"chat_only": "💬 Чат + 📎 текстовый файл"' in source
    assert "текстовый файл с одной Steam trade-ссылкой" in source
