from pathlib import Path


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
    python_launch = runner.index("& py -3 (Join-Path $PSScriptRoot 'bot.py')")
    update_branch = runner.index("if ($exitCode -eq 43)")
    updater_call = runner.index("-File $updateScript -WaitForBot -ExpectedSha $expectedSha")
    assert python_launch < update_branch < updater_call
    assert "while ($exitCode -eq 42)" in runner
    assert "Remove-Item -LiteralPath $requestFile" in runner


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
    assert "Copy failed; rolling back from" in updater
    assert "WriteAllText($Marker" in updater
    assert "'steam_inventory.py'" in updater
    assert "$RequiredDeploymentFiles = @(" in updater
    assert "'steam_inventory.py'" in updater
    assert "foreach ($required in $RequiredDeploymentFiles)" in updater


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
    assert "небольшим текстовым файлом" in source



def load_funpay_background_worker():
    import ast
    from types import SimpleNamespace
    from unittest.mock import Mock

    tree = ast.parse(read_project_file("bot.py"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_background_worker"
    )
    namespace = {
        "migrate_funpay_delivery_config": Mock(),
        "recover_interrupted_funpay_deliveries": Mock(),
        "logging": SimpleNamespace(exception=Mock()),
        "load_json": Mock(return_value={"golden_key": "synthetic"}),
        "FP_CONFIG_FILE": "synthetic-config",
        "funpay_ping_and_raise": Mock(),
        "funpay_check_unread_chats": Mock(),
        "funpay_worker_state": {
            "status": "STOPPED", "error": None, "last_poll": None,
            "last_poll_monotonic": None, "last_poll_ok": False,
        },
        "time": SimpleNamespace(time=Mock(return_value=1000), sleep=Mock(side_effect=KeyboardInterrupt)),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace


def test_funpay_worker_stops_when_initialization_fails():
    for failing_function in ("migrate_funpay_delivery_config", "recover_interrupted_funpay_deliveries"):
        namespace = load_funpay_background_worker()
        namespace[failing_function].side_effect = ValueError("synthetic initialization error")

        assert namespace["funpay_background_worker"]() is None

        namespace["logging"].exception.assert_called_once()
        assert namespace["funpay_worker_state"]["status"] == "ERROR"
        assert namespace["funpay_worker_state"]["error"] == (
            "миграция: ValueError" if failing_function == "migrate_funpay_delivery_config"
            else "восстановление: ValueError"
        )
        namespace["load_json"].assert_not_called()
        namespace["funpay_ping_and_raise"].assert_not_called()
        namespace["funpay_check_unread_chats"].assert_not_called()
        namespace["time"].sleep.assert_not_called()
        if failing_function == "migrate_funpay_delivery_config":
            namespace["recover_interrupted_funpay_deliveries"].assert_not_called()
        else:
            namespace["migrate_funpay_delivery_config"].assert_called_once()
            namespace["recover_interrupted_funpay_deliveries"].assert_called_once()


def test_funpay_worker_runs_after_successful_recovery():
    import pytest
    from unittest.mock import Mock, call

    namespace = load_funpay_background_worker()
    sequence = Mock()
    sequence.attach_mock(namespace["migrate_funpay_delivery_config"], "migration")
    sequence.attach_mock(namespace["recover_interrupted_funpay_deliveries"], "recovery")
    sequence.attach_mock(namespace["funpay_ping_and_raise"], "ping")
    sequence.attach_mock(namespace["funpay_check_unread_chats"], "watcher")
    namespace["funpay_check_unread_chats"].side_effect = lambda: (
        namespace["funpay_worker_state"]["status"] == "RUNNING"
        or pytest.fail("worker must be running before watching")
    )

    with pytest.raises(KeyboardInterrupt):
        namespace["funpay_background_worker"]()

    assert sequence.mock_calls == [call.migration(), call.recovery(), call.ping(force_raise=False), call.watcher()]
    namespace["time"].sleep.assert_called_once_with(15)
    namespace["logging"].exception.assert_not_called()
    assert namespace["funpay_worker_state"]["status"] == "STOPPED"


def test_funpay_worker_unexpected_exit_is_not_running():
    import pytest

    namespace = load_funpay_background_worker()
    namespace["time"].sleep.side_effect = RuntimeError("synthetic failure")

    with pytest.raises(RuntimeError):
        namespace["funpay_background_worker"]()

    assert namespace["funpay_worker_state"]["status"] == "ERROR"
    assert namespace["funpay_worker_state"]["error"] == "worker: RuntimeError"
    namespace["logging"].exception.assert_called_once()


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
        "save_json": save_orders,
        "funpay_orders_lock": FakeLock(),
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
    assert data["orders"]["fp-order-2"]["status"] == "offer_sent"
    assert len(saved) == 1
    assert saved[0][0] == "funpay_orders.json"
