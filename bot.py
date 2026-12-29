import os
import sys
from pathlib import Path
import sqlite3
import re
import html
import json
import logging
import math
from logging.handlers import RotatingFileHandler
import time
import base64
import random
import string
import tempfile
import threading
import uuid
from decimal import Decimal, InvalidOperation
import urllib.parse
import requests
import rsa
import telebot
from telebot import types, apihelper
from funpay_risk import (
    оценить_выдачу_в_пробном_режиме,
    оценить_реальную_выдачу,
    получатель_подтверждён_для_предпросмотра,
)
from runtime_paths import resolve_runtime_paths
from runtime.process_guards import acquire_store_data_lock
from runtime.emergency_stop import остановка_активна, включить_аварийную_остановку
from runtime.store_operation_gate import StoreOperationGate
from steam_asf import получить_код_2фа_asf, подтвердить_2фа_asf, проверить_доступность_asf, получить_статус_бота_asf
from log_redaction import RedactingFormatter, redact_text, register_secret
from telegram_handler_checks import validate_required_handlers
from catalog_wizard import CatalogWizardDraft
from catalog_audit import append_catalog_event, load_catalog_events
from product_faq import preview_product_faq
from buyer_consultant import BuyerKnowledge, preview_buyer_answer, suggest_buyer_answer
from local_ai import local_provider_for_project
from admin_assistant import ответ_администратору, сформировать_отчёт_администратора
from supplier_preview import build_supplier_catalog_preview, build_supplier_import_preview
from supplier_health import (
    компонент_состояния_поставщика,
    компоненты_состояния_поставщиков,
    отпечаток_конфигурации_поставщика,
    записать_результат_каталога,
    записать_результат_поставщика,
)
from services.supplier_health_monitor import SupplierHealthMonitor
from services.steam_service import (
    SteamInventoryPaginationError,
    SteamInventoryRateLimitError,
    parse_retry_after_seconds,
)
from services.steam_account_inventory import (
    SteamAccountInventoryReader,
    сформировать_кэш_инвентаря,
)
from services.steam_session_registry import SteamSessionRegistry
from steam_accounts import asf_бот_для_steam_id, загрузить_аккаунты, выбрать_аккаунт
from services.steam_offer_service import (
    classify_recipient_match,
    найти_строгие_подтверждения,
    normalize_steam_account_id,
    validate_trade_recipient,
)
from services.steam_trade_transport import SteamTradeTransport
from services.steam_trade_adapter import SteamTradeAdapter
from services.funpay_order_service import карточка_заказа, панель_funpay

# --- КОНФИГУРАЦИЯ ---
TG_TOKEN = os.getenv("TG_TOKEN", "")
STEAM_ID = os.getenv("STEAM_ID", "")
STEAM_LOGIN = os.getenv("STEAM_LOGIN", "")
STEAM_PASSWORD = os.getenv("STEAM_PASSWORD", "")
# Реальные Steam Trade Offer отключены до отдельной проверки и разрешения.
STEAM_TRADE_OFFERS_ENABLED = False

BASE_DIR, DATA_DIR = resolve_runtime_paths(__file__, os.getenv("CARDBOT_DATA_DIR") or None)
UPDATE_COMMIT_MARKER = os.path.join(BASE_DIR, ".bot_update_commit.txt")


def get_installed_revision():
    """Return the SHA written by the verified updater, never guess from local files."""
    try:
        with open(UPDATE_COMMIT_MARKER, "r", encoding="ascii") as marker_file:
            revision = marker_file.read().strip().lower()
        return revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None
    except OSError:
        return None
BAT_PATH = os.path.join(BASE_DIR, "start.bat")

DB_FILE = os.path.join(DATA_DIR, "vouchers.json")
CACHE_FILE = os.path.join(DATA_DIR, "inventory_cache.json")
SESSION_FILE = os.path.join(DATA_DIR, "steam_session.json")
INVENTORY_COOLDOWN_FILE = os.path.join(DATA_DIR, "steam_inventory_cooldown.json")
FP_CONFIG_FILE = os.path.join(DATA_DIR, "funpay_config.json")
FP_ORDERS_FILE = os.path.join(DATA_DIR, "funpay_orders.json")
PLAYEROK_ORDERS_FILE = os.path.join(DATA_DIR, "playerok_orders.json")
TRADING_CORE_DB_FILE = os.path.join(DATA_DIR, "trading_core.sqlite3")
HEARTBEAT_FILE = os.path.join(DATA_DIR, "bot_heartbeat.json")
WATCHDOG_HISTORY_FILE = os.path.join(DATA_DIR, "watchdog_restarts.json")
UPDATE_RECOVERY_MARKER = os.path.join(BASE_DIR, ".bot_update_recovery_required")
STEAM_ACCOUNTS_FILE = os.path.join(DATA_DIR, "steam_accounts.json")
STEAM_SELECTION_FILE = os.path.join(DATA_DIR, "steam_account_selection.json")
PRODUCTS_FILE = os.path.join(DATA_DIR, "products.json")
CATALOG_AUDIT_FILE = os.path.join(DATA_DIR, "catalog_audit.jsonl")
catalog_lock = threading.Lock()
funpay_config_lock = threading.RLock()
_store_operation_gate = StoreOperationGate()
_store_data_lock = None
STOCK_THRESHOLDS_FILE = os.path.join(DATA_DIR, "stock_thresholds.json")
STOCK_ALERT_STATE_FILE = os.path.join(DATA_DIR, "stock_alert_state.json")
FINANCIAL_RECORDS_FILE = os.path.join(DATA_DIR, "financial_records.json")
MARKET_HISTORY_FILE = os.path.join(DATA_DIR, "market_history.json")
PLUGINS_FILE = os.path.join(DATA_DIR, "plugins.json")
PLUGIN_MANAGER_DB_FILE = os.path.join(DATA_DIR, "plugin_manager.sqlite3")
SUPPLIER_CANDIDATES_FILE = os.path.join(DATA_DIR, "supplier_candidates.json")
PURCHASE_CANDIDATES_FILE = os.path.join(DATA_DIR, "purchase_candidates.json")
SUPPLIER_HEALTH_FILE = os.path.join(DATA_DIR, "supplier_health.json")
SUPPLIER_HEALTH_DIR = os.path.join(DATA_DIR, "supplier_health")
stock_thresholds_lock = threading.Lock()

def _register_persisted_secrets(filename, data):
    if not isinstance(data, dict):
        return
    normalized_path = os.path.abspath(filename)
    if normalized_path == os.path.abspath(FP_CONFIG_FILE):
        register_secret("funpay_golden_key", data.get("golden_key"))
    elif normalized_path == os.path.abspath(SESSION_FILE):
        register_secret("steam_login_secure", data.get("steamLoginSecure"))


def _validate_admin_state(data):
    if not isinstance(data, dict):
        raise ValueError("admin state must be a JSON object")
    admin_id = data.get("admin_id")
    if admin_id is not None and (
        isinstance(admin_id, bool)
        or not isinstance(admin_id, int)
        or not 0 < admin_id < (1 << 63)
    ):
        raise ValueError("admin state contains an invalid Telegram ID")
    if "vouchers" in data and not isinstance(data["vouchers"], dict):
        raise ValueError("admin state contains invalid vouchers")


def _validate_funpay_config(data):
    if not isinstance(data, dict):
        raise ValueError("FunPay config must be a JSON object")
    if "golden_key" in data and not isinstance(data["golden_key"], str):
        raise ValueError("FunPay config contains an invalid Golden Key field")
    for field in ("seen_msgs", "seen_input_events"):
        if field in data and (
            not isinstance(data[field], dict)
            or any(not isinstance(value, str) for value in data[field].values())
        ):
            raise ValueError(f"FunPay config contains invalid {field} state")

if not TG_TOKEN:
    raise RuntimeError("Установи переменную окружения TG_TOKEN перед запуском бота.")

# Refresh the requests session periodically; this prevents stale idle Telegram HTTP sessions.
apihelper.SESSION_TIME_TO_LIVE = 5 * 60

bot = telebot.TeleBot(TG_TOKEN)

# Do not call Telegram during module import: a slow/unreachable Bot API must not
# block diagnostics, tests, or one-shot inventory maintenance. The configured
# bot username is only presentation data and is resolved lazily by operators.
BOT_USERNAME = os.getenv("BOT_USERNAME", "PeakSteamCards_bot")

def load_json(filename, default):
    if os.path.exists(filename):
        def reject_duplicate_json_keys(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON object key")
                result[key] = value
            return result

        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f, object_pairs_hook=reject_duplicate_json_keys)
            if os.path.abspath(filename) == os.path.abspath(DB_FILE):
                _validate_admin_state(data)
            _register_persisted_secrets(filename, data)
            return data
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            # Runtime state is intentionally fail-closed, but the failure must be
            # observable so a corrupted ledger/config cannot look like an empty one.
            logging.warning("Could not load JSON state %s: %s", filename, type(exc).__name__)
    return default

def load_json_for_update(filename, default):
    """Read existing JSON state strictly before a mutation that would overwrite it."""
    if not os.path.lexists(filename):
        return default

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        with open(filename, "r", encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=reject_duplicate_json_keys)
        if os.path.abspath(filename) == os.path.abspath(DB_FILE):
            _validate_admin_state(data)
        elif os.path.abspath(filename) == os.path.abspath(FP_CONFIG_FILE):
            _validate_funpay_config(data)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        logging.warning("Could not load JSON state for update %s: %s", filename, type(exc).__name__)
        raise ValueError("Local JSON state is unavailable; refusing to overwrite it.") from exc
    _register_persisted_secrets(filename, data)
    return data

def save_json(filename, data):
    # Keep every bot-owned JSON replacement inside the snapshot operation gate,
    # including helpers whose caller does not already hold the gate.
    with _store_operation_gate.operation():
        target = os.path.abspath(filename)
        if target == os.path.abspath(FP_CONFIG_FILE) and os.path.lexists(target):
            load_json_for_update(target, {})
        directory = os.path.dirname(target)
        fd, temp_path = tempfile.mkstemp(prefix=".cardbot-", suffix=".tmp", dir=directory)
        try:
            _register_persisted_secrets(target, data)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, target)
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise


def update_funpay_config(mutator):
    """Serialize one FunPay config mutation against the latest validated file."""
    with _store_operation_gate.operation(), funpay_config_lock:
        config = load_json_for_update(FP_CONFIG_FILE, {})
        if not isinstance(config, dict):
            raise ValueError("FunPay config must be a JSON object; update refused.")
        should_save = mutator(config)
        _validate_funpay_config(config)
        if should_save is not False:
            save_json(FP_CONFIG_FILE, config)
        return config

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"


def _configure_runtime_logging():
    handler = RotatingFileHandler(
        os.path.join(DATA_DIR, "bot_errors.log"),
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(RedactingFormatter(_LOG_FORMAT))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    if handler not in logging.getLogger().handlers:
        handler.close()


def log_funpay_audit(order_id, event, state_before, action, result, error=None, source="funpay", correlation_id=None):
    """Write a structured, secret-free audit event for a critical FunPay/Steam operation."""
    safe_order_id = str(order_id or "")[:120]
    safe_source = str(source)[:40]
    correlation_id = str(correlation_id or f"{safe_source}:{safe_order_id}:{time.time_ns()}")[:160]
    payload = {
        "timestamp": int(time.time()),
        "correlation_id": correlation_id,
        "order_id": safe_order_id,
        "event": str(event)[:80],
        "state_before": str(state_before or "")[:80],
        "action": str(action)[:80],
        "result": str(result)[:120],
        "error": str(error or "")[:120],
        "source": safe_source,
    }
    logging.info("FUNPAY_AUDIT %s", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))

# Telegram may reject malformed Markdown/HTML in dynamic text. Retry only
# entity-parsing failures as plain text; preserve all other API errors.
_original_send_message = bot.send_message
_original_edit_message_text = bot.edit_message_text

def _send_message_with_plain_text_fallback(*args, **kwargs):
    try:
        return _original_send_message(*args, **kwargs)
    except Exception as exc:
        error = str(exc).lower()
        if "can't parse entities" not in error and "can't find end of the entity" not in error:
            raise
        kwargs.pop("parse_mode", None)
        logging.warning("Telegram rejected message entities; retrying as plain text.")
        return _original_send_message(*args, **kwargs)

def _edit_message_with_plain_text_fallback(*args, **kwargs):
    try:
        return _original_edit_message_text(*args, **kwargs)
    except Exception as exc:
        error = str(exc).lower()
        if "can't parse entities" not in error and "can't find end of the entity" not in error:
            raise
        kwargs.pop("parse_mode", None)
        logging.warning("Telegram rejected edited-message entities; retrying as plain text.")
        return _original_edit_message_text(*args, **kwargs)

bot.send_message = _send_message_with_plain_text_fallback
bot.edit_message_text = _edit_message_with_plain_text_fallback

# --- МОДУЛЬ 1: АВТОЗАПУСК WINDOWS ---
import subprocess

AUTOSTART_TASK_NAME = "CardBot - AutoStart"
AUTOSTART_PS_SCRIPT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "toggle_autostart_task.ps1")

# Bootstrap fallback: older deployed updaters may update bot.py before they know
# to deploy the helper file. Create the same fixed helper locally when needed.
_AUTOSTART_HELPER_FALLBACK = r"""$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$taskName = 'CardBot - AutoStart'
$startFile = Join-Path $PSScriptRoot 'start.bat'
$logFile = Join-Path $PSScriptRoot 'autostart_task.log'
$mutexName = 'Global\CardBotAutoStartTaskToggle'
$mutex = New-Object System.Threading.Mutex($false, $mutexName)
$locked = $false

function Write-TaskLog([string]$Message) {
    try {
        Add-Content -LiteralPath $logFile -Encoding UTF8 -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message)
    } catch { }
}

function Test-LegacyAutostartValue {
    $runPath = 'Software\Microsoft\Windows\CurrentVersion\Run'
    $runKey = $null
    try {
        $runKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($runPath, $false)
        if ($null -eq $runKey) { return $false }
        $value = $runKey.GetValue('CardBotFarmAutostart', $null)
        return -not [string]::IsNullOrWhiteSpace([string]$value)
    } finally {
        if ($null -ne $runKey) { $runKey.Dispose() }
    }
}

function Remove-LegacyAutostartValue {
    $runPath = 'Software\Microsoft\Windows\CurrentVersion\Run'
    $runKey = $null
    try {
        $runKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($runPath, $true)
        if ($null -ne $runKey) {
            $runKey.DeleteValue('CardBotFarmAutostart', $false)
        }
    } finally {
        if ($null -ne $runKey) { $runKey.Dispose() }
    }
}

try {
    try { $locked = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'Переключение автозапуска уже выполняется.' }

    $existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    $legacyEnabled = Test-LegacyAutostartValue
    if ($null -eq $existing -and $legacyEnabled) {
        # Preserve toggle semantics during migration: old autorun is ON, so this click turns it OFF.
        $operation = 'DISABLED'
    } elseif ($null -eq $existing -or $existing.State -eq 'Disabled') {
        if (-not (Test-Path -LiteralPath $startFile -PathType Leaf)) {
            throw ('Не найден файл запуска: ' + $startFile + '; задача не изменена.')
        }
        $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        $action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\cmd.exe') -Argument ('/d /c set CARD_BOT_NONINTERACTIVE=1&& call "' + $startFile + '"') -WorkingDirectory $PSScriptRoot
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Starts Steam Card Bot on user logon.' -Force | Out-Null
        $operation = 'ENABLED'
    } else {
        Disable-ScheduledTask -TaskName $taskName -ErrorAction Stop | Out-Null
        $operation = 'DISABLED'
    }

    # Change legacy settings only after the new task operation succeeded.
    $legacyClean = $true
    try {
        Remove-LegacyAutostartValue
    } catch {
        $legacyClean = $false
        Write-TaskLog ("WARNING: task toggled to $operation but legacy Run value could not be removed: " + $_.Exception.Message)
    }
    Write-TaskLog "Auto-start task changed to $operation."
    if ($legacyClean) { Write-Output $operation }
    else { Write-Output ($operation + '_LEGACY_ENTRY_REMAINS') }
} catch {
    Write-TaskLog ("ERROR: " + $_.Exception.Message)
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}"""
def _ensure_autostart_helper():
    """Refresh the generated helper atomically whenever its embedded template changes."""
    helper_path = AUTOSTART_PS_SCRIPT_PATH
    helper_parent = os.path.dirname(helper_path)
    expected = _AUTOSTART_HELPER_FALLBACK.replace("\r\n", "\n").rstrip("\n") + "\n"
    temp_path = None
    try:
        os.makedirs(helper_parent, exist_ok=True)
        if os.path.isfile(helper_path):
            try:
                with open(helper_path, "r", encoding="utf-8-sig", newline=None) as current_file:
                    current = current_file.read().replace("\r\n", "\n").replace("\r", "\n")
                if current == expected:
                    return True
            except (OSError, UnicodeError):
                pass

        fd, temp_path = tempfile.mkstemp(
            prefix=".toggle-autostart-",
            suffix=".tmp",
            dir=helper_parent,
        )
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="\r\n") as helper_file:
            helper_file.write(expected)
            helper_file.flush()
            os.fsync(helper_file.fileno())
        os.replace(temp_path, helper_path)
        logging.info("Refreshed Windows auto-start helper at %s", helper_path)
        return True
    except OSError as exc:
        logging.warning("Could not refresh Windows auto-start helper: %s", type(exc).__name__)
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        return False

def is_autostart_enabled():
    """Read the task's Enabled flag from Task Scheduler, not its runtime state."""
    script = (
        "$t = Get-ScheduledTask -TaskName 'CardBot - AutoStart' -ErrorAction SilentlyContinue; "
        "if ($null -ne $t) { if ($t.Settings.Enabled) { exit 0 }; exit 1 }; "
        "$k = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Software\\Microsoft\\Windows\\CurrentVersion\\Run', $false); "
        "if ($null -eq $k) { exit 3 }; "
        "try { $v = $k.GetValue('CardBotFarmAutostart', $null) } finally { $k.Dispose() }; "
        "if (-not [string]::IsNullOrWhiteSpace([string]$v)) { exit 0 }; exit 3"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def toggle_autostart():
    """Toggle one fixed scheduled task; no user-supplied command reaches PowerShell."""
    before = is_autostart_enabled()
    if not _ensure_autostart_helper():
        return before, "Не удалось создать файл управления автозапуском рядом с ботом. Проверь права доступа к папке проекта."
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-File", AUTOSTART_PS_SCRIPT_PATH],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logging.warning("Windows auto-start helper failed: %s", type(exc).__name__)
        return before, "Не удалось выполнить команду управления автозапуском Windows."
    if result.returncode != 0:
        logging.warning("Windows auto-start helper exited with code %s", result.returncode)
        # Preserve parser context: the last line alone often only says
        # FullyQualifiedErrorId: UnexpectedToken and hides the useful location.
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        detail_text = " | ".join(line.strip() for line in detail[-6:] if line.strip())
        if detail_text:
            detail_text = detail_text[-900:]
        else:
            detail_text = "PowerShell не вернул подробности; autostart_task.log может отсутствовать, если скрипт не запустился."
        return before, "Windows не подтвердила изменение автозапуска. " + detail_text
    after = is_autostart_enabled()
    if after == before:
        return after, "Windows не подтвердила переключение автозапуска. Проверь Планировщик заданий."
    output = (result.stdout or "").strip()
    if "LEGACY_ENTRY_REMAINS" in output:
        if after:
            return True, "🟢 Автозапуск Windows включён, но старая запись не удалена. Проверь autostart_task.log в папке бота."
        return False, "🔴 Автозапуск Windows выключен, но старая запись не удалена. Проверь autostart_task.log в папке бота."
    if after:
        return True, "🟢 Автозапуск Windows включён."
    return False, "🔴 Автозапуск Windows выключен."


# --- TELEGRAM-CONTROLLED BOT UPDATES ---
UPDATE_SCRIPT_PATH = os.path.join(BASE_DIR, "update_bot.ps1")
UPDATE_REQUEST_PATH = os.path.join(BASE_DIR, ".bot_update_expected_sha.txt")
pending_bot_update_by_chat = {}
bot_update_lock = threading.Lock()
update_restart_requested = False


def _release_bot_update_lock():
    try:
        bot_update_lock.release()
    except RuntimeError:
        logging.warning("Bot update lock was already released.")


def _run_update_check(chat_id, status_message_id):
    lock_released = False

    def release_once():
        nonlocal lock_released
        if not lock_released:
            lock_released = True
            _release_bot_update_lock()

    try:
        env = os.environ.copy()
        env["CARD_BOT_NONINTERACTIVE"] = "1"
        try:
            result = subprocess.run(
                [
                    "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                    "-ExecutionPolicy", "Bypass", "-File", UPDATE_SCRIPT_PATH, "-CheckOnly",
                ],
                cwd=BASE_DIR,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
        finally:
            # Do not hold the process-wide check lock while waiting for Telegram
            # to edit a message; a slow Telegram API response must not block retries.
            release_once()

        output = (result.stdout or "") + "\n" + (result.stderr or "")
        parsed_status = parse_update_status(output)
        if result.returncode != 0:
            lower = output.lower()
            if "token is not saved" in lower or "credential" in lower and "not saved" in lower:
                details = (
                    "GitHub-токен ещё не сохранён. Один раз запусти start.bat вручную "
                    "из папки бота и введи токен в скрытом запросе PowerShell. "
                    "После проверки GitHub он сохранится в Windows Credential Manager."
                )
            else:
                details = "GitHub не удалось проверить. Посмотри update_bot.log в папке бота."
            bot.edit_message_text(
                "❌ Не удалось проверить обновления.\n" + details,
                chat_id,
                status_message_id,
            )
            return

        if not parsed_status:
            bot.edit_message_text(
                "⚠️ GitHub ответил, но версия не распознана. Проверь update_bot.log.",
                chat_id,
                status_message_id,
            )
            return

        state, remote_sha = parsed_status
        if state == "CURRENT":
            pending_bot_update_by_chat.pop(chat_id, None)
            bot.edit_message_text(
                "✅ Бот уже обновлён.\nВерсия main: " + remote_sha[:12],
                chat_id,
                status_message_id,
            )
            return

        pending_bot_update_by_chat[chat_id] = remote_sha
        markup = types.InlineKeyboardMarkup()
        markup.row(
            types.InlineKeyboardButton(
                "✅ Обновить сейчас",
                callback_data="bot_update_confirm:" + remote_sha,
            ),
            types.InlineKeyboardButton(
                "Отмена",
                callback_data="bot_update_cancel",
            ),
        )
        bot.edit_message_text(
            build_update_available_message(remote_sha),
            chat_id,
            status_message_id,
            reply_markup=markup,
        )
    except subprocess.TimeoutExpired:
        release_once()
        try:
            bot.edit_message_text(
                "⌛ Проверка GitHub превысила лимит времени. Бот не изменён.",
                chat_id,
                status_message_id,
            )
        except Exception:
            logging.exception("Could not report update check timeout in Telegram.")
    except Exception:
        release_once()
        logging.exception("Telegram update check failed")
        try:
            bot.edit_message_text(
                "❌ Ошибка проверки обновлений. Бот не изменён; подробности в bot_errors.log.",
                chat_id,
                status_message_id,
            )
        except Exception:
            logging.exception("Could not report update check failure in Telegram.")
    finally:
        release_once()


def begin_bot_update_check(chat_id):
    pending_bot_update_by_chat.pop(chat_id, None)
    if update_restart_requested:
        bot.send_message(chat_id, "⏳ Обновление уже запускается. Дождись перезапуска бота.")
        return
    if not os.path.isfile(UPDATE_SCRIPT_PATH):
        bot.send_message(chat_id, "❌ Рядом с ботом не найден update_bot.ps1.")
        return
    if not bot_update_lock.acquire(blocking=False):
        bot.send_message(chat_id, "⏳ Проверка или обновление уже выполняется.")
        return

    try:
        status = bot.send_message(
            chat_id,
            "🔎 Проверяю GitHub и доступность обновления. Бот продолжает работать."
        )
        worker = threading.Thread(
            target=_run_update_check,
            args=(chat_id, status.message_id),
            daemon=True,
        )
        worker.start()
    except Exception:
        _release_bot_update_lock()
        logging.exception("Could not start Telegram update check.")
        try:
            bot.send_message(chat_id, "❌ Не удалось запустить проверку обновлений. Повтори попытку.")
        except Exception:
            logging.exception("Could not report update-check start failure in Telegram.")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("bot_update_"))
def bot_update_callback(call):
    global restart_requested, update_restart_requested

    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or call.message.chat.id != db.get("admin_id")
        or not call.from_user
        or call.from_user.id != db.get("admin_id")
        or call.message.chat.type != "private"
    ):
        bot.answer_callback_query(call.id, "Недостаточно прав.")
        return

    chat_id = call.message.chat.id
    if call.data == "bot_update_cancel":
        pending_bot_update_by_chat.pop(chat_id, None)
        bot.answer_callback_query(call.id, "Обновление отменено.")
        try:
            bot.edit_message_text(
                "Обновление отменено. Текущая версия не изменена.",
                chat_id,
                call.message.message_id,
            )
        except Exception:
            logging.exception("Could not edit cancelled update message in Telegram.")
        return

    match = re.fullmatch(r"bot_update_confirm:([0-9a-f]{40})", call.data)
    if not match:
        bot.answer_callback_query(call.id, "Некорректная версия. Проверь обновления заново.")
        return
    expected_sha = match.group(1)

    if update_restart_requested:
        bot.answer_callback_query(call.id, "Обновление уже запускается.")
        return
    if pending_bot_update_by_chat.get(chat_id) != expected_sha:
        bot.answer_callback_query(call.id, "Проверка устарела. Сначала проверь обновления заново.")
        return

    # Save the exact SHA in a small hand-off file. run_bot.ps1 owns the process
    # lifecycle and runs the updater only after this Python process has exited.
    temp_request = UPDATE_REQUEST_PATH + ".tmp"
    try:
        with open(temp_request, "w", encoding="ascii", newline="\n") as request_file:
            request_file.write(expected_sha + "\n")
            request_file.flush()
            os.fsync(request_file.fileno())
        os.replace(temp_request, UPDATE_REQUEST_PATH)
    except OSError:
        logging.exception("Could not write Telegram update request")
        try:
            if os.path.exists(temp_request):
                os.remove(temp_request)
        except OSError:
            logging.exception("Could not remove temporary update request file.")
        bot.answer_callback_query(call.id, "Не удалось подготовить обновление.")
        bot.send_message(chat_id, "❌ Не удалось передать команду Windows. Текущая версия продолжает работать.")
        return

    pending_bot_update_by_chat.pop(chat_id, None)
    update_restart_requested = True
    restart_requested = True
    bot.answer_callback_query(call.id, "Подтверждено. Windows запускает обновление.")
    try:
        bot.edit_message_text(
            "⏳ Обновление подтверждено.\n"
            "Сейчас бот завершит текущий процесс. Windows проверит SHA, скачает и проверит файлы, "
            "сделает резервную копию, установит обновление и запустит новую версию.\n"
            "Автовыдача и реальные продажи не включаются.",
            chat_id,
            call.message.message_id,
        )
    except Exception:
        pass
    threading.Thread(target=lambda: (time.sleep(1), bot.stop_polling()), daemon=True).start()


# --- МОДУЛЬ 2: FUNPAY 24/7 + АВТОБОТ ПРОДАЖ ---
fp_state = {
    "online": False,
    "user_id": None,
    "csrf_token": None,
    "phpsessid": None,
    "last_ping": "Никогда",
    "last_ping_monotonic": None,
    "last_raise": "Ожидание лотов",
    "error": None
}

_FUNPAY_STATUS_MAX_AGE_SECONDS = 360


def _funpay_connection_is_fresh() -> bool:
    """Return whether the cached online status has a recent successful check."""
    if fp_state.get("online") is not True:
        return False
    checked_at = fp_state.get("last_ping_monotonic")
    if not isinstance(checked_at, (int, float)) or isinstance(checked_at, bool):
        return False
    age = time.monotonic() - checked_at
    return 0 <= age <= _FUNPAY_STATUS_MAX_AGE_SECONDS

active_reply_target = {}
pending_customer_codes = {}
delivery_lock = threading.Lock()
funpay_orders_lock = threading.Lock()
pending_funpay_input_selections = {}
playerok_orders_lock = threading.RLock()
_playerok_core_store_lock = threading.Lock()
_playerok_core_store = None
_playerok_quantity_provider = None
_playerok_core_worker_stop = threading.Event()
_playerok_core_worker_thread = None
_funpay_core_runtime = None
_supplier_health_http_lock = threading.Lock()
_supplier_health_monitor_stop = threading.Event()
_supplier_health_monitor_thread = None
playerok_monitor = None

def get_fp_session():
    cfg = load_json(FP_CONFIG_FILE, {"golden_key": ""})
    if not isinstance(cfg, dict):
        return None, None, "Конфигурация FunPay имеет неверную структуру."
    golden_key = cfg.get("golden_key", "")
    if not isinstance(golden_key, str):
        return None, None, "Конфигурация FunPay имеет неверную структуру."
    golden_key = golden_key.strip()
    if not golden_key:
        return None, None, "Не задан golden_key (отправь /fp_set_key КЛЮЧ)"

    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    })
    s.cookies.set("golden_key", golden_key, domain="funpay.com")
    if fp_state.get("phpsessid"):
        s.cookies.set("PHPSESSID", fp_state["phpsessid"], domain="funpay.com")
    return s, cfg, None

def funpay_ping_and_raise(force_raise=False, raise_lots=True):
    s, cfg, err = get_fp_session()
    if err:
        fp_state["online"] = False
        fp_state["last_ping_monotonic"] = None
        fp_state["error"] = err
        return False, err

    try:
        r = s.get("https://funpay.com/", timeout=15)
        r.raise_for_status()
        if "PHPSESSID" in s.cookies:
            fp_state["phpsessid"] = s.cookies["PHPSESSID"]

        match = re.search(r'data-app-data="([^"]+)"', r.text)
        if not match:
            fp_state["online"] = False
            fp_state["last_ping_monotonic"] = None
            fp_state["error"] = "Не удалось прочитать FunPay."
            return False, fp_state["error"]

        app_data = json.loads(html.unescape(match.group(1)))
        user_id = app_data.get("userId", 0)
        csrf_token = app_data.get("csrf-token", "")

        if not user_id:
            fp_state["online"] = False
            fp_state["last_ping_monotonic"] = None
            fp_state["error"] = "Неверный или устаревший golden_key!"
            return False, fp_state["error"]

        fp_state["online"] = True
        fp_state["last_ping_monotonic"] = time.monotonic()
        fp_state["user_id"] = user_id
        fp_state["csrf_token"] = csrf_token
        fp_state["last_ping"] = time.strftime("%H:%M:%S")
        fp_state["error"] = None

        # Read-only callers may validate the connection without touching
        # FunPay lot state or the persisted raise timestamps.
        if not raise_lots:
            return True, "Подключение FunPay подтверждено."

        # Throttle attempts separately from confirmed successful raises. A failed or
        # empty attempt must never be reported as a successful raise.
        raw_last_raise_ts = cfg.get("last_raise_ts", 0) or 0
        raw_last_raise_attempt_ts = cfg.get("last_raise_attempt_ts", raw_last_raise_ts) or 0
        try:
            if isinstance(raw_last_raise_ts, bool) or isinstance(raw_last_raise_attempt_ts, bool):
                raise ValueError("boolean timestamp")
            last_raise_ts = float(raw_last_raise_ts)
            last_raise_attempt_ts = float(raw_last_raise_attempt_ts)
            if (
                not math.isfinite(last_raise_ts)
                or not math.isfinite(last_raise_attempt_ts)
                or last_raise_ts < 0
                or last_raise_attempt_ts < 0
            ):
                raise ValueError("invalid timestamp range")
        except (TypeError, ValueError, OverflowError):
            fp_state["error"] = "Некорректные локальные timestamps FunPay; поднятие лотов пропущено."
            logging.warning("FunPay lot raise skipped: invalid local timestamp state")
            return False, fp_state["error"]
        if force_raise or (time.time() - last_raise_attempt_ts >= 14400):
            # Record the attempt before network calls so outages cannot trigger a
            # raise request every 15 seconds from the background polling loop.
            attempt_time = time.time()
            update_funpay_config(
                lambda current: current.update({"last_raise_attempt_ts": attempt_time})
            )
            prof = s.get(f"https://funpay.com/users/{user_id}/", timeout=15)
            prof.raise_for_status()
            nodes = sorted(set(re.findall(r'https://funpay\.com/lots/(\d+)/trade', prof.text)))

            if not nodes:
                fp_state["last_raise"] = "Лоты не найдены на странице профиля; поднятие не подтверждено"
            else:
                raised_cnt = 0
                failed_cnt = 0
                for node_id in nodes:
                    try:
                        trade_page = s.get(f"https://funpay.com/lots/{node_id}/trade", timeout=15)
                        trade_page.raise_for_status()
                        g_match = re.search(r'data-game="(\d+)"\s+data-node="' + re.escape(str(node_id)) + r'"', trade_page.text)
                        if not g_match:
                            failed_cnt += 1
                            continue

                        game_id = g_match.group(1)
                        ajax_headers = {
                            "X-Requested-With": "XMLHttpRequest",
                            "Referer": f"https://funpay.com/lots/{node_id}/trade",
                        }
                        resp = s.post(
                            "https://funpay.com/lots/raise",
                            data={"game_id": game_id, "node_id": node_id},
                            headers=ajax_headers,
                            timeout=15,
                        )
                        resp.raise_for_status()
                        result = resp.json()
                        if "modal" in result:
                            sub_nodes = re.findall(r'name="node_ids\[\]"\s+value="(\d+)"', result["modal"])
                            if sub_nodes:
                                resp = s.post(
                                    "https://funpay.com/lots/raise",
                                    data=[("game_id", game_id), ("node_id", node_id)]
                                         + [("node_ids[]", sub_node) for sub_node in sub_nodes],
                                    headers=ajax_headers,
                                    timeout=15,
                                )
                                resp.raise_for_status()
                                result = resp.json()
                        if result.get("error") == 0:
                            raised_cnt += 1
                        else:
                            failed_cnt += 1
                    except (requests.RequestException, ValueError, KeyError, TypeError):
                        failed_cnt += 1
                        logging.warning("FunPay lot raise failed for node %s", node_id)

                # Persist attempt throttling even on failure, to avoid hammering FunPay.
                # Only advance last_raise_ts when every discovered section succeeded.
                if raised_cnt == len(nodes) and failed_cnt == 0:
                    update_funpay_config(
                        lambda current: current.update({"last_raise_ts": attempt_time})
                    )
                    fp_state["last_raise"] = f"Поднятие подтверждено: {raised_cnt}/{len(nodes)} разделов в {time.strftime('%H:%M')}"
                else:
                    fp_state["last_raise"] = f"Поднятие не полностью подтверждено: {raised_cnt}/{len(nodes)} разделов; ошибок/пропусков: {failed_cnt}"

        return True, f"Онлайн активен (ID: {user_id})"
    except Exception as e:
        fp_state["online"] = False
        fp_state["last_ping_monotonic"] = None
        logging.warning("FunPay connectivity check failed (%s)", type(e).__name__)
        fp_state["error"] = f"Ошибка связи с FunPay ({type(e).__name__})."
        return False, fp_state["error"]

def send_funpay_chat_message(node_id, text):
    # The account has received a moderation warning. This integration can only
    # send ordinary support text: it must never become a channel for directing
    # a buyer to an external site, messenger, or delivery flow.
    if re.search(r"(?:https?://|www\.|t\.me|telegram|discord|steamcommunity)", text or "", re.IGNORECASE):
        return False, "Отправка ссылок во внешний сервис через FunPay заблокирована защитой модерации."
    s, cfg, err = get_fp_session()
    if err:
        return False, err

    try:
        r = s.get(f"https://funpay.com/chat/?node={node_id}", timeout=15)
        r.raise_for_status()
        match = re.search(r'data-app-data="([^"]+)"', r.text)
        if not match:
            return False, "Не удалось получить csrf-token чата."

        app_data = json.loads(html.unescape(match.group(1)))
        csrf_token = app_data.get("csrf-token")
        user_id = app_data.get("userId")
        if not csrf_token or not user_id:
            return False, "Сессия FunPay не авторизована."

        # node_id из URL /chat/?node=... — это ID чата.
        # data-tag — служебный тег Runner, а не идентификатор чата.
        chat_node = str(node_id)
        objects = [{"type": "chat_node", "id": chat_node, "tag": "00000000",
                    "data": {"node": chat_node, "last_message": -1, "content": ""}}]
        request_action = {"action": "chat_message",
                          "data": {"node": chat_node, "last_message": -1, "content": text}}
        payload = {"objects": json.dumps(objects), "request": json.dumps(request_action),
                   "csrf_token": csrf_token}
        ajax_headers = {"X-Requested-With": "XMLHttpRequest", "Origin": "https://funpay.com",
                        "Referer": f"https://funpay.com/chat/?node={node_id}"}

        resp = s.post("https://funpay.com/runner/", data=payload, headers=ajax_headers, timeout=15)
        resp.raise_for_status()
        res_json = resp.json()
        response_data = res_json.get("response")
        if isinstance(response_data, dict) and not response_data.get("error"):
            # Persist only a one-way fingerprint, never the operator's reply text.
            signature = "sha256:" + message_signature("me", text)

            def remember_reply(config):
                seen = config.setdefault("seen_msgs", {})
                seen[str(node_id)] = signature

            update_funpay_config(remember_reply)
            return True, "Сообщение доставлено!"
        return False, "FunPay не подтвердил отправку ответа. Проверь состояние переписки вручную."
    except Exception as e:
        logging.warning(
            "FunPay reply failed for node %s (%s)", node_id, type(e).__name__
        )
        return False, f"Ошибка отправки в FunPay ({type(e).__name__})."

from order_parser import (detect_order_sets_and_quantity, is_funpay_completion_notification,
                          is_funpay_refund_notification, is_paid_order_notification)
from funpay_orders import count_reserved_sets, count_sold_sets, reservation_assets_are_unique
from services.funpay_service import (compact_funpay_text, collect_consumed_asset_ids, collect_consumed_asset_ids_by_steamid, consume_reserved_assets, download_text_attachment, extract_order_number, extract_steam_trade_url, extract_text_attachment_href, filter_reserved_assets, find_open_order_for_chat, funpay_cold_start_blockers, funpay_input_signature, inventory_cache_freshness_error, open_orders_for_chat, parse_funpay_history_payload, payment_key, register_payment, message_signature, restore_reserved_assets, summarize_funpay_chat_diagnostics, voucher_redemption_block_reason, voucher_reset_block_reason)
from sales_analytics import format_sales_summary, summarize_sales
from inventory_stock_adapter import stock_from_inventory_cache
from playerok_orders import (
    enqueue_pending_notification,
    list_pending_notifications,
    load_orders as load_playerok_orders,
    mark_trade_url_received,
    playerok_notification_id,
    save_orders as save_playerok_orders,
    summarize_orders,
    upsert_deal,
)
from playerok_notifications import drain_pending_notifications
from playerok_monitor import PlayerokMonitor
from services.playerok_credentials import получить_доступ_playerok, playerok_настроен
from system_status import (
    КомпонентСостояния,
    Состояние,
    СводкаОчереди,
    компонент_playerok,
    подпись_состояния_playerok,
    собрать_снимок,
    собрать_снимок_магазина,
)
from local_system_status import компоненты_локальной_инфраструктуры
from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    прочитать_заказы_панели,
    прочитать_историю_заказа,
    прочитать_историю_операций_склада,
    прочитать_последние_действия_ядра,
    прочитать_остатки_склада,
    прочитать_резервы_профилей_steam,
    прочитать_сводку_заказов,
    прочитать_сводку_склада,
    прочитать_события_на_проверке,
    прочитать_события_очереди,
)
from heartbeat import записать_heartbeat
from runtime.health_service import HeartbeatService
from runtime.update_service import build_update_available_message, parse_update_status
from ai_consultant import проанализировать
from supplier_http import (
    HTTPПоставщикТолькоЧтение,
    LittleFoxПоставщикТолькоЧтение,
    безопасное_описание,
    настройки_из_окружения,
    настройки_поставщиков_из_окружения,
)
from supplier_model import СостояниеКаталога
from notifications import отправить_телеграм
from dataclasses import replace as replace_product
from product_model import Product
from product_catalog import (
    load_catalog, remove_product, save_catalog, set_funpay_lot_binding,
    set_funpay_units_binding, set_playerok_item_binding, set_playerok_units_binding,
    update_product, upsert_product,
)
from services.marketplace_order_adapter import разрешить_и_проецировать_playerok_заказ
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.playerok_inbox_worker import PlayerokInboxWorker
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from integrations.funpay_cardinal.steam_cart_bridge import (
    preview_catalog_mapping_for_order,
    read_order_event,
)
from profit_model import РасходыТовара
from pricing_model import ОграниченияЦены, РежимЦены, рассчитать_цену
from stock_thresholds import (load_stock_threshold_config, remove_stock_thresholds, save_stock_threshold_config, set_stock_thresholds, stock_thresholds_from_config)
from low_stock_alerts import load_low_stock_alert_state, plan_low_stock_alerts
from replenishment_preview import build_replenishment_preview
from demand_preview import build_demand_preview
from watchdog_status import build_watchdog_status
from financial_preview import build_financial_preview, build_financial_dashboard_period_snapshot, load_financial_records
from financial_expenses import format_store_expense_preview, load_financial_expenses
from inventory_turnover import build_inventory_turnover, format_inventory_turnover, load_turnover_inputs
from automation_pause import КонтекстПаузы
from automation_status import build_automation_status
from market_preview import build_market_dashboard_snapshot, build_market_preview
from pricing_dashboard import build_pricing_dashboard_snapshot
from platform_pricing_preview import build_platform_pricing_preview
from plugin_preview import (
    build_installed_plugin_preview,
    build_plugin_preview,
    load_plugin_manifests,
)
from plugin_manager import прочитать_состояние_модулей
from services.plugin_staging import PluginStaging
from supplier_preview import build_supplier_comparison, load_supplier_candidates, supplier_comparison_report
from services.supplier_catalog_report import catalog_supplier_report
from services.supplier_mapping_store import SupplierMappingStore
from services.funpay_reviewed_bindings import FunPayReviewedBindings
from services.playerok_reviewed_quantities import (
    PlayerokReviewedQuantities, повторить_сверку_подтверждённой_сделки_playerok,
)
from services.playerok_deal_reader import (
    поставщик_подтверждённого_количества_playerok, поставщик_сверки_возврата_playerok,
)
from services.funpay_attestation_review import поставщик_проверки_аттестации_funpay
from services.supplier_catalog_staging import ConfiguredSupplierCatalogs
from admin_help import build_admin_help_text
from purchase_preview_text import build_purchase_preview, load_purchase_candidates
from storefront_preview import (
    build_product_detail,
    build_storefront_preview,
    select_storefront_products,
)

def load_funpay_orders():
    """Load the FunPay order ledger fail-closed; never replace corruption with an empty ledger."""
    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        os.stat(FP_ORDERS_FILE)
    except FileNotFoundError as exc:
        if os.path.lexists(FP_ORDERS_FILE):
            raise ValueError("Invalid FunPay order ledger; processing is blocked.") from exc
        return {"orders": {}}
    except OSError as exc:
        raise ValueError("Invalid FunPay order ledger; processing is blocked.") from exc

    try:
        with open(FP_ORDERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=reject_duplicate_json_keys)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("Invalid FunPay order ledger; processing is blocked.") from exc

    if not isinstance(data, dict) or not isinstance(data.get("orders"), dict):
        raise ValueError("Invalid FunPay order ledger structure; processing is blocked.")

    for order_key, record in data["orders"].items():
        if not isinstance(record, dict):
            raise ValueError("Invalid FunPay order record; processing is blocked.")
        stored_key = record.get("key")
        if stored_key is not None and stored_key != order_key:
            raise ValueError("Mismatched FunPay order key; processing is blocked.")
        order_number = record.get("funpay_order_number")
        if order_number is not None and (
            not isinstance(order_number, str)
            or not order_number.strip()
            or order_key != f"fp-order-{order_number.strip().upper()}"
        ):
            raise ValueError("Mismatched FunPay order number; processing is blocked.")

    if not reservation_assets_are_unique(data):
        raise ValueError("Invalid or duplicate FunPay asset reservation; processing is blocked.")

    if not isinstance(data.get("refunds", {}), dict):
        raise ValueError("Invalid FunPay refund index; processing is blocked.")

    if not isinstance(data.get("terminal_order_keys", {}), dict):
        raise ValueError("Invalid FunPay terminal order index; processing is blocked.")

    return data


def get_funpay_delivery_policy():
    """Use a Steam trade URL in chat text or one validated FunPay-hosted text attachment."""
    cfg = load_json(FP_CONFIG_FILE, {})
    if not isinstance(cfg, dict):
        return {
            "input_mode": "chat_only",
            "allow_chat_trade_url": False,
            "auto_delivery": False,
        }
    return {
        "input_mode": "chat_only",
        "allow_chat_trade_url": cfg.get("allow_chat_trade_url", True) is True,
        "auto_delivery": cfg.get("auto_delivery_funpay", False) is True,
    }


def migrate_funpay_delivery_config():
    """Enable the custom chat-based workflow, without touching FunPay's own site toggle."""
    def migrate(config):
        try:
            workflow_version = int(config.get("funpay_workflow_version", 0) or 0)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("FunPay workflow version is invalid; migration refused.") from exc
        if workflow_version < 0 or workflow_version != config.get("funpay_workflow_version", 0):
            raise ValueError("FunPay workflow version is invalid; migration refused.")

        changed = False
        if config.get("delivery_input_mode") != "chat_only":
            config["delivery_input_mode"] = "chat_only"
            changed = True
        # Set safe defaults only when the options have never been configured.
        # Never force an administrator's explicit OFF choice back to ON at startup.
        if "allow_chat_trade_url" not in config:
            config["allow_chat_trade_url"] = True
            changed = True
        # Safety release gate: pause custom delivery once on the first startup
        # with workflow v4, until a controlled end-to-end test has passed.
        if workflow_version < 4:
            config["auto_delivery_funpay"] = False
            config["funpay_workflow_version"] = 4
            changed = True
        return changed

    update_funpay_config(migrate)


def recover_interrupted_funpay_deliveries():
    """Quarantine interrupted Steam requests; never retry an ambiguous POST."""
    changed_keys = []
    recovered_order_keys = []
    persistence_errors = []
    with funpay_orders_lock:
        data = load_funpay_orders()
        for key, record in data["orders"].items():
            if isinstance(record, dict) and record.get("status") == "sending":
                record["status"] = "delivery_uncertain"
                record["updated_at"] = int(time.time())
                record.setdefault("notes", []).append(
                    "Бот перезапустился во время отправки Steam-предложения; повторная отправка заблокирована во избежание дубля."
                )
                changed_keys.append(key)
                recovered_order_keys.append(key)
        if changed_keys:
            try:
                save_json(FP_ORDERS_FILE, data)
            except Exception as exc:
                persistence_errors.append("FunPay order ledger")
                logging.error(
                    "Could not persist interrupted FunPay delivery recovery (%s)",
                    type(exc).__name__,
                )
            else:
                for key in recovered_order_keys:
                    log_funpay_audit(
                        key, "recovery", "sending", "recover_interrupted_delivery", "delivery_uncertain"
                    )

    with delivery_lock:
        db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
        voucher_changes = False
        for code, voucher in db.get("vouchers", {}).items():
            if isinstance(voucher, dict) and voucher.get("delivery_state") == "sending":
                voucher["delivery_state"] = "uncertain"
                voucher["delivery_error"] = "Бот перезапустился во время запроса; проверь историю Steam вручную."
                voucher_changes = True
                changed_keys.append("voucher delivery")
        if voucher_changes:
            try:
                save_json(DB_FILE, db)
            except Exception as exc:
                persistence_errors.append("voucher ledger")
                logging.error(
                    "Could not persist interrupted voucher recovery (%s)",
                    type(exc).__name__,
                )

    if changed_keys and db.get("admin_id"):
        persistence_notice = (
            " Сохранение recovery не подтверждено для: " + ", ".join(persistence_errors)
            + ". Повторная отправка заблокирована; сверь журнал и Steam вручную."
            if persistence_errors else ""
        )
        bot.send_message(
            db["admin_id"],
            "⚠️ После перезапуска обнаружены операции с неопределённым результатом Steam: "
            + ", ".join(changed_keys[:8])
            + ". Проверь историю предложений Steam вручную. Автоматический повтор заблокирован."
            + persistence_notice
        )


def restore_reservation_to_cache(reservation):
    """Atomically validate and restore a complete reservation after verified return."""
    with delivery_lock:
        cache = load_json(CACHE_FILE, {})
        restored_cache = restore_reserved_assets(cache, reservation)
        if restored_cache is None:
            logging.error(
                "Refusing to restore malformed/incomplete FunPay reservation; cache unchanged."
            )
            return False
        save_json(CACHE_FILE, restored_cache)
    return True


def consume_reservation_from_cache(reservation):
    """Durably remove sold reservation IDs before clearing their ledger hold."""
    with delivery_lock:
        cache = load_json(CACHE_FILE, {})
        consumed_cache = consume_reserved_assets(cache, reservation)
        if consumed_cache is None:
            logging.error("Refusing to consume malformed FunPay reservation from cache.")
            return False
        try:
            save_json(CACHE_FILE, consumed_cache)
        except Exception as exc:
            logging.error("Could not persist consumed FunPay assets (%s)", type(exc).__name__)
            return False
    return True


def record_consumed_asset_ids(order, reservation):
    """Keep sold Steam asset IDs as tombstones against later stale snapshots."""
    if not isinstance(order, dict) or not isinstance(reservation, dict):
        return False
    asset_ids = reservation.get("asset_ids")
    previous = order.get("consumed_asset_ids", [])
    owner = reservation.get("steamid64")
    if owner is not None:
        try:
            from services.steam_offer_service import normalize_steam_account_id
            owner_key = normalize_steam_account_id(owner)
            previous_owner = order.get("consumed_steamid64")
            previous_owner_key = normalize_steam_account_id(previous_owner) if previous_owner is not None else ""
        except (TypeError, ValueError):
            return False
        if not owner_key or (previous and previous_owner_key != owner_key):
            return False
    if (
        not isinstance(asset_ids, list)
        or not asset_ids
        or not isinstance(previous, list)
        or any(not str(value).isascii() or not str(value).isdigit() for value in asset_ids + previous)
        or len({str(value) for value in asset_ids}) != len(asset_ids)
        or len({str(value) for value in previous}) != len(previous)
    ):
        return False
    order["consumed_asset_ids"] = list(dict.fromkeys(
        [str(value) for value in previous] + [str(value) for value in asset_ids]
    ))
    if owner is not None:
        order["consumed_steamid64"] = str(owner)
    return True


def reserve_funpay_order(record, ledger_data=None):
    """Reserve exact card asset IDs once, journal them first, then update the cache."""
    with delivery_lock:
        order_id = record.get("key") or record.get("funpay_order_number")
        state_before = record.get("status")
        if record.get("reservation"):
            log_funpay_audit(order_id, "reservation", state_before, "reserve", "already_reserved")
            return True, "Резерв уже существует."
        asset_ids, cache_bundle, err = pick_cards_for_sets(record["sets_total"])
        if err:
            record["status"] = "review"
            record.setdefault("notes", []).append(f"Резерв не создан: {err}")
            record["updated_at"] = int(time.time())
            log_funpay_audit(order_id, "reservation", state_before, "reserve", "failed", "reservation_failed")
            return False, err
        updated_cache, picked_games_info, asset_locations = cache_bundle
        steamid64 = updated_cache.get("steamid64") if isinstance(updated_cache, dict) else None
        record["reservation"] = {
            "asset_ids": asset_ids,
            "steamid64": steamid64,
            "asset_locations": asset_locations,
            "picked_games": picked_games_info,
            "created_at": int(time.time()),
        }
        record["status"] = "reserved"
        record["updated_at"] = int(time.time())
        # Journal the exact asset reservation before changing the cache on disk.
        if ledger_data is not None:
            save_json(FP_ORDERS_FILE, ledger_data)
        save_json(CACHE_FILE, updated_cache)
        log_funpay_audit(order_id, "reservation", state_before, "reserve", "reserved")
        return True, "Карточки зарезервированы."


def register_funpay_payment(node_id, buyer, text, sets_per_item, quantity):
    """Create an idempotent paid order unless FunPay has already refunded it."""
    order_number = extract_order_number(text)
    with funpay_orders_lock:
        data = load_funpay_orders()
        refunds = data.get("refunds")
        if not isinstance(refunds, dict):
            refunds = {}
            data["refunds"] = refunds
        if order_number and str(order_number).upper() in refunds:
            logging.info(
                "Ignoring replayed paid event for already-refunded FunPay order %s.",
                str(order_number).upper(),
            )
            log_funpay_audit(
                f"fp-order-{str(order_number).upper()}",
                "payment",
                "refunded",
                "register_payment",
                "ignored_replay",
            )
            return None, False

        computed_payment_key = payment_key(str(node_id), text)
        terminal_order_keys = data.get("terminal_order_keys", {})
        if computed_payment_key in terminal_order_keys:
            log_funpay_audit(
                computed_payment_key,
                "payment",
                terminal_order_keys.get(computed_payment_key),
                "register_payment",
                "ignored_replay",
            )
            return None, False

        existing_record = data["orders"].get(computed_payment_key) if computed_payment_key else None
        state_before = existing_record.get("status") if isinstance(existing_record, dict) else None
        record, created = register_payment(
            data["orders"], node_id=str(node_id), buyer=buyer, text=text,
            sets_per_item=sets_per_item, quantity=quantity,
        )
        if created and order_number:
            from services.funpay_core_outbox import пометить_событие_funpay
            пометить_событие_funpay(data, str(order_number).upper(), "order_paid")
        # Persist even when the order already existed: a verified repeat alert may
        # safely move an unfulfilled order to the current FunPay chat node.
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(
            record.get("key") if isinstance(record, dict) else order_number,
            "payment",
            state_before,
            "register_payment",
            "created" if created else "existing",
        )
        # A crash may occur after the initial ledger write but before reservation.
        # Repeated payment notifications can safely resume only this untouched state.
        if record.get("status") == "awaiting_input" and not record.get("reservation"):
            reserve_funpay_order(record, data)
            save_json(FP_ORDERS_FILE, data)
        return record, created


def register_funpay_completion(node_id, text):
    """Reconcile an authenticated buyer confirmation without restoring sold stock."""
    order_number = extract_order_number(text)
    if not order_number:
        return "unmatched", None
    order_number = str(order_number).upper()
    order_key = f"fp-order-{order_number}"
    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data["orders"].get(order_key)
        if not isinstance(record, dict):
            log_funpay_audit(order_key, "completion", None, "register_completion", "unmatched", "order_not_found")
            return "unmatched", None
        state_before = record.get("status")
        if not record.get("node_id") or str(record.get("node_id")) != str(node_id):
            log_funpay_audit(
                order_key, "completion", state_before, "register_completion", "blocked", "chat_mismatch"
            )
            return "blocked", record
        if record.get("funpay_refunded") or state_before in {"refunded", "refund_review"}:
            log_funpay_audit(order_key, "completion", state_before, "register_completion", "blocked", "refunded_order")
            return "blocked", record
        if state_before == "completed" and record.get("reservation") is None:
            return "duplicate", record
        if state_before == "completion_review" and record.get("funpay_completed"):
            return "duplicate", record
        trade_partner = normalize_steam_account_id(record.get("steam_trade_partner_id"))
        recipient_verification = record.get("steam_recipient_verification")
        expected_partner = normalize_steam_account_id(record.get("expected_steam_partner_id"))
        recipient_verified = (
            bool(expected_partner)
            and record.get("manual_review_reason") not in {"wrong_recipient", "recipient_unverified"}
            and expected_partner == trade_partner
            and isinstance(recipient_verification, dict)
            and recipient_verification.get("source") == "pre_send"
            and normalize_steam_account_id(recipient_verification.get("expected_partner_id")) == expected_partner
            and normalize_steam_account_id(recipient_verification.get("trade_partner_id")) == trade_partner
        )
        if not recipient_verified:
            record["status"] = "completion_review"
            record["funpay_completed"] = True
            record["completion_notification_at"] = int(time.time())
            record["updated_at"] = int(time.time())
            record["manual_review_reason"] = "recipient_unverified"
            record.setdefault("notes", []).append(
                "FunPay подтвердил выполнение, но pre-send recipient authorization отсутствует; резерв сохранён для ручной проверки."
            )
            save_json(FP_ORDERS_FILE, data)
            log_funpay_audit(order_key, "completion", state_before, "register_completion", "manual_review", "recipient_unverified")
            return "manual_review", record
        # A buyer confirmation proves the FunPay side only. Do not silently
        # release a reservation when this process has no evidence that Steam
        # delivery was created; that case needs reconciliation.
        delivery_states = {"offer_sent", "offer_pending_confirmation", "completed"}
        if state_before not in delivery_states and not record.get("steam_trade_offer_id"):
            record["status"] = "completion_review"
            record["funpay_completed"] = True
            record["completion_notification_at"] = int(time.time())
            record["updated_at"] = int(time.time())
            record.setdefault("notes", []).append(
                "FunPay подтвердил выполнение, но журнал не содержит подтверждения Steam-выдачи; резерв сохранён для ручной сверки."
            )
            save_json(FP_ORDERS_FILE, data)
            log_funpay_audit(order_key, "completion", state_before, "register_completion", "manual_review", "steam_delivery_unproven")
            return "manual_review", record
        reservation = record.get("reservation")
        if not consume_reservation_from_cache(reservation) or not record_consumed_asset_ids(record, reservation):
            record["status"] = "completion_review"
            record["funpay_completed"] = True
            record["manual_review_reason"] = "cache_reconcile_failed"
            record["completion_notification_at"] = int(time.time())
            record["updated_at"] = int(time.time())
            record.setdefault("notes", []).append(
                "FunPay подтвердил выполнение, но проданные asset ID не удалось надёжно удалить из кэша; резерв сохранён для ручной проверки."
            )
            save_json(FP_ORDERS_FILE, data)
            log_funpay_audit(order_key, "completion", state_before, "register_completion", "manual_review", "cache_reconcile_failed")
            return "manual_review", record
        record["status"] = "completed"
        record["reservation"] = None
        record["funpay_completed"] = True
        record["completion_notification_at"] = int(time.time())
        record["updated_at"] = int(time.time())
        record.setdefault("notes", []).append(
            "FunPay подтвердил выполнение заказа покупателем; резерв закрыт как проданный."
        )
        data.setdefault("terminal_order_keys", {})[order_key] = "completed"
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(order_key, "completion", state_before, "register_completion", "completed")
        return "completed", record


def register_funpay_refund(node_id, text):
    """Apply a verified FunPay refund by exact order ID and safely restore unused stock."""
    order_number = extract_order_number(text)
    if not order_number:
        return "unmatched", None

    order_number = str(order_number).upper()
    with funpay_orders_lock:
        data = load_funpay_orders()
        refunds = data.get("refunds")
        if not isinstance(refunds, dict):
            refunds = {}
            data["refunds"] = refunds
        refund_key = f"fp-order-{order_number}"
        terminal_order_keys = data.get("terminal_order_keys", {})
        if terminal_order_keys.get(refund_key) == "refunded":
            log_funpay_audit(
                refund_key, "refund", "refunded", "register_refund", "duplicate"
            )
            return "duplicate", None

        record = data["orders"].get(refund_key)
        state_before = record.get("status") if isinstance(record, dict) else None

        if isinstance(record, dict) and (
            not record.get("node_id") or str(record.get("node_id")) != str(node_id)
        ):
            log_funpay_audit(
                refund_key, "refund", state_before, "register_refund", "blocked", "chat_mismatch"
            )
            return "blocked", record

        if order_number in refunds:
            log_funpay_audit(
                refund_key, "refund", state_before, "register_refund", "duplicate"
            )
            return "duplicate", record if isinstance(record, dict) else None

        if record and (record.get("funpay_refunded") or record.get("status") == "refunded"):
            refunds[order_number] = {
                "node_id": str(node_id),
                "refunded_at": int(time.time()),
            }
            from services.funpay_core_outbox import пометить_событие_funpay
            пометить_событие_funpay(data, order_number, "order_refunded")
            save_json(FP_ORDERS_FILE, data)
            return "duplicate", record

        now = int(time.time())
        refunds[order_number] = {
            "node_id": str(node_id),
            "refunded_at": now,
        }
        from services.funpay_core_outbox import пометить_событие_funpay
        пометить_событие_funpay(data, order_number, "order_refunded")
        if not isinstance(record, dict):
            save_json(FP_ORDERS_FILE, data)
            log_funpay_audit(refund_key, "refund", None, "register_refund", "unmatched", "order_not_found")
            return "unmatched", None

        record["funpay_refunded"] = True
        record["refund_notification_at"] = now
        record["updated_at"] = now

        # Once a Steam offer exists, or a request was interrupted/uncertain, the
        # cards may already have left the account. Keep the reservation and require
        # manual reconciliation instead of restoring potentially delivered assets.
        unsafe_statuses = {
            "sending", "delivery_uncertain", "completion_review", "offer_sent",
            "offer_pending_confirmation", "completed",
        }
        if record.get("steam_trade_offer_id") or record.get("status") in unsafe_statuses:
            record["status"] = "refund_review"
            record.setdefault("notes", []).append(
                "FunPay сообщил о возврате после начала/создания Steam-предложения. "
                "Резерв сохранён; требуется ручная сверка Steam и FunPay."
            )
            save_json(FP_ORDERS_FILE, data)
            log_funpay_audit(refund_key, "refund", state_before, "register_refund", "manual_review", "unsafe_refund_state")
            return "manual_review", record

        reservation = record.get("reservation")
        if isinstance(reservation, dict):
            if not restore_reservation_to_cache(reservation):
                record["status"] = "refund_review"
                record.setdefault("notes", []).append(
                    "FunPay сообщил о возврате, но резерв не удалось безопасно вернуть в кэш. "
                    "Резерв сохранён для ручной проверки."
                )
                save_json(FP_ORDERS_FILE, data)
                log_funpay_audit(refund_key, "refund", state_before, "register_refund", "manual_review", "reservation_restore_failed")
                return "manual_review", record
            record["reservation"] = None

        record["status"] = "refunded"
        record.setdefault("notes", []).append(
            "Получено системное уведомление FunPay о возврате; резерв безопасно снят."
        )
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(refund_key, "refund", state_before, "register_refund", "refunded")
        return "refunded", record


def record_funpay_buyer_input(
    node_id,
    trade_url,
    input_kind,
    selected_order_key=None,
    *,
    explicit_test_authorization=False,
):
    """Safely bind a validated Steam URL to exactly one paid FunPay order and send once."""
    normalized_url = extract_steam_trade_url(trade_url)
    if not normalized_url:
        return None, "invalid_url", "Не удалось выделить ровно одну корректную Steam trade-ссылку."
    partner_marker = "partner="
    partner_start = normalized_url.find(partner_marker)
    trade_partner_id = ""
    if partner_start >= 0:
        trade_partner_id = normalize_steam_account_id(
            normalized_url[partner_start + len(partner_marker):].split("&", 1)[0]
        )
    if not trade_partner_id:
        return None, "invalid_url", "Steam trade-ссылка не содержит корректный ID покупателя."

    policy = get_funpay_delivery_policy()
    # Keep normal chat-driven auto-delivery disabled by policy, but allow the
    # explicitly authorised one-order acceptance run.  This flag is supplied
    # only by the owner-controlled test path and never enables background
    # delivery or changes the persisted policy.
    if not policy["allow_chat_trade_url"] or (
        not policy["auto_delivery"] and not explicit_test_authorization
    ):
        return None, "disabled", "Автовыдача отключена настройкой FunPay; заказ оставлен без изменений."

    with funpay_orders_lock:
        data = load_funpay_orders()
        if selected_order_key is not None:
            record = data["orders"].get(str(selected_order_key))
            if not isinstance(record, dict) or str(record.get("node_id")) != str(node_id):
                return None, "unmatched", "Выбранный заказ больше не привязан к этому чату."
            if record.get("status") not in {
                "awaiting_input", "input_received", "reserved", "review",
                "retry_required", "sending", "delivery_uncertain", "refund_review",
            }:
                return record, "duplicate", "Выбранный заказ уже закрыт."
        else:
            record = find_open_order_for_chat(data["orders"], node_id)
        if not record:
            if selected_order_key is not None:
                return None, "unmatched", "Выбранный заказ больше не доступен."
            candidates = open_orders_for_chat(data["orders"], node_id)
            if len(candidates) > 1:
                logging.warning(
                    "FunPay trade URL is ambiguous: node=%s; candidate_orders=%s",
                    node_id,
                    [
                        (str(item.get("funpay_order_number") or item.get("key")), str(item.get("status")))
                        for item in candidates
                    ],
                )
                return None, "ambiguous", "В этом чате несколько активных заказов."
            logging.warning(
                "FunPay trade URL has no matching paid order: node=%s; total_orders=%s; statuses=%s",
                node_id,
                len(data["orders"]),
                sorted({
                    str(item.get("status"))
                    for item in data["orders"].values()
                    if isinstance(item, dict)
                }),
            )
            return None, "unmatched", "Не найден единственный подходящий оплаченный заказ."

        raw_order_number = record.get("funpay_order_number")
        order_number = raw_order_number.strip().upper() if isinstance(raw_order_number, str) else ""
        order_key = str(record.get("key") or "")
        if (
            order_key.startswith("fp-chat-")
            or record.get("manual_review_reason") == "missing_order_number"
            or (
                order_number
                and (
                    not order_number.isascii()
                    or not order_number.isalnum()
                    or not 4 <= len(order_number) <= 24
                    or order_key != f"fp-order-{order_number}"
                )
            )
        ):
            return record, "unmatched", (
                "Нет устойчивого номера FunPay, связанного с записью заказа; "
                "Steam-отправка заблокирована до ручной проверки."
            )

        if record.get("funpay_refunded") or record.get("status") in {"refunded", "refund_review"}:
            return record, "refunded", "Заказ возвращён или требует ручной проверки после возврата; Steam-отправка заблокирована."

        if record.get("steam_trade_offer_id") or record.get("status") in {
            "offer_sent", "offer_pending_confirmation", "completed", "cancelled"
        }:
            return record, "duplicate", "У заказа уже есть Steam-предложение или он закрыт."

        if record.get("status") == "sending":
            log_funpay_audit(record.get("key"), "delivery", "sending", "send_trade_offer", "blocked_duplicate")
            return record, "in_progress", "Заказ уже обрабатывается; повторная отправка не выполняется."
        if record.get("status") == "delivery_uncertain":
            log_funpay_audit(record.get("key"), "delivery", "delivery_uncertain", "send_trade_offer", "blocked_uncertain")
            return record, "uncertain", "Результат предыдущей попытки неизвестен; повторная отправка заблокирована."
        if record.get("payment_terms_mismatch"):
            return record, "review", (
                "Повторные уведомления FunPay расходятся по условиям заказа. "
                "Выдача заблокирована до ручной сверки; существующий резерв сохранён."
            )
        raw_expected_partner = record.get("expected_steam_partner_id")
        expected_partner = normalize_steam_account_id(raw_expected_partner)
        if raw_expected_partner not in (None, "") and not expected_partner:
            return record, "recipient_unverified", (
                "В заказе сохранён некорректный expected Steam ID; выдача остановлена, резерв не изменён."
            )
        if expected_partner and expected_partner != trade_partner_id:
            recipient_state_before = record.get("status")
            record["status"] = "review"
            record["steam_trade_partner_id"] = trade_partner_id
            record["input_kind"] = input_kind
            record["input_received_at"] = int(time.time())
            record["manual_review_reason"] = "wrong_recipient"
            record["updated_at"] = int(time.time())
            record.setdefault("notes", []).append(
                "Trade URL покупателя не совпал с независимо заданным Steam ID; отправка не выполнялась, резерв сохранён."
            )
            save_json(FP_ORDERS_FILE, data)
            log_funpay_audit(
                order_key, "recipient_verification", recipient_state_before, "check_buyer_trade_url",
                "manual_review", "wrong_recipient", source="funpay_buyer_input",
            )
            return record, "wrong_recipient", "Steam ID из Trade URL не совпал с ожидаемым; выдача остановлена, резерв сохранён."
        if record.get("manual_review_reason") == "unsupported_quantity":
            return record, "review", (
                "Количество заказа превышает предел автоматической выдачи или не распознано. "
                "Резерв не создавался; проверь заказ вручную."
            )
        if (
            record.get("manual_review_reason") in {"wrong_recipient", "recipient_unverified"}
            and not normalize_steam_account_id(record.get("expected_steam_partner_id"))
        ):
            return record, "recipient_unverified", (
                "Независимый ожидаемый Steam ID не подтверждён. Новая trade-ссылка не снимет блокировку; "
                "нужна ручная проверка получателя. Резерв сохранён."
            )
        if record.get("manual_review_reason") in {"wrong_recipient", "recipient_unverified"}:
            record.pop("manual_review_reason", None)

        if not expected_partner:
            return record, "recipient_unverified", (
                "Независимый ожидаемый Steam ID не подтверждён. Trade URL сам по себе "
                "не подтверждает получателя; выдача остановлена, резерв сохранён."
            )
        record.pop("recipient_authorization", None)

        if not record.get("reservation"):
            reserved, reserve_message = reserve_funpay_order(record, data)
            if not reserved or not record.get("reservation"):
                record["status"] = "review"
                record["updated_at"] = int(time.time())
                save_json(FP_ORDERS_FILE, data)
                return record, "no_stock", reserve_message

        reservation = record.get("reservation") or {}
        asset_ids = [str(value) for value in reservation.get("asset_ids", []) if str(value)]
        if not asset_ids:
            record["status"] = "review"
            record["updated_at"] = int(time.time())
            record.setdefault("notes", []).append("Резерв пуст: Steam-предложение не создавалось.")
            save_json(FP_ORDERS_FILE, data)
            return record, "no_stock", "В резерве не оказалось карточек."

        order_key = str(record.get("key") or "")
        order_label = str(record.get("funpay_order_number") or order_key)
        state_before_delivery = record.get("status")
        record["status"] = "sending"
        record["input_kind"] = input_kind
        record["steam_trade_partner_id"] = trade_partner_id
        record["input_received_at"] = int(time.time())
        record["delivery_attempt_started_at"] = int(time.time())
        record["delivery_attempts"] = int(record.get("delivery_attempts", 0)) + 1
        record["updated_at"] = int(time.time())
        record.setdefault("notes", []).append(
            f"Начата отправка Steam-предложения по входу {input_kind}; ссылка не сохраняется в журнале."
        )
        save_json(FP_ORDERS_FILE, data)

    результат_риска, _просмотр = оценить_реальную_выдачу(
        {**record, "status": state_before_delivery},
        ссылка_проверена=True,
        авторизован=bool(policy["auto_delivery"] or explicit_test_authorization),
        разрешение_оператора=bool(policy["auto_delivery"] or explicit_test_authorization),
    )
    if результат_риска.решение.value != "разрешить":
        with funpay_orders_lock:
            data = load_funpay_orders()
            record = data["orders"].get(order_key)
            if isinstance(record, dict):
                if record.get("status") != "sending" or record.get("funpay_refunded"):
                    result = "refunded" if record.get("funpay_refunded") or record.get("status") in {"refunded", "refund_review"} else "uncertain"
                    return record, result, "Состояние заказа изменилось во время проверки; Steam-отправка не выполнялась."
                record["status"] = state_before_delivery
                record["updated_at"] = int(time.time())
                record.setdefault("notes", []).append(
                    f"Реальная Steam-выдача остановлена контролем риска: {результат_риска.причина}."
                )
                save_json(FP_ORDERS_FILE, data)
                log_funpay_audit(
                    order_key,
                    "delivery",
                    "sending",
                    "оценить_реальную_выдачу",
                    "blocked_risk",
                    результат_риска.причина,
                    source="funpay_risk",
                )
                return record, "blocked_risk", "Реальная Steam-выдача заблокирована контролем риска."

    # Risk assessment runs outside the ledger lock. Revalidate its state changes
    # before crossing the Steam POST boundary (for example, a refund may arrive).
    with funpay_orders_lock:
        data = load_funpay_orders()
        current_record = data["orders"].get(order_key)
        if not isinstance(current_record, dict):
            return None, "uncertain", "Запись заказа отсутствует перед Steam-отправкой; запрос не выполнялся."
        if current_record.get("funpay_refunded") or current_record.get("status") in {"refunded", "refund_review"}:
            return current_record, "refunded", "FunPay сообщил о возврате до Steam-отправки; запрос не выполнялся."
        if current_record.get("status") != "sending":
            return current_record, "uncertain", "Состояние заказа изменилось до Steam-отправки; запрос не выполнялся."

    trade_kwargs = {"authorization": {
        "source": "funpay",
        "order_key": order_key,
        "asset_ids": asset_ids,
        "expected_partner_id": record.get("expected_steam_partner_id"),
        "steamid64": record.get("reservation", {}).get("steamid64"),
        "recipient_source": "independent",
        "recipient_partner_id": trade_partner_id,
    }}
    try:
        outcome, result_message, offer_id = send_trade_offer(
            normalized_url, asset_ids, f"FunPay-{order_label}", **trade_kwargs
        )
    except Exception as exc:
        # Never retry after crossing the call boundary: an exception may occur
        # after Steam accepted the POST, so keep the outcome uncertain.
        outcome = "unknown"
        result_message = f"Внутренняя ошибка вызова Steam ({type(exc).__name__}); результат неясен."
        offer_id = None

    pre_send_recipient_verification = None
    if outcome in {"sent", "created_unconfirmed"}:
        expected_partner = normalize_steam_account_id(record.get("expected_steam_partner_id"))
        trade_partner = normalize_steam_account_id(record.get("steam_trade_partner_id"))
        if expected_partner and expected_partner == trade_partner:
            pre_send_recipient_verification = {
                "source": "pre_send",
                "expected_partner_id": expected_partner,
                "trade_partner_id": trade_partner,
                "verified_at": int(time.time()),
            }

    def persist_post_offer_result(result_data):
        try:
            save_json(FP_ORDERS_FILE, result_data)
            return True
        except Exception as first_error:
            if not offer_id or outcome not in {"sent", "created_unconfirmed"}:
                raise
            logging.warning(
                "FunPay offer result ledger write failed; retrying once for order %s (%s).",
                order_key,
                type(first_error).__name__,
            )
            try:
                save_json(FP_ORDERS_FILE, result_data)
                return True
            except Exception as retry_error:
                logging.error(
                    "FunPay offer result ledger retry failed for order %s (%s).",
                    order_key,
                    type(retry_error).__name__,
                )
                return False

    def audit_persisted_offer(result_status, error_code=None):
        try:
            log_funpay_audit(
                order_key,
                "delivery",
                state_before_delivery,
                "send_trade_offer",
                result_status,
                error_code,
                source="funpay_steam",
            )
        except Exception as audit_error:
            logging.error(
                "FunPay offer audit event failed after ledger persistence for order %s (%s).",
                order_key,
                type(audit_error).__name__,
            )
            return f"Аудит: ledger сохранён, но событие не записано ({type(audit_error).__name__})."
        return ""

    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data["orders"].get(order_key)
        if not isinstance(record, dict):
            logging.error("FunPay order %s disappeared while Steam offer was being sent.", order_key)
            return None, "uncertain", "Запись заказа не найдена после отправки; проверь Steam вручную."

        if record.get("status") == "refund_review" or record.get("funpay_refunded") is True:
            if offer_id and outcome in {"sent", "created_unconfirmed"}:
                record["steam_trade_offer_id"] = str(offer_id)
                record["steam_offer_confirmed"] = outcome == "sent"
                record["trade_offer_created_at"] = int(time.time())
                if pre_send_recipient_verification:
                    record["steam_recipient_verification"] = pre_send_recipient_verification
                if not persist_post_offer_result(data):
                    return record, "refunded", (
                        f"Steam вернул предложение #{offer_id}, но обновление ledger не удалось дважды. "
                        "Сохранённая запись refund_review осталась без Steam offer ID; требуется ручная сверка."
                    )
                audit_warning = audit_persisted_offer("refund_review_late_offer", "refund_race")
                if audit_warning:
                    return record, "refunded", (
                        "Результат Steam получен после возврата; нужна ручная сверка. " + audit_warning
                    )
            return record, "refunded", "Результат Steam получен после возврата; нужна ручная сверка."

        record["updated_at"] = int(time.time())
        record["last_delivery_message"] = str(result_message)[:350]
        audit_error = {
            "failed": "steam_rejected",
            "unknown": "steam_result_uncertain",
            "created_unconfirmed": "asf_confirmation_pending",
            "recipient_unverified": "recipient_not_independently_confirmed",
        }.get(outcome)
        if outcome == "sent":
            record["status"] = "offer_sent"
            record["steam_trade_offer_id"] = str(offer_id)
            record["steam_offer_confirmed"] = True
            record["trade_offer_created_at"] = int(time.time())
        elif outcome == "created_unconfirmed":
            # The offer exists: never retry its creation. ASF confirmation may still be pending.
            record["status"] = "offer_pending_confirmation"
            record["steam_trade_offer_id"] = str(offer_id)
            record["steam_offer_confirmed"] = False
            record["trade_offer_created_at"] = int(time.time())
            record.setdefault("notes", []).append("Steam создал предложение, но ASF не подтвердил автоматическое подтверждение.")
        elif outcome == "unknown":
            record["status"] = "delivery_uncertain"
            record.setdefault("notes", []).append(
                "Ответ Steam не позволил определить результат. Повторная отправка автоматически запрещена во избежание дублирования."
            )
        elif outcome == "recipient_unverified":
            record["status"] = "review"
            record["manual_review_reason"] = "recipient_unverified"
            record.setdefault("notes", []).append(
                "Отправка Steam остановлена до POST: независимый ожидаемый Steam ID не задан. Резерв сохранён."
            )
        else:
            # A definite rejection did not return a tradeofferid. Keep stock reserved
            # and allow the buyer to send corrected data; do not save the URL.
            record["status"] = "retry_required"
            record.setdefault("notes", []).append("Steam вернул отказ без ID предложения; резерв сохранён, повтор возможен после нового входа.")
        if outcome in {"sent", "created_unconfirmed"}:
            if pre_send_recipient_verification:
                record["steam_recipient_verification"] = pre_send_recipient_verification
            else:
                record["status"] = "delivery_uncertain"
                record["manual_review_reason"] = "recipient_unverified"
                record.setdefault("notes", []).append(
                    "Offer создан, но ledger не смог сохранить доказательство pre-send сверки получателя; резерв оставлен для ручной проверки."
                )
        if not persist_post_offer_result(data):
            record["status"] = "delivery_uncertain"
            record["manual_review_reason"] = "offer_result_persistence_failed"
            record.setdefault("notes", []).append(
                "Steam вернул offer ID, но два сохранения результата завершились ошибкой; сохранённая запись остаётся sending, повтор запрещён."
            )
            return record, "delivery_uncertain", (
                f"Steam вернул предложение #{offer_id}, но обе записи результата в ledger не удались. "
                "Сохранённая запись остаётся sending; повторная отправка заблокирована. Проверь Steam вручную."
            )
        audit_warning = audit_persisted_offer(record["status"], audit_error)
        if audit_warning:
            if record["status"] in {"offer_sent", "offer_pending_confirmation"}:
                return record, record["status"], audit_warning
            result_message = f"{result_message} {audit_warning}"
        return record, record["status"], result_message


MAX_FUNPAY_TEXT_ATTACHMENT_BYTES = 64 * 1024


def apply_reserved_assets_to_cache(cache_data, orders=None, vouchers=None, consumed_asset_ids=None):
    """Filter the current cache using persistent FunPay and voucher reservations."""
    ledger = None
    if orders is None:
        ledger = load_funpay_orders()
        orders = ledger.get("orders", {})
    if consumed_asset_ids is None:
        if ledger is None:
            ledger = load_funpay_orders()
        consumed_asset_ids = ledger.get("consumed_asset_ids", [])
    if vouchers is None:
        db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
        if not isinstance(db, dict) or not isinstance(db.get("vouchers"), dict):
            raise ValueError("Invalid voucher state; stock reservation projection is blocked.")
        vouchers = db["vouchers"]
    from services.steam_legacy_core_filter import исключить_занятые_ядром_steam
    legacy_cache = filter_reserved_assets(cache_data, orders, vouchers, consumed_asset_ids)
    return исключить_занятые_ядром_steam(legacy_cache, TRADING_CORE_DB_FILE)


def _queue_funpay_order_selection(admin_id, node_id, sender_name, trade_url, input_kind, candidates):
    """Keep a trade URL in memory only while an admin explicitly selects its order."""
    now = time.time()
    for token, pending in list(pending_funpay_input_selections.items()):
        if now - float(pending.get("created_at", 0) or 0) > 600:
            pending_funpay_input_selections.pop(token, None)

    if not candidates or len(candidates) > 8:
        bot.send_message(
            admin_id,
            f"⚠️ В чате FunPay #{node_id} несколько активных/неразрешённых операций. "
            "Автовыдача остановлена. Сначала сверь последние заказы и Steam-предложения вручную."
        )
        return

    blocking = [
        order for order in candidates
        if order.get("status") in {"sending", "delivery_uncertain", "refund_review"}
        or order.get("funpay_refunded")
    ]
    if blocking:
        bot.send_message(
            admin_id,
            f"⚠️ В чате FunPay #{node_id} есть отправка с неопределённым результатом "
            "или возврат. Автоматический выбор заказа запрещён; сначала проверь Steam/FunPay."
        )
        return

    token = uuid.uuid4().hex[:12]
    pending_funpay_input_selections[token] = {
        "admin_id": int(admin_id),
        "node_id": str(node_id),
        "sender_name": str(sender_name),
        "trade_url": trade_url,
        "input_kind": input_kind,
        "order_keys": [str(order.get("key")) for order in candidates],
        "created_at": now,
    }
    markup = types.InlineKeyboardMarkup(row_width=1)
    for index, order in enumerate(candidates):
        order_no = order.get("funpay_order_number") or order.get("key") or "без номера"
        sets_total = int(order.get("sets_total", 0) or 0)
        label = f"Заказ #{order_no} · {sets_total} сет."
        markup.add(
            types.InlineKeyboardButton(
                label[:60],
                callback_data=f"fporderselect:{token}:{index}",
            )
        )
    bot.send_message(
        admin_id,
        f"⚠️ В чате FunPay #{node_id} найдено несколько оплаченных заказов.\n"
        "Выбери заказ, к которому относится последняя trade-ссылка. "
        "Ссылка хранится только в памяти бота до 10 минут и не записывается в журнал.",
        reply_markup=markup,
    )


def _report_funpay_input_result(admin_id, node_id, input_record, input_result, detail, input_kind):
    def notify(text):
        text = re.sub(
            r"https?://steamcommunity\.com/tradeoffer/new/\?[^\s<]+",
            "[трейд-ссылка скрыта]", str(text), flags=re.IGNORECASE,
        )
        text = redact_text(text)
        text = "".join(char for char in text if char in "\n\t" or ord(char) >= 32)
        bot.send_message(admin_id, text[:3500])

    order_label = (
        (input_record.get("funpay_order_number") or input_record.get("key"))
        if input_record else f"чат #{node_id}"
    )
    if input_result == "offer_sent":
        audit_warning = detail if isinstance(detail, str) and detail.startswith("Аудит: ") else ""
        notify(
            f"✅ FunPay: Steam-предложение создано. Заказ: {order_label}. "
            f"Предложение Steam #{input_record.get('steam_trade_offer_id')}. "
            f"Источник: {input_kind}. Наборы: {input_record.get('sets_total')}. {audit_warning}"
        )
    elif input_result == "offer_pending_confirmation":
        audit_warning = detail if isinstance(detail, str) and detail.startswith("Аудит: ") else ""
        notify(
            f"⚠️ FunPay: предложение Steam #{input_record.get('steam_trade_offer_id')} создано "
            f"для заказа {order_label}, но ASF не подтвердил автоматическое подтверждение. "
            f"Не отправляю повторно; проверь подтверждения ASF/Steam вручную. {audit_warning}"
        )
    elif input_result == "delivery_uncertain":
        notify(
            f"🚨 FunPay: неопределённый результат Steam для заказа {order_label}. "
            f"{detail or 'Повторная отправка заблокирована во избежание дубля.'} "
            "Проверь историю предложений Steam вручную."
        )
    elif input_result == "recipient_unverified":
        notify(
            f"🚫 FunPay: Steam-отправка для заказа {order_label} заблокирована до POST: "
            "нет независимо подтверждённого ID получателя. Резерв сохранён. "
            "Новая trade-ссылка не поможет; требуется ручная проверка и подтверждение ID."
        )
    elif input_result == "retry_required":
        notify(
            f"⚠️ FunPay: Steam не создал предложение для заказа {order_label}. "
            f"Резерв сохранён. Причина: {detail} Пришли новую корректную ссылку после проверки."
        )
    elif input_result == "no_stock":
        notify(
            f"🚨 FunPay: недостаточно доступных карточек для заказа {order_label}. "
            f"Автообмен не выполнялся. {detail}"
        )
    elif input_result == "ambiguous":
        notify(
            f"⚠️ Для чата FunPay #{node_id} осталось несколько активных заказов. "
            "Без нового подтверждённого выбора отправка остановлена."
        )
    elif input_result == "review":
        notify(
            f"⚠️ FunPay: заказ {order_label} требует ручной проверки. {detail} "
            "Автоматическая выдача заблокирована."
        )
    elif input_result == "unmatched":
        notify(
            f"⚠️ В чате FunPay #{node_id} получена trade-ссылка, но её нельзя безопасно связать с заказом. "
            f"Причина: {detail or 'стабильный номер FunPay не подтверждён'}. "
            "Автоматическая выдача остановлена; нужна ручная проверка."
        )
    elif input_result == "refunded":
        notify(f"🚫 FunPay: {order_label}: {detail} Steam-отправка заблокирована.")
    elif input_result == "uncertain":
        notify(f"🚨 FunPay: {order_label}: {detail}")
    elif input_result == "disabled":
        notify(f"⚠️ FunPay: вход получен, но автовыдача отключена: {detail}")
    elif input_result == "invalid_url":
        notify(f"⚠️ FunPay: ссылка не прошла проверку: {detail}")
    elif input_result in {"in_progress", "duplicate"}:
        return


def _safe_funpay_sender_name(value):
    value = "".join(char for char in str(value or "") if char in "\n\t" or ord(char) >= 32)
    return compact_funpay_text(value, max_chars=120)


def _safe_html_text(value, limit=None):
    """Redact registered credentials before rendering untrusted text as HTML."""
    safe = redact_text(str(value))
    if isinstance(limit, int) and not isinstance(limit, bool) and limit >= 0:
        safe = safe[:limit]
    return html.escape(safe)


def _safe_funpay_buyer_text(value):
    value = re.sub(
        r"https?://steamcommunity\.com/tradeoffer/new/\?[^\s<]+",
        "[трейд-ссылка скрыта]", str(value or ""), flags=re.IGNORECASE,
    )
    return compact_funpay_text(redact_text(value), max_chars=900)


def _funpay_reply_markup(node_id):
    callback_data = f"fpreply_{node_id}"
    if len(callback_data.encode("utf-8")) > 64:
        return None
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("✍️ Ответить покупателю", callback_data=callback_data))
    return markup


def _log_funpay_exception(message, error):
    # Exception strings from HTTP clients may contain a full URL or query token.
    logging.error("%s (%s)", message, type(error).__name__)


def funpay_check_unread_chats():
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict):
        return
    admin_id = db.get("admin_id")
    if not admin_id:
        return

    s, cfg, err = get_fp_session()
    if err:
        return

    seen_msgs_value = cfg.get("seen_msgs", {})
    if "seen_msgs" in cfg and (
        not isinstance(seen_msgs_value, dict)
        or any(not isinstance(value, str) for value in seen_msgs_value.values())
    ):
        logging.warning("FunPay chat poll skipped: invalid seen_msgs state")
        return
    if "seen_input_events" in cfg and (
        not isinstance(cfg["seen_input_events"], dict)
        or any(not isinstance(value, str) for value in cfg["seen_input_events"].values())
    ):
        logging.warning("FunPay chat poll skipped: invalid seen_input_events state")
        return
    seen_msgs = seen_msgs_value
    first_run = "seen_msgs" not in cfg
    seen_inputs_value = cfg.get("seen_input_events", {})
    seen_input_events = seen_inputs_value

    try:
        r = s.get("https://funpay.com/chat/", timeout=15)
        r.raise_for_status()
        if "PHPSESSID" in s.cookies:
            fp_state["phpsessid"] = s.cookies["PHPSESSID"]

        blocks = r.text.split('<a href="https://funpay.com/chat/?node=')[1:]
        changed = False

        # Migrate old raw preview signatures to hashes so local config no longer
        # retains message text (which could include a trade URL).
        for old_node, old_signature in list(seen_msgs.items()):
            if isinstance(old_signature, str) and old_signature.startswith("sha256:v2:"):
                continue
            if isinstance(old_signature, str) and old_signature.startswith("sha256:"):
                # Preserve old hashes without retaining possibly sensitive chat text.
                # Historical read chats are baselined instead of replayed.
                seen_msgs[old_node] = "legacy:" + old_signature
            elif isinstance(old_signature, str) and ":" in old_signature:
                old_sender, old_preview = old_signature.split(":", 1)
                seen_msgs[old_node] = "legacy:" + message_signature(old_sender, old_preview)
            else:
                seen_msgs.pop(old_node, None)
            changed = True

        for b in blocks[:15]:
            node_m = re.match(r'(\d+)"\s+class="([^"]*)"', b)
            if not node_m:
                continue
            node_id = node_m.group(1)
            classes = node_m.group(2)

            name_m = re.search(r'<div class="media-user-name">\s*([^<]+?)\s*</div>', b)
            sender_name = html.unescape(name_m.group(1).strip()) if name_m else f"Диалог {node_id}"
            msg_m = re.search(r'<div class="contact-item-message">([\s\S]*?)</div>', b)
            msg_preview = html.unescape(re.sub(r'<[^>]+>', '', msg_m.group(1)).strip()) if msg_m else ""
            signature_block = re.sub(
                r'class=(["\'])(.*?)\1',
                lambda match: 'class=' + match.group(1) + " ".join(
                    token for token in match.group(2).split()
                    if token.lower() not in {"unread", "active", "selected"}
                ) + match.group(1),
                b,
                flags=re.IGNORECASE,
            )
            sig = "sha256:v2:" + message_signature(
                sender_name, msg_preview + "|" + signature_block
            )

            # On first start, remember only already-read chats. Unread chats
            # are processed normally so paid orders are not skipped.
            if first_run and "unread" not in classes:
                seen_msgs[node_id] = sig
                changed = True
                continue

            previous_sig = seen_msgs.get(node_id)
            # Upgrade old signatures without replaying historical read chats.
            # Unread chats remain eligible during migration so new payments aren't skipped.
            if not str(previous_sig or "").startswith("sha256:v2:") and "unread" not in classes:
                seen_msgs[node_id] = sig
                changed = True
                continue

            if previous_sig == sig:
                continue

            # Process a changed message even if the user opened the chat and it is
            # no longer marked unread by FunPay.
            if node_id not in seen_msgs and "unread" not in classes:
                seen_msgs[node_id] = sig
                changed = True
                continue

            # Request FunPay's structured history endpoint. Its JSON author field is
            # authoritative: author=0 is a system event; the private-chat peer ID
            # comes from chat.node.name. HTML/CSS alone is not used to guess authors.
            full_text = ""
            last_message_html = ""
            latest_buyer_message = None
            detail_loaded = False
            try:
                r_history = s.get(
                    "https://funpay.com/chat/history",
                    params={
                        "node": node_id,
                        "last_message": "99999999999999999999999",
                    },
                    headers={
                        "Accept": "*/*",
                        "X-Requested-With": "XMLHttpRequest",
                    },
                    timeout=15,
                )
                r_history.raise_for_status()
                history_json = r_history.json()
                timeline = parse_funpay_history_payload(
                    history_json,
                    expected_chat_id=node_id,
                )
                detail_loaded = True
                latest_buyer_message = timeline["latest_buyer_message"]
                if latest_buyer_message:
                    last_message_html = latest_buyer_message["html"]
                    full_text = latest_buyer_message["text"]
                elif timeline["buyer_id"] is None:
                    logging.warning(
                        "FunPay buyer author ID could not be resolved for chat %s; delivery input ignored.",
                        node_id,
                    )
            except Exception as exc:
                logging.warning(
                    "Не удалось прочитать структурированную историю FunPay #node%s: %s",
                    node_id,
                    type(exc).__name__,
                )
                continue

            if not detail_loaded:
                continue

            # Only author=0 notifications are trusted as paid/refund system events.
            # Buyer-written lookalike text never becomes payment evidence.
            for system_event in timeline["system_events"]:
                payment_text = system_event["text"]
                if is_funpay_completion_notification(payment_text):
                    completion_state, completion_record = register_funpay_completion(node_id, payment_text)
                    if completion_state == "completed":
                        bot.send_message(
                            admin_id,
                            f"✅ FunPay подтвердил выполнение заказа #{extract_order_number(payment_text)}. "
                            "Резерв закрыт как проданный; повторная выдача заблокирована."
                        )
                    elif completion_state == "manual_review":
                        bot.send_message(
                            admin_id,
                            f"⚠️ FunPay подтвердил выполнение заказа #{extract_order_number(payment_text)}, "
                            "но независимая проверка Steam-получателя отсутствует. Резерв сохранён; нужна ручная сверка.",
                        )
                    elif completion_state == "blocked":
                        bot.send_message(
                            admin_id,
                            f"⚠️ Подтверждение выполнения FunPay для заказа #{extract_order_number(payment_text)} "
                            "пришло из чата, не совпадающего с записью заказа. Склад и заказ не изменены; "
                            "проверь событие вручную.",
                        )
                    continue

                if is_funpay_refund_notification(payment_text):
                    refund_state, refund_record = register_funpay_refund(node_id, payment_text)
                    refund_order = extract_order_number(payment_text) or "без номера"
                    if refund_state == "refunded":
                        bot.send_message(
                            admin_id,
                            f"↩️ FunPay подтвердил возврат заказа #{refund_order}. "
                            "Незавершённый резерв возвращён в склад; Steam-предложение не создавалось."
                        )
                    elif refund_state == "manual_review":
                        bot.send_message(
                            admin_id,
                            f"🚨 Возврат FunPay по заказу #{refund_order}, но в журнале есть "
                            "отправка/Steam-предложение или не удалось безопасно вернуть резерв. "
                            "Карточки не возвращены в доступный склад автоматически; нужна ручная сверка."
                        )
                    elif refund_state == "unmatched":
                        bot.send_message(
                            admin_id,
                            f"⚠️ FunPay сообщил о возврате заказа #{refund_order}, которого нет в журнале бота. "
                            "Событие сохранено: позднее уведомление об оплате этого заказа не создаст выдачу."
                        )
                    elif refund_state == "blocked":
                        bot.send_message(
                            admin_id,
                            f"⚠️ Возврат FunPay для заказа #{refund_order} пришёл из чата, "
                            "не совпадающего с записью заказа. Ledger и склад не изменены; проверь событие вручную."
                        )
                    continue

                if not is_paid_order_notification(payment_text):
                    continue
                event_sets, event_quantity = detect_order_sets_and_quantity(payment_text)
                event_lower = payment_text.lower()
                event_mentions_product = any(
                    term in event_lower
                    for term in ("карт", "сет", "level", "уровень", "steam", "карточ")
                )
                if event_sets not in (1, 5) or not event_mentions_product:
                    continue
                record, created = register_funpay_payment(
                    node_id, sender_name, payment_text, event_sets, event_quantity
                )
                if record is None:
                    # A later refund was already recorded for this exact order ID.
                    continue
                order_no = record.get("funpay_order_number") or record.get("key") or "без номера"
                logging.info(
                    "FunPay system payment reconciled: order=%s node=%s sets=%s created=%s status=%s",
                    order_no,
                    node_id,
                    record.get("sets_total"),
                    created,
                    record.get("status"),
                )
                if created:
                    if record.get("manual_review_reason") == "missing_order_number":
                        bot.send_message(
                            admin_id,
                            "⚠️ Системное событие FunPay похоже на оплату, но стабильный номер заказа не найден.\n"
                            f"Покупатель: {_safe_funpay_sender_name(sender_name)}\n"
                            f"Сеты по тексту события: {event_sets} × {event_quantity}.\n"
                            "Резерв не создан; Steam-выдача заблокирована до ручной проверки заказа."
                        )
                    elif record.get("manual_review_reason") == "unsupported_quantity":
                        bot.send_message(
                            admin_id,
                            "⚠️ Оплата FunPay записана в ручную проверку: количество товара превышает предел "
                            "автоматической выдачи или не распознано.\n"
                            f"Заказ: {order_no}\n"
                            f"Покупатель: {_safe_funpay_sender_name(sender_name)}\n"
                            f"Количество из события: {event_quantity if event_quantity is not None else 'не распознано'}.\n"
                            "Резерв не создан; trade-ссылка не запустит автоматическую выдачу. Проверь заказ вручную."
                        )
                    else:
                        bot.send_message(
                            admin_id,
                            f"💳 Оплачен заказ FunPay.\n"
                            f"Заказ: {order_no}\n"
                            f"Покупатель: {_safe_funpay_sender_name(sender_name)}\n"
                            f"Лот: {event_sets} сет. × {event_quantity} шт.\n"
                            f"Резерв: {record.get('status')}.\n"
                            "Ожидается trade-ссылка или текстовый файл с одной Steam trade-ссылкой."
                        )

            chat_page_url = f"https://funpay.com/chat/?node={node_id}"
            attachment_href = (
                extract_text_attachment_href(last_message_html, chat_page_url)
                if last_message_html else None
            )
            has_file = bool(
                attachment_href
                or (
                    last_message_html and re.search(
                        r"(?:chat-msg-(?:file|attachment)|data-type=['\"]attachment['\"])",
                        last_message_html, re.IGNORECASE
                    )
                )
                or re.search(r"\b(?:файл|вложение|attachment)\b", msg_preview, re.IGNORECASE)
            )

            if not latest_buyer_message or (not full_text.strip() and not attachment_href and not has_file):
                # A latest system alert is not buyer input. Cancel any stale in-memory
                # order-selection prompt for this chat; an older URL must not survive a refund.
                for token, pending in list(pending_funpay_input_selections.items()):
                    if str(pending.get("node_id")) == str(node_id):
                        pending_funpay_input_selections.pop(token, None)
                seen_msgs[node_id] = sig
                changed = True
                first_run = False
                continue

            input_signature = funpay_input_signature(
                node_id,
                sender_name,
                last_message_html,
                full_text,
                message_id=latest_buyer_message.get("id"),
            )
            if seen_input_events.get(node_id) == input_signature:
                seen_msgs[node_id] = sig
                changed = True
                first_run = False
                continue

            lower_txt = full_text.lower()
            # Support both plain-text URLs and URLs represented only by an
            # anchor href in FunPay's message HTML. The author was already verified.
            trade_url = extract_steam_trade_url(full_text) or extract_steam_trade_url(last_message_html)
            contains_trade_url = (
                "steamcommunity.com/tradeoffer/new" in lower_txt
                or "steamcommunity.com/tradeoffer/new" in last_message_html.lower()
            )
            input_kind = "chat_trade_url"
            input_error = None

            # FunPay file-exchange supports a small text file. Only download one
            # unambiguous FunPay-hosted attachment; never accept external redirects.
            if not trade_url and attachment_href:
                try:
                    attachment_text = download_text_attachment(
                        s, attachment_href, max_bytes=MAX_FUNPAY_TEXT_ATTACHMENT_BYTES
                    )
                    trade_url = extract_steam_trade_url(attachment_text)
                    if trade_url:
                        input_kind = "text_attachment"
                    else:
                        input_error = (
                            "В текстовом файле должна быть ровно одна корректная Steam trade-ссылка "
                            "с параметрами partner и token."
                        )
                except requests.RequestException as exc:
                    logging.warning(
                        "FunPay text attachment failed for chat %s (%s)",
                        node_id,
                        type(exc).__name__,
                    )
                    input_error = (
                        "Не удалось безопасно прочитать текстовый файл "
                        f"({type(exc).__name__}). Отправь ссылку обычным сообщением."
                    )
                except ValueError as exc:
                    input_error = f"Не удалось безопасно прочитать текстовый файл: {redact_text(str(exc))[:180]}"
                except Exception as exc:
                    logging.warning(
                        "FunPay text attachment failed for chat %s: %s",
                        node_id,
                        type(exc).__name__,
                    )
                    input_error = "Не удалось безопасно прочитать текстовый файл. Отправь ссылку обычным сообщением."

            if not trade_url and not input_error and contains_trade_url:
                input_error = "В сообщении есть похожая на Steam trade-ссылку строка, но формат ссылки некорректен."
            elif not trade_url and not input_error and has_file:
                input_error = (
                    "Вложение не распознано как текстовый файл FunPay. "
                    "Прикрепи небольшой .txt/.csv/.log с одной Steam trade-ссылкой."
                )

            if trade_url:
                input_record, input_result, detail = record_funpay_buyer_input(
                    node_id, trade_url, input_kind
                )
                if input_result == "ambiguous":
                    candidates = open_orders_for_chat(load_funpay_orders().get("orders", {}), node_id)
                    _queue_funpay_order_selection(
                        admin_id, node_id, sender_name, trade_url, input_kind, candidates
                    )
                else:
                    _report_funpay_input_result(
                        admin_id, node_id, input_record, input_result, detail, input_kind
                    )
            elif input_error:
                bot.send_message(
                    admin_id,
                    f"⚠️ Не удалось обработать вход FunPay в чате #{node_id}: {input_error} "
                    "Карточки автоматически не отправлялись."
                )
            else:
                markup = _funpay_reply_markup(node_id)
                safe_text = _safe_funpay_buyer_text(full_text)
                bot.send_message(
                    admin_id,
                    f"💬 Новое сообщение на FunPay\n"
                    f"От: {_safe_funpay_sender_name(sender_name)} (чат #node{node_id})\n\n"
                    f"Сообщение: {safe_text}\n\n"
                    "Нажми Reply на это сообщение или кнопку ниже.",
                    reply_markup=markup
                )

            # Save only the one-way fingerprint, never the trade URL or text content.
            seen_input_events[node_id] = input_signature
            seen_msgs[node_id] = sig
            changed = True
            first_run = False

            # Signature is persisted only after successful processing/notification.
            seen_msgs[node_id] = sig
            changed = True
            first_run = False

        if changed or first_run:
            def persist_chat_tracking(config):
                config.setdefault("seen_msgs", {}).update(seen_msgs)
                config.setdefault("seen_input_events", {}).update(seen_input_events)

            update_funpay_config(persist_chat_tracking)
    except Exception as exc:
        _log_funpay_exception("Ошибка проверки непрочитанных чатов FunPay", exc)
@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fporderselect:"))
@_store_operation_gate.operation()
def handle_funpay_order_selection(call):
    """Deliver only after the admin selects one exact active order from the same chat."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    if (
        not admin_id
        or not call.from_user
        or call.from_user.id != admin_id
        or not call.message
        or call.message.chat.id != admin_id
        or call.message.chat.type != "private"
    ):
        bot.answer_callback_query(call.id, "Нет доступа.")
        return

    parts = (call.data or "").split(":")
    if len(parts) != 3:
        bot.answer_callback_query(call.id, "Некорректный выбор.")
        return
    token = parts[1]
    try:
        index = int(parts[2])
    except ValueError:
        bot.answer_callback_query(call.id, "Некорректный выбор.")
        return

    pending = pending_funpay_input_selections.get(token)
    if not isinstance(pending, dict):
        bot.answer_callback_query(call.id, "Выбор истёк. Попроси покупателя отправить ссылку ещё раз.")
        return
    if (
        int(pending.get("admin_id", 0) or 0) != int(admin_id)
        or time.time() - float(pending.get("created_at", 0) or 0) > 600
    ):
        pending_funpay_input_selections.pop(token, None)
        bot.answer_callback_query(call.id, "Выбор истёк.")
        return

    order_keys = pending.get("order_keys", [])
    if not isinstance(order_keys, list) or index < 0 or index >= len(order_keys):
        bot.answer_callback_query(call.id, "Заказ не найден.")
        return

    # Pop before the network request: Telegram callback retries cannot send twice.
    pending_funpay_input_selections.pop(token, None)
    selected_order_key = str(order_keys[index])
    node_id = str(pending.get("node_id"))
    trade_url = pending.get("trade_url")
    input_kind = str(pending.get("input_kind") or "chat_trade_url")
    if not isinstance(trade_url, str) or not extract_steam_trade_url(trade_url):
        bot.answer_callback_query(call.id, "Ссылка больше недоступна. Попроси покупателя прислать её снова.")
        return

    bot.answer_callback_query(call.id, "Заказ выбран. Проверяю статус и резерв.")
    try:
        input_record, input_result, detail = record_funpay_buyer_input(
            node_id,
            trade_url,
            input_kind,
            selected_order_key=selected_order_key,
        )
        _report_funpay_input_result(
            admin_id, node_id, input_record, input_result, detail, input_kind
        )
    except Exception as exc:
        _log_funpay_exception("FunPay selected-order delivery failed", exc)
        bot.send_message(
            admin_id,
            f"🚨 Не удалось обработать выбранный заказ {selected_order_key}. "
            "Ссылка не записана в журнал; проверь статус сделки и историю Steam вручную."
        )


def _publish_funpay_core_outbox():
    """Передать сохранённые подсказки ядру без проверки оплаты и без выдачи."""
    from services.funpay_core_outbox import передать_события_funpay

    with funpay_orders_lock:
        data = load_funpay_orders()
        count = передать_события_funpay(data, lambda event: _get_playerok_core_store().принять_событие(event))
        if count:
            save_json(FP_ORDERS_FILE, data)
        return count


def funpay_background_worker():
    # The owner explicitly approved this custom chat-based fulfillment workflow.
    # It does not activate FunPay's built-in "Automatic delivery" field or send external links.
    try:
        migrate_funpay_delivery_config()
        with _store_operation_gate.operation():
            recover_interrupted_funpay_deliveries()
    except Exception as exc:
        _log_funpay_exception("Не удалось инициализировать безопасный процесс выдачи FunPay", exc)
    last_ping_time = 0
    last_stock_alert_check = 0
    last_invalid_funpay_config_warning = None
    while True:
        now = time.monotonic()
        try:
            with _store_operation_gate.operation():
                _publish_funpay_core_outbox()
        except Exception as exc:
            _log_funpay_exception("Не удалось передать события FunPay в очередь ядра", exc)
        if now - last_stock_alert_check >= 300:
            last_stock_alert_check = now
            try:
                _check_low_stock_and_notify()
            except Exception as exc:
                _log_funpay_exception("Проверка низкого локального остатка не выполнена", exc)
        try:
            cfg = load_json(FP_CONFIG_FILE, {"golden_key": ""})
            golden_key = cfg.get("golden_key", "") if isinstance(cfg, dict) else None
            if not isinstance(golden_key, str):
                if (
                    last_invalid_funpay_config_warning is None
                    or now - last_invalid_funpay_config_warning >= 300
                ):
                    logging.warning("FunPay background polling paused: invalid configuration structure")
                    last_invalid_funpay_config_warning = now
            else:
                last_invalid_funpay_config_warning = None
                if golden_key.strip():
                    if time.time() - last_ping_time >= 180:
                        ping_ok, _ping_detail = funpay_ping_and_raise(force_raise=False)
                        last_ping_time = time.time()
                    else:
                        ping_ok = _funpay_connection_is_fresh()
                    if ping_ok:
                        with _store_operation_gate.operation():
                            funpay_check_unread_chats()
        except Exception as exc:
            _log_funpay_exception("Ошибка фонового цикла FunPay", exc)
        time.sleep(15)


def _check_low_stock_and_notify():
    """Send one deduplicated low-local-stock alert batch to the configured admin."""
    admin_db = load_json(DB_FILE, {})
    admin_id = admin_db.get("admin_id") if isinstance(admin_db, dict) else None
    if not isinstance(admin_id, int) or isinstance(admin_id, bool) or admin_id <= 0:
        return

    with _store_operation_gate.operation():
        products = load_catalog(PRODUCTS_FILE)
        thresholds = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
        state = load_low_stock_alert_state(STOCK_ALERT_STATE_FILE)
        plan = plan_low_stock_alerts(products, thresholds, state)
        if plan.state != state:
            # Persist before sending: a timeout must not trigger duplicate alerts.
            save_json(STOCK_ALERT_STATE_FILE, plan.state)
    if plan.message:
        try:
            bot.send_message(admin_id, plan.message, parse_mode="HTML")
        except Exception as exc:
            # Telegram may have accepted the request before the client timed out.
            # Keep the persisted episode marker and let /stock_status show it.
            logging.warning(
                "Low stock alert delivery failed or is uncertain (%s); duplicate suppressed.",
                type(exc).__name__,
            )

# --- МОДУЛЬ 3: STEAM & ASF ---

def _steam_profile_ids_match(expected_id, actual_id):
    expected_account = normalize_steam_account_id(expected_id)
    actual_account = normalize_steam_account_id(actual_id)
    return bool(expected_account and actual_account and expected_account == actual_account)


def _steam_cookie_matches_configured_profile(cookie_value, expected_steam_id=None):
    """Require a session cookie bound to the configured or explicitly selected account."""
    if not isinstance(cookie_value, str) or not cookie_value:
        return False
    prefix = re.split(r"%7c%7c|\|\|", cookie_value, maxsplit=1, flags=re.IGNORECASE)[0]
    cookie_steam_id = urllib.parse.unquote(prefix)
    expected_id = STEAM_ID if expected_steam_id is None else expected_steam_id
    return _steam_profile_ids_match(expected_id, cookie_steam_id)


def _steam_asf_bot_for_configured_session():
    """Resolve ASF profile only when it belongs to the configured web session."""
    config = загрузить_аккаунты(STEAM_ACCOUNTS_FILE)
    selection = load_json(STEAM_SELECTION_FILE, {})
    if not isinstance(selection, dict):
        raise ValueError("Выбор Steam-профиля повреждён")
    account_name = selection.get("name") or config.get("active")
    if account_name is None:
        return STEAM_LOGIN
    return asf_бот_для_steam_id(config, str(account_name), STEAM_ID)


def _steam_session_cookie_is_valid_for_profile(cookie_value, expected_steam_id):
    """Validate a saved cookie against one explicitly selected Steam profile."""
    if not _steam_cookie_matches_configured_profile(cookie_value, expected_steam_id):
        return False
    web = requests.Session()
    web.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36"})
    web.cookies.set("steamLoginSecure", cookie_value, domain="steamcommunity.com")
    try:
        response = web.get("https://steamcommunity.com/my/profile", timeout=10, allow_redirects=True)
        return (
            response.status_code == 200
            and response.url.startswith("https://steamcommunity.com/")
            and "g_rgProfileData" in response.text
        )
    except requests.RequestException:
        return False


def _steam_session_cookie_is_valid(cookie_value):
    """Validate the legacy session against the configured STEAM_ID."""
    return _steam_session_cookie_is_valid_for_profile(cookie_value, STEAM_ID)


def _steam_cookie_has_audience(cookie_value, audience):
    """Return whether a steamLoginSecure JWT targets the requested web domain."""
    if not isinstance(cookie_value, str) or "%7C%7C" not in cookie_value:
        return False
    _steam_id, token = cookie_value.split("%7C%7C", 1)
    parts = token.split(".")
    if len(parts) != 3:
        return False
    try:
        payload = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return False
    values = data.get("aud")
    if isinstance(values, str):
        values = [values]
    return isinstance(values, list) and audience in values


def get_steam_session(force_new=False, password_override=None):
    sess = load_json(SESSION_FILE, {})
    saved_cookie = sess.get("steamLoginSecure")
    # Never trust a timestamp alone: Steam may revoke a web session before its
    # nominal lifetime (password change, remote logout, or invalidated token).
    # Validate every persisted cookie before using it for inventory/trade calls.
    if not force_new and saved_cookie and _steam_session_cookie_is_valid(saved_cookie):
        sess["timestamp"] = time.time()
        save_json(SESSION_FILE, sess)
        print("[Steam] [OK] Сохранённая Steam-сессия подтверждена заново.", flush=True)
        return saved_cookie, None

    password = password_override if password_override is not None else STEAM_PASSWORD
    if not STEAM_LOGIN or not password:
        return None, "Не задан логин Steam или пароль. Открой в Telegram «🔐 Авторизация Steam» и выбери «Войти в Steam»."
    try:
        asf_bot_name = _steam_asf_bot_for_configured_session()
    except (OSError, TypeError, ValueError):
        return None, "Выбранный профиль ASF не совпадает с настроенным STEAM_ID; авторизация остановлена."
    try:
        print("[Steam] [1/3] Запрашиваю ключ шифрования Steam...", flush=True)
        r1 = requests.get(
            "https://api.steampowered.com/IAuthenticationService/GetPasswordRSAPublicKey/v1/",
            params={"input_json": json.dumps({"account_name": STEAM_LOGIN})},
            timeout=10
        ).json().get("response", {})

        mod = int(r1["publickey_mod"], 16)
        exp = int(r1["publickey_exp"], 16)
        rsa_timestamp = r1["timestamp"]

        pub_key = rsa.PublicKey(mod, exp)
        enc_password = base64.b64encode(rsa.encrypt(password.encode("utf-8"), pub_key)).decode("utf-8")

        print("[Steam] [2/3] Ключ получен. Отправляю запрос авторизации Steam...", flush=True)
        begin_payload = {
            "account_name": STEAM_LOGIN,
            "encrypted_password": enc_password,
            "encryption_timestamp": rsa_timestamp,
            "remember_login": True,
            "platform_type": 2,
            "persistence": 1,
            "website_id": "Community"
        }
        r2 = requests.post(
            "https://api.steampowered.com/IAuthenticationService/BeginAuthSessionViaCredentials/v1/",
            data={"input_json": json.dumps(begin_payload)},
            timeout=10
        ).json().get("response", {})

        client_id = r2.get("client_id")
        request_id = r2.get("request_id")
        if not client_id:
            print("[Steam] [ERR] Steam не создал сессию авторизации; проверь пароль, логин и возможные ограничения входа.", flush=True)
            return None, "Steam отклонил автологин."
        steamid = str(r2.get("steamid") or "").strip()
        if not _steam_profile_ids_match(STEAM_ID, steamid):
            return None, "Steam отклонил сессию: ID авторизованного профиля не совпадает с настроенным STEAM_ID."

        print("[Steam] [3/3] Запрос принят. Проверяю подтверждение Steam Guard через ASF...", flush=True)
        ok, asf_res = получить_код_2фа_asf(asf_bot_name)
        if not ok:
            return None, "Не удалось получить код Steam Guard из ASF. Проверь состояние ASF и повтори авторизацию."

        match = re.search(r":\s*([A-Z0-9]{5})\b", asf_res)
        if not match:
            return None, "ASF вернул ответ без распознаваемого кода Steam Guard. Проверь состояние ASF."
        twofa_code = match.group(1)

        update_payload = {"client_id": client_id, "steamid": steamid, "code": twofa_code, "code_type": 3}
        requests.post(
            "https://api.steampowered.com/IAuthenticationService/UpdateAuthSessionWithSteamGuardCode/v1/",
            data={"input_json": json.dumps(update_payload)},
            timeout=10
        )

        poll_payload = {"client_id": client_id, "request_id": request_id}
        r4 = {}
        for _attempt in range(30):
            poll_response = requests.post(
                "https://api.steampowered.com/IAuthenticationService/PollAuthSessionStatus/v1/",
                data={"input_json": json.dumps(poll_payload)},
                timeout=10
            )
            poll_response.raise_for_status()
            r4 = poll_response.json().get("response", {})
            if r4.get("access_token"):
                break
            time.sleep(2)

        access_token = r4.get("access_token")
        refresh_token = r4.get("refresh_token")
        if not access_token or not refresh_token:
            print("[Steam] [!] Steam не подтвердил вход за отведённое время.", flush=True)
            return None, "Steam не подтвердил вход за 60 секунд. Проверь уведомления Steam Guard/мобильного приложения и повтори авторизацию."

        cookie_val, web_error = _finalize_steam_web_session(steamid, refresh_token)
        if web_error or not cookie_val:
            return None, web_error or "Steam web-сессия недоступна."
        save_json(SESSION_FILE, {"steamLoginSecure": cookie_val, "timestamp": time.time()})
        print("[Steam] [OK] Авторизация подтверждена Steam; сессия сохранена.", flush=True)
        return cookie_val, None
    except Exception as e:
        logging.warning("Steam authentication failed (%s)", type(e).__name__)
        return None, f"Ошибка авторизации Steam: {type(e).__name__}. Проверь интернет, логин и пароль."

def _finalize_steam_web_session(steam_id, refresh_token):
    """Exchange a refresh token for a verified Community cookie; never persist tokens."""
    if not isinstance(refresh_token, str) or not refresh_token:
        return None, "Steam не вернул refresh token для web-сессии."
    web = requests.Session()
    web.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36"})
    try:
        response = web.post(
            "https://login.steampowered.com/jwt/finalizelogin",
            data={"nonce": refresh_token, "sessionid": "".join(random.choices("0123456789abcdef", k=24)),
                  "redir": "https://steamcommunity.com/login/home/?goto=", "steamID": str(steam_id)},
            timeout=15,
        )
        response.raise_for_status()
        transfers = response.json().get("transfer_info")
        if not isinstance(transfers, list):
            return None, "Steam не подтвердил web-сессию (нет transfer_info)."
        for transfer in transfers:
            if isinstance(transfer, dict) and isinstance(transfer.get("url"), str) and isinstance(transfer.get("params"), dict):
                # Steam's current finalization flow expects each transfer to receive
                # the authenticated SteamID and to be submitted as a form POST.
                # A GET without steamID may return HTTP 200 while only setting the
                # refresh cookie, leaving Community without steamLoginSecure.
                transfer_params = dict(transfer["params"])
                transfer_params.setdefault("steamID", str(steam_id))
                web.post(
                    transfer["url"],
                    data=transfer_params,
                    timeout=15,
                    allow_redirects=True,
                ).raise_for_status()
        cookies = [c.value for c in web.cookies if c.name == "steamLoginSecure"]
        cookie = next(
            (
                value
                for value in cookies
                if value.startswith(str(steam_id) + "%7C%7C")
                and _steam_cookie_has_audience(value, "web:community")
            ),
            None,
        )
        if not cookie:
            return None, "Steam web-сессия не создала проверенный steamLoginSecure cookie."
        return cookie, None
    except (requests.RequestException, ValueError, TypeError):
        logging.warning("Steam web session finalization failed")
        return None, "Не удалось финализировать Steam web-сессию."

def _inventory_cooldown_remaining():
    data = load_json(INVENTORY_COOLDOWN_FILE, {})
    try:
        until = float(data.get("until", 0) or 0)
    except (TypeError, ValueError):
        until = 0
    return max(0, int(until - time.time()))


def _set_inventory_cooldown(seconds):
    with _store_operation_gate.operation():
        save_json(INVENTORY_COOLDOWN_FILE, {"until": time.time() + int(seconds)})


def _persist_inventory_snapshot(cache_data):
    """Filter and persist a fresh Steam snapshot against ledger state under locks."""
    with _store_operation_gate.operation(), funpay_orders_lock:
        order_data = load_funpay_orders()
        with delivery_lock:
            db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
            if not isinstance(db, dict) or not isinstance(db.get("vouchers"), dict):
                raise ValueError("Invalid voucher state; inventory snapshot persistence is blocked.")
            filtered_cache = apply_reserved_assets_to_cache(
                cache_data,
                orders=order_data.get("orders", {}),
                vouchers=db.get("vouchers", {}),
                consumed_asset_ids=order_data.get("consumed_asset_ids", []),
            )
            save_json(CACHE_FILE, filtered_cache)
    return filtered_cache


def update_inventory_cache():
    remaining = _inventory_cooldown_remaining()
    if remaining:
        return None, f"Steam ограничил частоту запросов; повтори через {remaining} сек."
    steam_login_secure, session_error = get_steam_session()
    if not steam_login_secure:
        return None, "Steam-сессия не подтверждена: " + str(session_error or "обнови авторизацию Steam.")

    session_registry = SteamSessionRegistry(
        lambda steamid64, cookie: _steam_cookie_matches_configured_profile(cookie, steamid64)
    )
    try:
        session_registry.register(STEAM_ID, steam_login_secure)
    except ValueError:
        return None, "Steam-сессия не подтверждена для выбранного профиля."

    def fetch_inventory_page(steamid64, cookie, start_assetid):
        session_id = "".join(random.choices("0123456789abcdef", k=24))
        params = {"l": "russian", "count": 750}
        if start_assetid is not None:
            # A short pause reduces pressure on Steam when the inventory spans pages.
            time.sleep(1)
            params["start_assetid"] = start_assetid
        cookies = {
            "sessionid": session_id,
            "Steam_Language": "russian",
            "steamLoginSecure": cookie,
        }
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Referer": f"https://steamcommunity.com/profiles/{steamid64}/inventory/",
        }
        url = f"https://steamcommunity.com/inventory/{steamid64}/753/6"
        response = requests.get(
            url,
            params=params,
            headers=headers,
            cookies=cookies,
            timeout=20,
        )
        if response.status_code == 429:
            retry_after = parse_retry_after_seconds(response.headers.get("Retry-After"))
            raise SteamInventoryRateLimitError(
                "Steam вернул ограничение частоты.", retry_after_seconds=retry_after,
            )
        response.raise_for_status()
        return response.json()

    try:
        snapshot = SteamAccountInventoryReader(
            session_registry, fetch_inventory_page,
        ).получить(STEAM_ID)
        cache_data = сформировать_кэш_инвентаря(snapshot, time.time())
    except SteamInventoryRateLimitError as exc:
        retry_after = parse_retry_after_seconds(exc.retry_after_seconds)
        _set_inventory_cooldown(retry_after)
        return None, f"Steam вернул ограничение частоты. Повтори через {retry_after} сек."
    except SteamInventoryPaginationError as exc:
        return None, str(exc)
    except Exception as exc:
        # Never replace the existing cache with a partial inventory snapshot.
        logging.warning("Steam inventory refresh failed (%s)", type(exc).__name__)
        return None, f"Ошибка чтения инвентаря ({type(exc).__name__})."
    # Steam keeps items in inventory while a trade offer is pending. Exclude every
    # asset held by a pending/uncertain offer so the next refresh cannot sell it twice.
    try:
        cache_data = _persist_inventory_snapshot(cache_data)
    except (AttributeError, OSError, TypeError, ValueError) as exc:
        logging.warning("Steam inventory snapshot persistence blocked (%s)", type(exc).__name__)
        return None, "Кэш не сохранён: состояние заказов или PIN-резервов недоступно для безопасной проверки."
    try:
        os.remove(INVENTORY_COOLDOWN_FILE)
    except FileNotFoundError:
        pass
    return cache_data, None


def get_sent_steam_offer_statuses():
    """Read sent Steam offers without changing offers or the order ledger."""
    steam_login_secure, session_error = get_steam_session()
    if not steam_login_secure:
        return None, "Steam-сессия не подтверждена: " + str(session_error or "авторизуй Steam.")
    response = requests.get(
        "https://steamcommunity.com/my/tradeoffers/sent/",
        cookies={"steamLoginSecure": steam_login_secure},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20,
    )
    response.raise_for_status()
    statuses = []
    blocks = re.split(r'(?=<div class="tradeoffer" id="tradeofferid_)', response.text)
    for block in blocks:
        match = re.search(r'id="tradeofferid_(\d+)"', block)
        if not match:
            continue
        if re.search(r"tradeoffer_items_banner\s+accepted|Обмен принят", block, re.IGNORECASE):
            state = "accepted"
        elif re.search(r"tradeoffer_items_banner\s+(?:canceled|declined|expired)|Отменено|Отклонено|Истёк", block, re.IGNORECASE):
            state = "closed"
        else:
            state = "pending"
        partner_match = re.search(r'data-miniprofile="(\d+)"', block)
        asset_count = len(re.findall(r'data-economy-item="', block))
        statuses.append({
            "offer_id": match.group(1),
            "status": state,
            "partner_id": normalize_steam_account_id(partner_match.group(1)) if partner_match else None,
            "asset_count": asset_count,
        })
    return statuses, None


@_store_operation_gate.operation()
def _strictly_reconcile_accepted_offers(statuses):
    """Complete accepted offers only after buyer and reserved asset-count checks."""
    changed = []
    review_changed = False
    cache_review_changes = []
    with funpay_orders_lock:
        data = load_funpay_orders()
        terminal = data.setdefault("terminal_order_keys", {})
        by_offer = {
            str(order.get("steam_trade_offer_id")): (key, order)
            for key, order in data["orders"].items()
            if isinstance(order, dict) and order.get("steam_trade_offer_id")
        }
        for item in statuses or []:
            if not isinstance(item, dict):
                continue
            if item.get("status") != "accepted":
                continue
            match = by_offer.get(str(item.get("offer_id")))
            if not match:
                continue
            key, order = match
            if order.get("status") not in {"offer_sent", "offer_pending_confirmation"}:
                continue
            expected_partner = normalize_steam_account_id(order.get("expected_steam_partner_id"))
            recipient_state = classify_recipient_match(expected_partner, item.get("partner_id"))
            reservation = order.get("reservation")
            asset_ids = reservation.get("asset_ids") if isinstance(reservation, dict) else None
            expected_asset_count = len(asset_ids) if isinstance(asset_ids, list) else 0
            raw_asset_count = item.get("asset_count")
            if isinstance(raw_asset_count, bool):
                actual_asset_count = None
            elif isinstance(raw_asset_count, int) and raw_asset_count >= 0:
                actual_asset_count = str(raw_asset_count)
            elif (
                isinstance(raw_asset_count, str)
                and raw_asset_count.isascii()
                and raw_asset_count.isdigit()
                and len(raw_asset_count) <= 10
            ):
                actual_asset_count = raw_asset_count.lstrip("0") or "0"
            else:
                actual_asset_count = None
            asset_count_matches = (
                expected_asset_count > 0
                and actual_asset_count == str(expected_asset_count)
            )
            if recipient_state != "same_profile" or not asset_count_matches:
                state_before = order.get("status")
                order["status"] = "delivery_uncertain"
                order["steam_offer_status"] = "accepted"
                order["steam_offer_checked_at"] = int(time.time())
                if recipient_state == "wrong_recipient":
                    reason = "wrong_recipient"
                elif recipient_state != "same_profile":
                    reason = "recipient_unverified"
                else:
                    reason = "asset_count_mismatch"
                order["manual_review_reason"] = reason
                order["updated_at"] = int(time.time())
                note = {
                    "wrong_recipient": "Steam offer принят не ожидаемым получателем; резерв сохранён, повторная отправка запрещена.",
                    "recipient_unverified": "Steam offer принят, но ожидаемый получатель не подтверждён; резерв сохранён, повторная отправка запрещена.",
                    "asset_count_mismatch": "Steam offer принят, но количество переданных активов не совпало с резервом; резерв сохранён для ручной проверки.",
                }[reason]
                order.setdefault("notes", []).append(note)
                review_changed = True
                log_funpay_audit(
                    key, "completion", state_before,
                    "strict_steam_offer_reconcile", "manual_review", reason,
                    source="steam_readonly",
                )
        for key, before, offer_id in найти_строгие_подтверждения(data["orders"], statuses):
            order = data["orders"][key]
            reservation = order.get("reservation")
            if not consume_reservation_from_cache(reservation) or not record_consumed_asset_ids(order, reservation):
                order["status"] = "completion_review"
                order["manual_review_reason"] = "cache_reconcile_failed"
                order["steam_offer_status"] = "accepted"
                order["steam_offer_checked_at"] = int(time.time())
                order["updated_at"] = int(time.time())
                order.setdefault("notes", []).append(
                    "Steam offer принят и получатель/состав сверены, но cache не удалось согласовать; резерв сохранён для ручной проверки."
                )
                review_changed = True
                cache_review_changes.append((key, before))
                continue
            asset_ids = reservation.get("asset_ids") if isinstance(reservation, dict) else None
            expected_assets = len(asset_ids) if isinstance(asset_ids, list) else 0
            order["status"] = "completed"
            order["reservation"] = None
            order["steam_offer_status"] = "accepted"
            order["steam_offer_checked_at"] = int(time.time())
            order["resolved_at"] = int(time.time())
            order.setdefault("notes", []).append("Steam offer автоматически подтверждён после строгой сверки buyer ID и asset count.")
            order["updated_at"] = int(time.time())
            terminal[key] = "completed"
            changed.append((key, before, offer_id))
        if changed or review_changed:
            save_json(FP_ORDERS_FILE, data)
            for key, before, offer_id in changed:
                log_funpay_audit(key, "completion", before, "strict_steam_offer_reconcile", "completed", source="steam_readonly")
            for key, before in cache_review_changes:
                log_funpay_audit(key, "completion", before, "strict_steam_offer_reconcile", "manual_review", "cache_reconcile_failed", source="steam_readonly")
    return changed


def steam_offers_status_cmd(message):
    """Show a read-only summary of offers linked to open ledger orders."""
    try:
        statuses, error = get_sent_steam_offer_statuses()
    except (OSError, requests.RequestException) as exc:
        statuses, error = None, f"Ошибка чтения Steam: {type(exc).__name__}"
    if error:
        text = "⚠️ " + html.escape(redact_text(str(error)[:500]))
    else:
        reconciled = _strictly_reconcile_accepted_offers(statuses)
        with funpay_orders_lock:
            orders = list(load_funpay_orders()["orders"].values())
        known = {
            str(order.get("steam_trade_offer_id")): order
            for order in orders
            if order.get("steam_trade_offer_id")
        }
        lines = ["🔎 <b>ОТПРАВЛЕННЫЕ STEAM-ПРЕДЛОЖЕНИЯ</b>"]
        omitted = False
        for item in statuses or []:
            if not isinstance(item, dict):
                continue
            offer_key = str(item.get("offer_id") or "")
            if not offer_key or offer_key not in known:
                continue
            order = known[offer_key]
            label = html.escape(str(order.get("funpay_order_number") or order.get("key") or "—")[:80])
            offer_id = html.escape(offer_key[:40])
            state = {"accepted": "✅ принято", "closed": "⚠️ закрыто", "pending": "⏳ ожидает принятия"}.get(item.get("status"), "неизвестный статус")
            line = f"• Заказ <b>{label}</b> · offer <code>{offer_id}</code> · {state}"
            review_labels = {
                "wrong_recipient": "получатель не совпал",
                "recipient_unverified": "получатель не подтверждён",
                "asset_count_mismatch": "количество активов не совпало с резервом",
                "cache_reconcile_failed": "склад не удалось сверить",
            }
            if order.get("status") in {
                "delivery_uncertain", "completion_review", "refund_review",
                "review", "retry_required",
            }:
                reason = review_labels.get(order.get("manual_review_reason"), "исход требует проверки")
                line += f" · ⚠️ Требуется ручная проверка: {html.escape(reason)}; резерв сохранён"
            if len("\n".join((*lines, line))) > 3300:
                omitted = True
                break
            lines.append(line)
        if len(lines) == 1:
            lines.append("Нет предложений, связанных с текущим журналом заказов.")
        elif omitted:
            lines.append("… Остальные предложения опущены по ограничению размера сообщения.")
        if reconciled:
            completion_line = f"\n✅ Автоматически завершено после строгой сверки: {len(reconciled)}"
            if len("\n".join((*lines, completion_line))) <= 3500:
                lines.append(completion_line)
        text = "\n".join(lines)
        if len(text) > 3500:
            text = "⚠️ Отчёт Steam слишком велик; используй карточки отдельных заказов."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

def count_available_sets(cache_data):
    if not isinstance(cache_data, dict) or not isinstance(cache_data.get("games", {}), dict):
        raise ValueError("invalid Steam inventory cache")
    games = cache_data.get("games", {})
    seen_asset_ids = set()
    for cards_dict in games.values():
        if not isinstance(cards_dict, dict):
            raise ValueError("invalid Steam inventory cache")
        for asset_ids in cards_dict.values():
            if not isinstance(asset_ids, list):
                raise ValueError("invalid Steam inventory cache")
            for asset_id in asset_ids:
                normalized_id = str(asset_id)
                if not normalized_id.isascii() or not normalized_id.isdigit() or normalized_id in seen_asset_ids:
                    raise ValueError("invalid Steam inventory cache")
                seen_asset_ids.add(normalized_id)
    total_sets = 0
    details = []
    for game_name, cards_dict in sorted(games.items(), key=lambda x: len(x[1])):
        unique_count = len(cards_dict)
        if unique_count >= 5:
            sets_in_game = min(len(aids) for aids in cards_dict.values())
            if sets_in_game > 0:
                total_sets += sets_in_game
                details.append((game_name, unique_count, sets_in_game))
    return total_sets, details


def _count_available_sets_after_reservation_filter(cache_data, **filter_kwargs):
    """Validate raw inventory before the fail-closed reservation projection."""
    count_available_sets(cache_data)
    filtered_cache = apply_reserved_assets_to_cache(cache_data, **filter_kwargs)
    return count_available_sets(filtered_cache)


def pick_cards_for_sets(sets_needed):
    if not isinstance(sets_needed, int) or isinstance(sets_needed, bool) or sets_needed <= 0:
        return None, None, "Количество сетов должно быть целым положительным числом."
    cache_data = load_json(CACHE_FILE, {})
    if not isinstance(cache_data, dict) or cache_data.get("steamid64") != STEAM_ID:
        return None, None, "Кэш склада не привязан к текущему Steam-профилю; обнови склад перед выдачей."
    try:
        count_available_sets(cache_data)
    except (AttributeError, TypeError, ValueError):
        return None, None, "Кэш склада повреждён: некорректные или повторяющиеся ID; полные сеты не рассчитываются."
    # Refresh the exclusion set on every selection. Items can remain in Steam's
    # inventory while a trade offer is pending and must not be offered twice.
    try:
        cache_data = apply_reserved_assets_to_cache(cache_data)
    except (AttributeError, OSError, TypeError, ValueError):
        return None, None, "Журнал заказов или PIN-резерв повреждён; выбор карточек остановлен для ручной проверки."
    games = cache_data.get("games", {})
    if not games:
        return None, None, "Кэш пуст! Нажми «🔄 Обновить кэш склада»."
    seen_asset_ids = set()
    for cards_dict in games.values():
        if not isinstance(cards_dict, dict):
            return None, None, "Кэш склада повреждён: обнови склад перед выдачей."
        for asset_ids in cards_dict.values():
            if not isinstance(asset_ids, list):
                return None, None, "Кэш склада повреждён: обнови склад перед выдачей."
            for asset_id in asset_ids:
                normalized_id = str(asset_id)
                if not normalized_id.isascii() or not normalized_id.isdigit() or normalized_id in seen_asset_ids:
                    return None, None, "Кэш склада содержит некорректные или повторяющиеся ID: обнови склад перед выдачей."
                seen_asset_ids.add(normalized_id)
    freshness_error = inventory_cache_freshness_error(cache_data)
    if freshness_error:
        return None, None, freshness_error

    selected_assets = []
    asset_locations = []
    picked_games_info = []
    for game_name, cards_dict in sorted(games.items(), key=lambda x: len(x[1])):
        unique_count = len(cards_dict)
        if unique_count < 5:
            continue
        available_here = min(len(aids) for aids in cards_dict.values())
        take_sets = min(available_here, sets_needed)
        if take_sets > 0:
            for _ in range(take_sets):
                for card_name in cards_dict:
                    asset_id = cards_dict[card_name].pop(0)
                    selected_assets.append(asset_id)
                    asset_locations.append({
                        "game": game_name,
                        "card": card_name,
                        "asset_id": str(asset_id),
                    })
            picked_games_info.append(f"{game_name} ({take_sets} сет. по {unique_count} карт)")
            sets_needed -= take_sets
        if sets_needed <= 0:
            break

    if sets_needed > 0:
        return None, None, "На складе временно закончились полные сеты."
    return selected_assets, (cache_data, picked_games_info, asset_locations), None

def _trade_offer_authorization_is_valid(authorization, asset_ids):
    """Require a live persistent reservation before any Steam offer POST."""
    if not isinstance(authorization, dict):
        return False, "Steam-отправка заблокирована: отсутствует подтверждённый резерв заказа."

    def strict_asset_ids(values):
        if not isinstance(values, (list, tuple)) or not values:
            return None
        normalized = set()
        for value in values:
            asset_id = str(value)
            if not asset_id.isascii() or not asset_id.isdigit() or asset_id in normalized:
                return None
            normalized.add(asset_id)
        return normalized

    def is_canonical_steamid(value):
        return (
            isinstance(value, str)
            and len(value) == 17
            and value.isascii()
            and value.isdigit()
        )

    expected = strict_asset_ids(asset_ids)
    authorized_assets = strict_asset_ids(authorization.get("asset_ids"))
    if not expected or expected != authorized_assets:
        return False, "Steam-отправка заблокирована: состав карточек не совпадает с резервом."
    authorized_steamid = authorization.get("steamid64")
    durable_steamid = None
    source = authorization.get("source")
    if source == "funpay":
        order_key = str(authorization.get("order_key") or "")
        data = load_funpay_orders(); record = data.get("orders", {}).get(order_key)
        if not isinstance(record, dict) or record.get("status") != "sending":
            return False, "Steam-отправка заблокирована: заказ FunPay не находится в состоянии sending."
        raw_order_number = record.get("funpay_order_number")
        order_number = raw_order_number.strip().upper() if isinstance(raw_order_number, str) else ""
        if (
            order_key.startswith("fp-chat-")
            or record.get("manual_review_reason") == "missing_order_number"
            or (
                order_number
                and (
                    not order_number.isascii()
                    or not order_number.isalnum()
                    or not 4 <= len(order_number) <= 24
                    or order_key != f"fp-order-{order_number}"
                )
            )
        ):
            return False, "Steam-отправка заблокирована: стабильный номер FunPay отсутствует или не совпадает с записью."
        reservation = record.get("reservation")
        durable_steamid = reservation.get("steamid64") if isinstance(reservation, dict) else None
        reserved = strict_asset_ids(reservation.get("asset_ids")) if isinstance(reservation, dict) else None
        current_expected = normalize_steam_account_id(record.get("expected_steam_partner_id"))
        authorized_expected = normalize_steam_account_id(authorization.get("expected_partner_id"))
        current_trade_partner = normalize_steam_account_id(record.get("steam_trade_partner_id"))
        authorized_trade_partner = normalize_steam_account_id(authorization.get("trade_partner_id"))
        if not current_expected or not authorized_trade_partner or not (
            current_expected == authorized_expected == current_trade_partner == authorized_trade_partner
        ):
            return False, "Steam-отправка заблокирована: подтверждение получателя отсутствует или изменилось перед отправкой."
        if not получатель_подтверждён_для_предпросмотра(record, record.get("steam_trade_partner_id")):
            return False, "Steam-отправка заблокирована: нет сохранённой независимой отметки проверки получателя."
    elif source == "voucher":
        code = str(authorization.get("code") or "")
        try:
            db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
        except (OSError, TypeError, ValueError):
            return False, "Steam-отправка заблокирована: хранилище кодов недоступно или повреждено."
        if not isinstance(db, dict) or not isinstance(db.get("vouchers"), dict):
            return False, "Steam-отправка заблокирована: структура хранилища кодов повреждена."
        voucher = db.get("vouchers", {}).get(code)
        if not isinstance(voucher, dict) or voucher.get("delivery_state") != "sending":
            return False, "Steam-отправка заблокирована: PIN не находится в состоянии sending."
        durable_steamid = voucher.get("steamid64")
        reserved = strict_asset_ids(voucher.get("reserved_asset_ids"))
    else:
        return False, "Steam-отправка заблокирована: неизвестный источник резерва."
    if reserved != expected:
        return False, "Steam-отправка заблокирована: подтверждённый резерв не найден."
    if not is_canonical_steamid(STEAM_ID) or authorized_steamid != STEAM_ID:
        return False, "Steam-отправка заблокирована: владелец резерва не совпадает с настроенным профилем."
    if durable_steamid != authorized_steamid:
        return False, "Steam-отправка заблокирована: владелец резерва отсутствует или изменился."
    return True, ""


def send_trade_offer(trade_url, asset_ids, code, *, authorization=None):
    """Create one Steam trade offer only for a live persistent reservation."""
    if остановка_активна(DATA_DIR):
        return "failed", "Аварийная остановка блокирует отправку Steam.", None
    if not STEAM_TRADE_OFFERS_ENABLED:
        return "failed", "Реальные Steam Trade Offer выключены защитой проекта; запрос не выполнялся.", None
    authorized, authorization_error = _trade_offer_authorization_is_valid(authorization, asset_ids)
    if not authorized:
        return "failed", authorization_error, None

    normalized_url = extract_steam_trade_url(trade_url)
    if not normalized_url:
        return "failed", "Неверная Steam trade-ссылка (требуются partner и token).", None
    parsed = urllib.parse.urlparse(normalized_url)
    params = urllib.parse.parse_qs(parsed.query)
    partner_id = params.get("partner", [None])[0]
    token = params.get("token", [None])[0]
    if (
        not partner_id
        or len(partner_id) > 10
        or not partner_id.isascii()
        or not partner_id.isdigit()
        or not token
    ):
        return "failed", "Неверная Steam trade-ссылка (отсутствует partner или token).", None
    partner_account_id = int(partner_id)
    if not 0 < partner_account_id < (1 << 32):
        return "failed", "Неверная Steam trade-ссылка (partner должен быть Account ID).", None

    if isinstance(authorization, dict):
        authorization = dict(authorization)
        authorization["trade_partner_id"] = partner_id
        recipient_ok, recipient_error = validate_trade_recipient(
            authorization.get("expected_partner_id"), partner_id
        )
        if not recipient_ok:
            if classify_recipient_match(
                authorization.get("expected_partner_id"), partner_id
            ) == "unknown_recipient":
                return "recipient_unverified", recipient_error, None
            return "failed", recipient_error, None

    asset_ids = list(dict.fromkeys(str(value) for value in asset_ids if str(value).isdigit()))
    if not asset_ids:
        return "failed", "Не выбраны карточки для обмена.", None

    try:
        asf_bot_name = _steam_asf_bot_for_configured_session()
    except (OSError, TypeError, ValueError):
        return "failed", "Выбранный профиль ASF не совпадает с настроенным STEAM_ID; предложение не отправлено.", None

    partner_steamid64 = str(partner_account_id + 76561197960265728)
    steam_login_secure, err = get_steam_session()
    if err or not steam_login_secure:
        return "failed", err or "Steam-сессия недоступна.", None

    session_id = "".join(random.choices("0123456789abcdef", k=24))
    cookies = {"sessionid": session_id, "steamLoginSecure": steam_login_secure}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
        "Referer": normalized_url,
        "Origin": "https://steamcommunity.com"
    }
    assets_list = [
        {"appid": 753, "contextid": "6", "amount": 1, "assetid": aid}
        for aid in asset_ids
    ]
    tradeoffer_json = {
        "newversion": True,
        "version": 2,
        "me": {"assets": assets_list, "currency": [], "ready": False},
        "them": {"assets": [], "currency": [], "ready": False}
    }
    form_data = {
        "sessionid": session_id,
        "serverid": "1",
        "partner": partner_steamid64,
        "tradeoffermessage": f"Автовыдача по заказу {str(code)[:80]}. Спасибо за покупку!",
        "json_tradeoffer": json.dumps(tradeoffer_json),
        "captcha": "",
        "trade_offer_create_params": json.dumps({"trade_offer_access_token": token})
    }

    try:
        if isinstance(authorization, dict) and authorization.get("source") == "funpay":
            # Keep recipient ledger mutations from racing the final check and POST.
            with funpay_orders_lock:
                authorized, authorization_error = _trade_offer_authorization_is_valid(authorization, asset_ids)
                if not authorized:
                    return "failed", authorization_error, None
                if остановка_активна(DATA_DIR):
                    return "failed", "Аварийная остановка блокирует отправку Steam.", None
                offer_result = SteamTradeAdapter(SteamTradeTransport(
                    requests.post, allow_live_offers=STEAM_TRADE_OFFERS_ENABLED
                )).create_offer(
                    data=form_data, cookies=cookies, headers=headers
                )
        else:
            # Re-read reservation state immediately before crossing the POST boundary.
            authorized, authorization_error = _trade_offer_authorization_is_valid(authorization, asset_ids)
            if not authorized:
                return "failed", authorization_error, None
            if остановка_активна(DATA_DIR):
                return "failed", "Аварийная остановка блокирует отправку Steam.", None
            offer_result = SteamTradeAdapter(SteamTradeTransport(
                requests.post, allow_live_offers=STEAM_TRADE_OFFERS_ENABLED
            )).create_offer(
                data=form_data, cookies=cookies, headers=headers
            )
    except requests.RequestException as exc:
        # A read timeout can happen after Steam has already created the offer.
        # Quarantine the items and do not automatically repeat the POST.
        return "unknown", f"Связь со Steam прервалась ({type(exc).__name__}); результат неясен.", None

    if offer_result.исход != "created":
        return offer_result.исход, offer_result.сообщение, offer_result.offer_id
    offer_id = offer_result.offer_id
    if остановка_активна(DATA_DIR):
        return "created_unconfirmed", (
            f"Предложение Steam #{offer_id} создано. Аварийная остановка блокирует подтверждение ASF."
        ), offer_id
    try:
        time.sleep(2)
        confirmation_ok, _confirmation_message = подтвердить_2фа_asf(asf_bot_name)
    except Exception as exc:
        logging.warning(
            "ASF confirmation failed after Steam offer %s was created (%s)",
            offer_id,
            type(exc).__name__,
        )
        return (
            "created_unconfirmed",
            f"Предложение Steam #{offer_id} создано, но подтверждение ASF не удалось. Повторно не отправлять; проверь ASF/Steam вручную.",
            offer_id,
        )
    if confirmation_ok:
        return "sent", f"Предложение Steam #{offer_id} создано; ASF подтвердил запрос подтверждения.", offer_id
    return (
        "created_unconfirmed",
        f"Предложение Steam #{offer_id} создано, но ASF не подтвердил его. Повторно не отправлять; проверь ASF/Steam вручную.",
        offer_id,
    )


@_store_operation_gate.operation()
def execute_delivery(chat_id, code, trade_url, db):
    # Serialize a delivery transaction and re-read the code under the lock.
    with delivery_lock:
        try:
            current_db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
        except (OSError, TypeError, ValueError):
            bot.send_message(chat_id, "⚠️ Выдача заблокирована: хранилище кодов не удалось безопасно проверить.")
            return False
        if not isinstance(current_db, dict) or not isinstance(current_db.get("vouchers"), dict):
            bot.send_message(chat_id, "⚠️ Выдача заблокирована: структура хранилища кодов повреждена.")
            return False
        voucher = current_db.get("vouchers", {}).get(code)
        if not isinstance(voucher, dict) or voucher.get("used"):
            bot.send_message(chat_id, "❌ Этот пин-код не найден или уже был активирован ранее!")
            return False
        redemption_block = voucher_redemption_block_reason(voucher)
        if redemption_block:
            bot.send_message(
                chat_id,
                f"⚠️ Выдача кода заблокирована: {redemption_block}"
            )
            return False
        return _execute_delivery_locked(chat_id, code, trade_url, current_db)


def _safe_delivery_games_summary(game_names):
    value = redact_text(", ".join(str(name) for name in game_names))
    return compact_funpay_text(value, max_chars=1200)


def _execute_delivery_locked(chat_id, code, trade_url, db):
    voucher = db["vouchers"][code]
    sets_needed = voucher["sets"]
    platform_tag = voucher.get("platform", "funpay").upper()
    bot.send_message(chat_id, f"Код {code} проверен! Собираю {sets_needed} полных сет(ов) и отправляю трейд...")

    selected_assets, cache_bundle, err = pick_cards_for_sets(sets_needed)
    if err:
        bot.send_message(chat_id, f"❌ {err}")
        return False

    updated_cache, picked_games_info, _asset_locations = cache_bundle
    steamid64 = updated_cache.get("steamid64") if isinstance(updated_cache, dict) else None
    # Persist the exact assets before the network request so a timeout/restart
    # cannot make them appear available for another order.
    voucher["delivery_state"] = "sending"
    voucher["reserved_asset_ids"] = list(selected_assets)
    voucher["steamid64"] = steamid64
    save_json(DB_FILE, db)

    trade_kwargs = {"authorization": {
        "source": "voucher", "code": code, "asset_ids": selected_assets, "steamid64": steamid64,
    }}
    try:
        outcome, result_msg, offer_id = send_trade_offer(
            trade_url, selected_assets, code, **trade_kwargs
        )
    except Exception as exc:
        # The authorized call boundary may have been crossed before an exception;
        # quarantine the reservation and never retry an offer creation.
        logging.warning("Voucher Steam offer call failed (%s)", type(exc).__name__)
        outcome = "unknown"
        result_msg = f"Ошибка Steam-вызова ({type(exc).__name__}); результат неясен."
        offer_id = None
    if outcome == "unknown":
        voucher["delivery_state"] = "uncertain"
        voucher["delivery_error"] = result_msg[:300]
        save_json(DB_FILE, db)
        bot.send_message(
            chat_id,
            "⚠️ Запрос к Steam завершился с неопределённым результатом. Код временно заблокирован, "
            "чтобы не отправить обмен дважды. Администратор должен проверить историю предложений Steam."
        )
        pending_customer_codes.pop(chat_id, None)
        return False

    if outcome == "recipient_unverified":
        voucher["delivery_state"] = "recipient_unverified"
        voucher["delivery_error"] = "Steam recipient was not independently verified; no offer was sent."
        save_json(DB_FILE, db)
        bot.send_message(
            chat_id,
            "⚠️ Выдача остановлена: получатель Steam не подтверждён независимо, предложение не отправлялось. "
            "Резерв сохранён. Не отправляйте код повторно; обратитесь к продавцу для ручной проверки.",
        )
        pending_customer_codes.pop(chat_id, None)
        return False

    if outcome == "failed":
        voucher["delivery_state"] = "failed"
        voucher.pop("reserved_asset_ids", None)
        voucher.pop("steamid64", None)
        voucher["delivery_error"] = result_msg[:300]
        save_json(DB_FILE, db)
        bot.send_message(
            chat_id,
            "⚠️ Steam не создал предложение (код не использован). Проверьте настройки приватности инвентаря Steam "
            "и корректность трейд-ссылки, затем отправьте ссылку ещё раз.\n\n"
        )
        pending_customer_codes[chat_id] = code
        return False

    voucher["used"] = True
    voucher["used_at"] = int(time.time())
    voucher["trade_offer_id"] = str(offer_id)
    voucher["delivery_state"] = outcome
    voucher.pop("delivery_error", None)
    save_json(DB_FILE, db)
    updated_cache = apply_reserved_assets_to_cache(updated_cache, vouchers=db.get("vouchers", {}))
    save_json(CACHE_FILE, updated_cache)
    pending_customer_codes.pop(chat_id, None)

    games_str = _safe_delivery_games_summary(picked_games_info)
    if outcome == "sent":
        customer_text = (
            f"✅ Предложение Steam #{offer_id} создано и подтверждение ASF обработано.\n"
            f"📦 Наборы: {games_str} (карточек: {len(selected_assets)} шт.)\n\n"
            "Откройте Steam и проверьте входящее предложение."
        )
    else:
        customer_text = (
            f"⚠️ Предложение Steam #{offer_id} создано, но автоматическое подтверждение не завершилось.\n"
            f"📦 Наборы: {games_str} (карточек: {len(selected_assets)} шт.)\n\n"
            "Не отправляйте код повторно. Проверьте Steam и при необходимости обратитесь к продавцу."
        )
    bot.send_message(chat_id, customer_text)

    if db.get("admin_id"):
        stock = stock_from_inventory_cache(
            updated_cache,
            count_available_sets,
        )
        rem_sets = stock.available_quantity
        stock_warning = ""
        if rem_sets < 5:
            stock_warning = "\n🚨 Критический остаток: меньше 5 полных сетов. Обнови склад и проверь запас."
        elif rem_sets < 10:
            stock_warning = "\n⚠️ Низкий остаток: меньше 10 полных сетов. Проверь запас."
        label = "создано" if outcome == "sent" else "создано, подтверждение требует проверки"
        bot.send_message(
            db["admin_id"],
            f"💰 Предложение Steam {label} ({platform_tag})!\n"
            f"Код: {code}\n"
            f"ID предложения: {offer_id}\n"
            f"Отправлено: {games_str}\n"
            f"Остаток доступных сетов: {rem_sets}" + stock_warning
        )
    return True


# --- КЛАВИАТУРЫ ---

def build_sales_analytics_text():
    """Show stock health and code/offer counts without guessing revenue."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    cache = load_json(CACHE_FILE, {})
    stock_known = isinstance(cache, dict) and bool(cache)
    total_sets = 0
    if stock_known:
        try:
            # The reservation filter deliberately maps corrupted inventory to
            # an empty cache; validate the source first so analytics can label
            # corruption as unknown rather than a genuine zero balance.
            count_available_sets(cache)
            cache = apply_reserved_assets_to_cache(cache)
            total_sets, _ = count_available_sets(cache)
        except (AttributeError, TypeError, ValueError):
            stock_known = False
    summary = summarize_sales(
        db.get("vouchers", {}),
        total_sets,
        cache.get("updated_at") if isinstance(cache, dict) else None,
    )

    updated_at = cache.get("updated_at") if isinstance(cache, dict) else None
    return format_sales_summary(summary, stock_known=stock_known, cache_updated_at=updated_at)


def _get_playerok_monitor_status():
    if playerok_monitor is None:
        return {
            "state": "not_configured" if not playerok_настроен() else "stopped",
            "username": None,
            "last_event_at": None,
            "last_error": None,
            "configured": playerok_настроен(),
            "one_set_mapping_ready": bool(os.getenv("PLAYEROK_ITEM_1_SET_ID", "").strip()),
            "five_set_mapping_ready": bool(os.getenv("PLAYEROK_ITEM_5_SET_ID", "").strip()),
            "mappings_distinct": bool(os.getenv("PLAYEROK_ITEM_1_SET_ID", "").strip() and os.getenv("PLAYEROK_ITEM_5_SET_ID", "").strip() and os.getenv("PLAYEROK_ITEM_1_SET_ID") != os.getenv("PLAYEROK_ITEM_5_SET_ID")),
            "auto_delivery": False,
        }
    return playerok_monitor.status()


def build_playerok_dashboard_text(show_orders=False):
    state = _get_playerok_monitor_status()
    pending_notifications = []
    try:
        with playerok_orders_lock:
            ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
        if not isinstance(ledger, dict) or not isinstance(ledger.get("orders"), dict):
            raise ValueError("Playerok ledger shape is invalid")
        orders = ledger["orders"]
        pending_notifications = list_pending_notifications(ledger)
    except Exception as exc:
        logging.error("Не удалось прочитать журнал Playerok (%s)", type(exc).__name__)
        orders = {}
        ledger_error = True
    else:
        ledger_error = False
    stats = summarize_orders(orders)
    notifications_pending = sum(
        item["delivery_state"] == "pending" for item in pending_notifications
    )
    notifications_review = sum(
        item["delivery_state"] in {"sending", "manual_review"}
        for item in pending_notifications
    )
    state_labels = {
        "not_configured": "Не настроен",
        "stopped": "Остановлен",
        "connecting": "Подключение…",
        "listening": "Авторизация прошла; слушатель запущен",
        "missing_dependency": "Не установлена дополнительная библиотека",
        "error": "Ошибка подключения",
    }
    lines = ["<b>🔵 PLAYEROK — ПАНЕЛЬ ПРОДАВЦА</b>"]
    lines.append(f"Подключение: <b>{html.escape(state_labels.get(state.get('state'), str(state.get('state', 'неизвестно'))))}</b>")
    if state.get("username"):
        lines.append(f"Аккаунт: <code>{html.escape(str(state['username']))}</code>")
    if state.get("last_error"):
        lines.append(f"Последняя ошибка: <code>{html.escape(str(state['last_error']))}</code>")
    if state.get("last_event_at"):
        lines.append("Последнее событие: <code>" + time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(state["last_event_at"])) + "</code>")
    else:
        lines.append("Последнее событие: пока не получено")
    if state.get("last_sync_at"):
        lines.append(
            "Последняя сверка открытых сделок: <code>"
            + time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(state["last_sync_at"]))
            + f"</code> — просмотрено: <b>{int(state.get('last_sync_count') or 0)}</b>"
        )
    if state.get("last_sync_error"):
        lines.append(
            "⚠️ Ошибка первой сверки: <code>"
            + html.escape(str(state["last_sync_error"]))
            + "</code>. Первичная сверка не завершена: слушатель остановлен, поток событий не запущен."
        )
    lines.append(f"Лот на 1 сет: {'✅ ID задан' if state.get('one_set_mapping_ready') else '⚠️ ID не задан'}")
    lines.append(f"Лот на 5 сетов: {'✅ ID задан' if state.get('five_set_mapping_ready') else '⚠️ ID не задан'}")
    if state.get("one_set_mapping_ready") and state.get("five_set_mapping_ready") and not state.get("mappings_distinct"):
        lines.append("🚨 <b>Оба лота имеют одинаковый ID. Заказы будут требовать ручной проверки.</b>")
    lines.extend([
        "",
        "<b>Сделки в локальном журнале</b>",
        f"Всего: <b>{stats['total']}</b> | Оплачено, ожидает данных: <b>{stats['paid']}</b>",
        f"Ожидают трейд-ссылку: <b>{stats['awaiting_trade_url']}</b>",
        f"Трейд-ссылка замечена: <b>{stats['trade_url_received']}</b>",
        f"Отправлено по статусу площадки: <b>{stats['sent']}</b> | Подтверждено: <b>{stats['confirmed']}</b>",
        f"Проблемы: <b>{stats['problem']}</b> | Возвраты: <b>{stats['rolled_back']}</b>",
        f"Ручная проверка: <b>{stats['needs_review']}</b>",
        f"Уведомления: в очереди <b>{notifications_pending}</b> | требуют проверки <b>{notifications_review}</b>",
        "",
        "🚦 Автовыдача и изменение статусов Playerok: <b>ВЫКЛЮЧЕНЫ</b>",
        "ℹ️ Журнал не сохраняет сами трейд-ссылки или текст сообщений.",
    ])
    if ledger_error:
        lines.append("⚠️ Не удалось прочитать журнал. Файл не перезаписывался.")
    if show_orders:
        latest = sorted(orders.values(), key=lambda item: item.get("updated_at") or 0, reverse=True)[:8]
        lines.extend(["", "<b>Последние сделки</b>"])
        for record in latest:
            item_name = html.escape(str(record.get("item_name") or "Лот не определён"))
            deal_id = html.escape(str(record.get("deal_id") or "без ID"))
            status = html.escape(str(record.get("platform_status") or "unknown"))
            fulfillment = html.escape(str(record.get("fulfillment_status") or "unknown"))
            sets = record.get("sets")
            lines.append(f"• <code>{deal_id}</code> — {sets if sets in (1, 5) else '?'} сет. — {status}/{fulfillment} — {item_name}")
        if not latest:
            lines.append("Пока сделок нет.")
    return "\n".join(lines)


def build_playerok_dashboard_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🔄 Обновить", callback_data="podash_refresh"),
        types.InlineKeyboardButton("📋 Последние сделки", callback_data="podash_orders"),
    )
    return markup


def steam_accounts_cmd(message):
    """Показать аккаунты и выбрать безопасный runtime-профиль ASF."""
    try:
        config = загрузить_аккаунты(STEAM_ACCOUNTS_FILE)
    except ValueError:
        bot.send_message(message.chat.id, "⚠️ Конфигурация Steam-аккаунтов повреждена; выбор заблокирован.", reply_markup=build_admin_keyboard())
        return
    selection = load_json(STEAM_SELECTION_FILE, {})
    selected = selection.get("name") or config.get("active")
    markup = types.InlineKeyboardMarkup()
    lines = ["👤 <b>Steam-аккаунты</b>", "Выбор меняет только профиль управления ASF. Торговая web-сессия не переключается автоматически.", ""]
    for name in config.get("accounts", {}):
        try:
            account = выбрать_аккаунт(config, name)
            asf_ok, _ = получить_статус_бота_asf(account["asf_bot"])
            state = "🟢 доступен" if asf_ok else "🟡 проверь ASF"
            marker = " ✅ выбран" if name == selected else ""
            lines.append(f"{html.escape(account['display_name'])} — Steam ID <code>{account['steam_id']}</code> — {state}{marker}")
            markup.add(types.InlineKeyboardButton(f"Выбрать: {account['display_name'][:24]}", callback_data=f"steamaccount:{name}"))
        except (ValueError, TypeError):
            continue
    if len(lines) == 3:
        lines.append("Нет валидных аккаунтов. Секреты и maFile в интерфейсе не показываются.")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=markup, parse_mode="HTML")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("steamaccount:"))
def steam_account_callback(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not call.message or call.message.chat.type != "private" or call.message.chat.id != db.get("admin_id") or not call.from_user or call.from_user.id != db.get("admin_id"):
        return
    name = call.data.split(":", 1)[1]
    try:
        with _store_operation_gate.operation():
            config = загрузить_аккаунты(STEAM_ACCOUNTS_FILE)
            account = выбрать_аккаунт(config, name)
            save_json(STEAM_SELECTION_FILE, {"name": name, "steam_id": account["steam_id"], "selected_at": time.time()})
        bot.answer_callback_query(call.id, "Профиль выбран")
        bot.send_message(call.message.chat.id, f"✅ Выбран профиль ASF: <b>{html.escape(account['display_name'])}</b>.\nТорговая web-сессия не изменена; выдача при несовпадении Steam ID остаётся заблокированной.", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (ValueError, OSError, TypeError):
        bot.answer_callback_query(call.id, "Выбор заблокирован", show_alert=True)


def drain_playerok_admin_notifications(limit=10):
    """Deliver persisted Playerok notifications without retrying uncertain sends."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")

    def send(chat_id, text):
        bot.send_message(chat_id, text, parse_mode="HTML")
        return True

    return drain_pending_notifications(
        PLAYEROK_ORDERS_FILE,
        order_lock=playerok_orders_lock,
        current_chat_id=str(admin_id) if admin_id else None,
        send=send,
        limit=limit,
        logger=logging.getLogger(__name__),
    )


def handle_playerok_event(event):
    """Persist a redacted Playerok event and its administrator notifications."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")

    def notify_admin(text, **kwargs):
        if not admin_id:
            return False
        try:
            bot.send_message(admin_id, text, **kwargs)
            return True
        except Exception as exc:
            logging.warning("Не удалось отправить уведомление Playerok (%s)", type(exc).__name__)
            return False

    event_type = str(event.get("event_type") or "UNKNOWN")
    deal_id = event.get("deal_id")
    core_event = нормализовать_playerok_событие(event)
    trade_link_result = None
    record = None
    outbox_snapshot = None
    created = False
    changed = False
    conflict_deal_id = None
    try:
        with playerok_orders_lock:
            ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
            orders = ledger["orders"]
            notification_added = False
            if deal_id:
                previous_conflicts = {
                    key for key, value in orders.items()
                    if isinstance(value, dict) and value.get("mapping_conflict")
                }
                record, created, changed = upsert_deal(
                    orders,
                    deal_id=deal_id,
                    status=event.get("status") or event_type,
                    item_id=event.get("item_id"),
                    item_name=event.get("item_name"),
                    chat_id=event.get("chat_id"),
                    sets=event.get("sets"),
                    event_type=event_type,
                )
                if record.get("mapping_conflict") and record["deal_id"] not in previous_conflicts:
                    conflict_deal_id = record["deal_id"]
            if event.get("has_trade_url") and event.get("chat_id"):
                matched, trade_link_result = mark_trade_url_received(orders, chat_id=event["chat_id"])
                if matched is not None:
                    record = matched
                    changed = changed or trade_link_result == "recorded"
            if core_event is not None and record is not None:
                if created or changed:
                    # Write-ahead marker bridges the JSON ledger and SQLite inbox.
                    # A crash between these writes is repaired by monitor recovery.
                    record["core_snapshot_sync_pending"] = True
                if record.get("core_snapshot_sync_pending") is True:
                    outbox_snapshot = {
                        key: record.get(key) for key in (
                            "deal_id", "platform_status", "item_id", "sets",
                            "fulfillment_status", "mapping_conflict", "updated_at",
                        )
                    }

            notifications = []
            if admin_id:
                if conflict_deal_id:
                    notifications.append((
                        "mapping_conflict",
                        f"⚠️ Конфликт лота или количества в сделке Playerok <code>{html.escape(str(conflict_deal_id))}</code>. Требуется ручная проверка.",
                    ))
                if created and not event.get("is_initial_sync"):
                    sets_text = str(record.get("sets")) if record and record.get("sets") in (1, 5) else "не определено"
                    item_name = html.escape(str(record.get("item_name") or "лот не сопоставлен")) if record else "лот не сопоставлен"
                    review = " Требуется ручная проверка ID лота." if not record or record.get("sets") not in (1, 5) else ""
                    if record and record.get("platform_status") == "problem_resolved":
                        review += " Спор на площадке закрыт; сделка требует ручной проверки, автовыдача не выполнялась."
                    notifications.append((
                        "deal_created",
                        f"🛒 <b>Новая сделка Playerok</b>\nID: <code>{html.escape(str(deal_id))}</code>\nЛот: {item_name}\nКоличество: {sets_text} сет.\nСтатус: <code>{html.escape(str(record.get('platform_status', 'unknown')))}</code>.\nАвтовыдача выключена.{review}",
                    ))
                elif changed and record and (
                    record.get("platform_status") in {"sent", "confirmed", "rolled_back", "problem", "problem_resolved"}
                    or (record.get("platform_status") == "paid" and event_type.upper() == "ITEM_PAID")
                ):
                    notifications.append((
                        "status_changed",
                        f"🔔 <b>Изменение сделки Playerok</b>\nID: <code>{html.escape(str(record.get('deal_id')))}</code>\nСтатус: <code>{html.escape(str(record.get('platform_status')))}</code>\nАвтовыдача остаётся выключенной."
                        + (" Сделка требует ручной проверки." if record.get("platform_status") == "problem_resolved" else ""),
                    ))
                if event.get("has_trade_url") and trade_link_result:
                    if trade_link_result == "recorded":
                        notifications.append((
                            "trade_url_recorded",
                            f"📥 В чате Playerok замечена трейд-ссылка.\nСделка: <code>{html.escape(str(record.get('deal_id') if record else 'не сопоставлена'))}</code>. Сама ссылка не сохранялась. Проверь сделку вручную; автовыдача выключена.",
                        ))
                    elif trade_link_result == "ambiguous":
                        notifications.append((
                            "trade_url_ambiguous",
                            "⚠️ Трейд-ссылка в Playerok получена в чате с несколькими открытыми сделками. Автоматическое сопоставление запрещено; нужна ручная проверка.",
                        ))
                    elif trade_link_result == "unmatched":
                        notifications.append((
                            "trade_url_unmatched",
                            "⚠️ В Playerok замечена трейд-ссылка, но подходящая открытая сделка не найдена. Нужна ручная проверка.",
                        ))
            for kind, text in notifications:
                notification_added = enqueue_pending_notification(
                    ledger,
                    notification_id=playerok_notification_id(event, kind),
                    chat_id=str(admin_id),
                    text=text,
                ) or notification_added
            if created or changed or notification_added:
                save_playerok_orders(ledger, PLAYEROK_ORDERS_FILE)
    except Exception as exc:
        logging.error("Не удалось обработать событие Playerok (%s)", type(exc).__name__)
        if admin_id:
            notify_admin("⚠️ Не удалось записать событие Playerok в журнал. Автоматических действий не выполнялось.")
        return False

    try:
        if not _enqueue_playerok_core_event(event):
            raise RuntimeError("Playerok core inbox rejected the normalized event")
    except Exception as exc:
        logging.error("Событие Playerok сохранено в основном журнале, но не попало во inbox ядра (%s)", type(exc).__name__)
        if admin_id:
            notify_admin(
                "⚠️ Событие сохранено в журнал Playerok, но не попало в очередь ядра. Проверь локальную базу и статус повторного мониторинга."
            )
        return False

    # Recovery owns the durable marker while relaying a recovered snapshot;
    # PlayerokMonitor clears it only after this callback returns successfully.
    if core_event is not None and record is not None and not event.get("is_recovery_sync"):
        try:
            with playerok_orders_lock:
                ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
                current = ledger["orders"].get(record["deal_id"])
                if isinstance(current, dict) and current.get("core_snapshot_sync_pending") is True:
                    current_snapshot = {
                        key: current.get(key) for key in (
                            "deal_id", "platform_status", "item_id", "sets",
                            "fulfillment_status", "mapping_conflict", "updated_at",
                        )
                    }
                    # Do not clear a marker written by a newer concurrent event.
                    if outbox_snapshot is None or current_snapshot == outbox_snapshot:
                        current["core_snapshot_sync_pending"] = False
                        try:
                            save_playerok_orders(ledger, PLAYEROK_ORDERS_FILE)
                        except Exception:
                            current["core_snapshot_sync_pending"] = True
                            raise
        except Exception as exc:
            logging.error("Playerok inbox принят, но маркер восстановления не очищен (%s)", type(exc).__name__)
            if admin_id:
                notify_admin(
                    "⚠️ Событие Playerok уже записано в очередь ядра, но отметка восстановления не очищена. "
                    "При перезапуске событие будет безопасно отправлено повторно."
                )
            return False

    try:
        reconciliation = _process_playerok_core_inbox(1)
        if reconciliation.ручная_проверка and admin_id:
            with playerok_orders_lock:
                ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
                added = enqueue_pending_notification(
                    ledger,
                    notification_id=playerok_notification_id(event, "core_manual_review"),
                    chat_id=str(admin_id),
                    text=(
                        "⚠️ Событие Playerok не прошло сверку с локальным журналом и каталогом; "
                        "оно переведено в ручную проверку. Используй /playerok_core_preview для диагностики."
                    ),
                )
                if added:
                    save_playerok_orders(ledger, PLAYEROK_ORDERS_FILE)
        if reconciliation.отложено:
            logging.warning("Событие Playerok отложено: локальный ledger или каталог временно недоступен")
    except Exception as exc:
        # The inbox remains durable in processing and is recovered after restart.
        logging.error("Не удалось выполнить read-only сверку Playerok inbox (%s)", type(exc).__name__)

    drain_playerok_admin_notifications()


def _get_playerok_core_store():
    """Лениво открыть локальную базу ядра; monitor не запускает consumer."""
    global _playerok_core_store
    with _playerok_core_store_lock:
        if _playerok_core_store is None:
            _playerok_core_store = SQLiteТорговоеХранилище(TRADING_CORE_DB_FILE)
        return _playerok_core_store


def _recover_trading_core_before_workers():
    """Восстановить существующую SQLite-базу после получения startup guards."""
    if not os.path.isfile(TRADING_CORE_DB_FILE):
        return None

    from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра

    try:
        report = МенеджерВосстановленияТорговогоЯдра(
            _get_playerok_core_store(), пространства=("FunPay", "Playerok"),
        ).восстановить_перед_запуском(старый_процесс_остановлен=True)
    except Exception as exc:
        logging.error(
            "Восстановление торгового ядра не удалось; запуск заблокирован (%s)",
            type(exc).__name__,
        )
        raise SystemExit(26) from exc
    recovered_events = sum(count for _, count in report.истёкших_событий)
    logging.info(
        "Восстановлено торговое ядро: незавершённых выдач=%s, истёкших событий=%s",
        report.незавершённых_выдач_переведено_в_unknown,
        recovered_events,
    )
    return report


def _enqueue_playerok_core_event(event):
    """Записать только минимальное нормализованное событие Playerok в inbox."""
    normalized = нормализовать_playerok_событие(event)
    if normalized is None:
        return True
    _get_playerok_core_store().принять_событие(normalized)
    return True


@_store_operation_gate.operation()
def _повторить_сверку_playerok(deal, item):
    return повторить_сверку_подтверждённой_сделки_playerok(
        DATA_DIR, PlayerokReviewedQuantities(BASE_DIR), _get_playerok_core_store(), deal, item,
    )


def _process_playerok_core_inbox(limit=1):
    """Сверить события Playerok по ручному подтверждению и чтению сделки SDK."""
    global _playerok_quantity_provider
    with _playerok_core_store_lock:
        if _playerok_quantity_provider is None:
            _playerok_quantity_provider = поставщик_подтверждённого_количества_playerok(
                DATA_DIR, BASE_DIR, источник_количества=PlayerokReviewedQuantities(BASE_DIR).lookup,
            )
        quantity_provider = _playerok_quantity_provider
    def load_ledger():
        with playerok_orders_lock:
            return load_playerok_orders(PLAYEROK_ORDERS_FILE, migrate=False)

    def load_products():
        with catalog_lock:
            return load_catalog(PRODUCTS_FILE)

    steam_planner = None
    if os.getenv("CARDBOT_PLAYEROK_STEAM_RESERVATION") == "1":
        from services.playerok_steam_runtime import создать_планировщик_steam_playerok
        steam_planner = создать_планировщик_steam_playerok(DATA_DIR, BASE_DIR, _get_playerok_core_store())

    consumer = PlayerokInboxConsumer(
        _get_playerok_core_store(),
        загрузить_ledger=load_ledger,
        загрузить_каталог=load_products,
        загрузить_количество=quantity_provider,
        проверить_возврат=поставщик_сверки_возврата_playerok(BASE_DIR),
        планировать_steam=steam_planner,
    )
    if steam_planner is None:
        return consumer.обработать(limit)
    # Старые маршруты выбирают и сохраняют активы под тем же замком.
    with delivery_lock:
        return consumer.обработать(limit)


def _process_playerok_core_batch(limit):
    """Обработать inbox без внешних торговых действий и доставить уведомления администратору."""
    try:
        return _process_playerok_core_inbox(limit)
    finally:
        drain_playerok_admin_notifications()


def start_funpay_core_inbox_worker():
    """Не запускать резервирование без явно проверенного источника лота."""
    global _funpay_core_runtime
    from services.funpay_reconciliation_runtime import (
        FunPayReconciliationRuntime, РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА, РЕЖИМ_АТТЕСТАЦИЙ,
    )

    mode = os.getenv("FUNPAY_CORE_RECONCILIATION", "")
    if mode not in (РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА, РЕЖИМ_АТТЕСТАЦИЙ):
        return False
    if _funpay_core_runtime is None:
        def load_products():
            with catalog_lock:
                return load_catalog(PRODUCTS_FILE)

        _funpay_core_runtime = FunPayReconciliationRuntime(
            источник_связи=FunPayReviewedBindings(BASE_DIR).lookup,
            store_factory=_get_playerok_core_store, data_root=DATA_DIR,
            catalog_loader=load_products, guard=_store_operation_gate.operation(),
            logger=logging.getLogger(__name__),
        )
    try:
        return _funpay_core_runtime.start(mode)
    except Exception as exc:
        logging.error("Не удалось запустить сверку очереди FunPay (%s)", type(exc).__name__)
        return False


def _stop_funpay_core_inbox_worker():
    if _funpay_core_runtime is not None and not _funpay_core_runtime.stop():
        logging.warning("Фоновая сверка FunPay ещё завершает текущую операцию.")


def start_playerok_core_inbox_worker():
    """Запустить локальную обработку inbox и резервирование подтверждённых оплат Playerok."""
    global _playerok_core_worker_thread
    configured = playerok_настроен()
    database_exists = os.path.isfile(TRADING_CORE_DB_FILE)
    if not configured and not database_exists:
        return False
    if (
        _playerok_core_worker_thread is not None
        and _playerok_core_worker_thread.is_alive()
    ):
        # Поток, которому уже отправлен stop, ещё завершает текущую итерацию.
        # Не сообщаем об успешном запуске и не создаём параллельный worker.
        if _playerok_core_worker_stop.is_set():
            return False
        return True
    _playerok_core_worker_stop.clear()
    try:
        worker = PlayerokInboxWorker(
            _store_operation_gate.operation()(_process_playerok_core_batch),
            batch_size=10,
            interval_seconds=15,
            logger=logging.getLogger(__name__),
        )
        thread = threading.Thread(
            target=worker.run,
            args=(_playerok_core_worker_stop,),
            name="playerok-core-inbox",
            daemon=True,
        )
        thread.start()
    except Exception as exc:
        _playerok_core_worker_stop.set()
        _playerok_core_worker_thread = None
        logging.error(
            "Не удалось запустить фоновую сверку очереди Playerok (%s)",
            type(exc).__name__,
        )
        return False
    _playerok_core_worker_thread = thread
    return True


def _stop_playerok_core_inbox_worker():
    """Попросить worker остановиться и ограниченно дождаться завершения."""
    _playerok_core_worker_stop.set()
    thread = _playerok_core_worker_thread
    if thread is None:
        return
    try:
        thread.join(timeout=3)
    except Exception as exc:
        logging.warning(
            "Не удалось штатно дождаться остановки Playerok worker (%s)",
            type(exc).__name__,
        )


def handle_playerok_monitor_status(status):
    state = status.get("state")
    if state not in {"listening", "missing_dependency", "error"}:
        return
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    if not admin_id:
        return
    messages = {
        "listening": (
            "🟢 Playerok: аккаунт авторизован, слушатель событий запущен. "
            f"При запуске просмотрено открытых сделок: {int(status.get('last_sync_count') or 0)}. "
            + (f"Сверка не завершилась: {status.get('last_sync_error')}. " if status.get("last_sync_error") else "")
            + "Сделки только наблюдаются; автовыдача выключена."
        ),
        "missing_dependency": "⚠️ Playerok: не установлена дополнительная библиотека. Запусти configure_playerok.bat только после прочтения предупреждения о неофициальном API.",
        "error": f"⚠️ Playerok: подключение остановилось ({html.escape(str(status.get('last_error') or 'неизвестная ошибка'))}). Проверь статус вручную; автоматических действий не выполнялось.",
    }
    try:
        bot.send_message(admin_id, messages[state], parse_mode="HTML")
    except Exception:
        logging.exception("Не удалось сообщить администратору о состоянии монитора Playerok")


def start_playerok_monitor():
    global playerok_monitor
    access = получить_доступ_playerok()
    playerok_monitor = PlayerokMonitor(
        token=access.secret,
        key_auth=access.mode == "api_key",
        user_agent=os.getenv("PLAYEROK_USER_AGENT", ""),
        one_set_item_id=os.getenv("PLAYEROK_ITEM_1_SET_ID", ""),
        five_set_item_id=os.getenv("PLAYEROK_ITEM_5_SET_ID", ""),
        on_event=_store_operation_gate.operation()(handle_playerok_event),
        on_status=handle_playerok_monitor_status,
        recovery_ledger=(PLAYEROK_ORDERS_FILE, playerok_orders_lock),
        recovery_operation=_store_operation_gate.operation,
    )
    if access.secret:
        playerok_monitor.start()
    else:
        logging.info("Монитор Playerok не настроен; аккаунт Playerok не использовался.")


def stop_playerok_monitor():
    monitor = playerok_monitor
    if monitor is None:
        return
    try:
        if not monitor.stop(timeout=10):
            logging.warning("Не удалось штатно дождаться остановки Playerok monitor за 10 секунд.")
    except Exception as exc:
        logging.warning(
            "Не удалось штатно остановить Playerok monitor (%s).",
            type(exc).__name__,
        )

ADMIN_MAIN_MENU = "🏠 Главное меню"
ADMIN_BACK_MENU = "⬅️ Назад"
admin_menu_state = {}
pending_steam_password_admin = set()
catalog_wizard_drafts = {}
restart_requested = False
update_restart_requested = False

def build_admin_keyboard():
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    section = admin_menu_state.get(admin_id, "main")
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)

    if section == "stock":
        markup.add("🔄 Обновить кэш склада", "📊 Остатки в кэше")
        markup.add(ADMIN_BACK_MENU)
    elif section == "orders":
        markup.add("🟢 FunPay — сводка", "📋 Заказы FunPay")
        markup.add("🔵 Playerok — панель", "📋 Сделки Playerok")
        markup.add(ADMIN_BACK_MENU)
    elif section == "funpay":
        fp_cfg = load_json(FP_CONFIG_FILE, {})
        fp_key = str(fp_cfg.get("golden_key", "")).strip()
        fp_key_label = "🔑 Ключ FunPay: задан 🟢" if fp_key else "🔑 Ключ FunPay: НЕ задан 🔴"
        markup.add(fp_key_label)
        fp_cfg = load_json(FP_CONFIG_FILE, {})
        delivery_on = fp_cfg.get("auto_delivery_funpay", False) is True
        input_on = fp_cfg.get("allow_chat_trade_url", True) is True
        markup.add("🚦 Автовыдача: ВКЛ 🟢" if delivery_on else "🚦 Автовыдача: ВЫКЛ 🔴")
        markup.add("📨 Приём ссылок: ВКЛ 🟢" if input_on else "📨 Приём ссылок: ВЫКЛ 🔴")
        markup.add("📋 Панель FunPay — сводка", "📋 Последние заказы FunPay")
        markup.add("🔄 Проверить соединение FunPay", ADMIN_BACK_MENU)
    elif section == "playerok":
        markup.add("🔵 Playerok — панель", "📋 Последние сделки Playerok")
        markup.add(ADMIN_BACK_MENU)
    elif section == "sales":
        markup.add("📈 Продажи и склад", "📊 Остатки в кэше")
        markup.add("🔄 Обновить кэш склада", ADMIN_BACK_MENU)
    elif section == "tools":
        markup.add("📚 Каталог", "📝 Добавить товар")
        markup.add("🧾 Журнал каталога")
        markup.add("📦 Сравнить поставщиков", "📦 Каталог поставщика")
        markup.add("🛒 Предпросмотр закупки")
        markup.add("📏 Пороги склада", "🔁 Предпросмотр пополнения")
        markup.add("💰 Предпросмотр цен", "💹 Сценарий цены")
        markup.add("📈 Анализ спроса", "📊 Рынок")
        markup.add("💼 Финансы", "🧩 Модули")
        markup.add("🧠 ИИ-консультант")
        markup.add("🛑 Автоматизация")
        markup.add("❓ Помощь", ADMIN_BACK_MENU)
    elif section == "settings":
        auto_label = "⚙️ Автозапуск Windows: ВКЛ 🟢" if is_autostart_enabled() else "⚙️ Автозапуск Windows: ВЫКЛ 🔴"
        markup.add(auto_label)
        markup.add("🔐 Авторизация Steam", "👤 Steam-аккаунты")
        markup.add("🔄 Проверить состояние бота")
        markup.add("🔎 Проверить Steam-предложения")
        markup.add("🛡 Статус watchdog")
        markup.add("🔎 Проверить обновления")
        markup.add("🔁 Перезапустить бота", ADMIN_BACK_MENU)
    else:
        markup.add("📦 Склад", "🛒 Заказы")
        markup.add("📊 Аналитика", "🧰 Инструменты")
        markup.add("🔄 Состояние системы")
        markup.add("⚙️ Настройки", "❓ Помощь")
    return markup

def build_customer_keyboard():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add("🛍 Каталог")
    markup.add("🔗 Где взять трейд-ссылку?", "❓ Как отправить трейд-ссылку?")
    return markup

def get_tradeurl_help_markup():
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🌐 Открыть мою трейд-ссылку в Steam", url="https://steamcommunity.com/id/me/tradeoffers/privacy#trade_offer_access_url"))
    return markup

def _storefront_inline_markup(products, query=None):
    markup = types.InlineKeyboardMarkup()
    for product in select_storefront_products(products, query=query, limit=20):
        safe_product_id = redact_text(product.product_id)
        if safe_product_id != product.product_id:
            continue
        callback_data = f"shop:{product.product_id}"
        if len(callback_data.encode("utf-8")) > 64:
            continue
        label = redact_text(product.name.strip())[:40]
        markup.add(types.InlineKeyboardButton(f"🔎 {label}", callback_data=callback_data))
    return markup if markup.keyboard else None


@bot.message_handler(commands=["shop"])
def storefront_cmd(message):
    """Show the public catalog without reserving or selling anything."""
    try:
        products = load_catalog(PRODUCTS_FILE)
        query = (message.text or "").partition(" ")[2].strip() or None
        text = build_storefront_preview(products, query=query)
        reply_markup = _storefront_inline_markup(products, query) or build_customer_keyboard()
    except (OSError, TypeError, ValueError):
        text = "⚠️ Каталог временно недоступен; покупка и выдача не выполнялись."
        reply_markup = build_customer_keyboard()
    bot.send_message(message.chat.id, text, reply_markup=reply_markup, parse_mode="HTML")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("shop:"))
def storefront_product_callback(call):
    """Show a public product detail card; no reservation or purchase occurs."""
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        logging.exception("Could not acknowledge storefront callback.")
    product_id = call.data.partition(":")[2].strip()
    try:
        product = next((item for item in load_catalog(PRODUCTS_FILE) if item.product_id == product_id), None)
    except (OSError, TypeError, ValueError):
        product = None
    if product is None:
        bot.send_message(call.message.chat.id, "⚠️ Товар не найден в локальном каталоге; операция не выполнялась.", reply_markup=build_customer_keyboard())
        return
    bot.send_message(call.message.chat.id, build_product_detail(product), reply_markup=build_customer_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["help"])
def admin_help_cmd(message):
    """Show the safe, admin-only Telegram command reference."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    bot.send_message(
        message.chat.id,
        build_admin_help_text(),
        reply_markup=build_admin_keyboard(),
        parse_mode="HTML",
    )


@bot.message_handler(commands=["purchase_preview"])
def purchase_preview_cmd(message):
    """Show a dry-run purchase plan from explicit local candidates only."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    try:
        text = build_purchase_preview(load_purchase_candidates(PURCHASE_CANDIDATES_FILE))
    except ValueError:
        text = (
            "⚠️ Файл предложений закупки повреждён или содержит неполные данные. "
            "План заблокирован; покупка и импорт не выполнялись."
        )
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


def _append_catalog_audit(event, product_id, actor_id, details=None):
    """Best-effort audit after a local save; report failure without claiming rollback."""
    try:
        append_catalog_event(CATALOG_AUDIT_FILE, event, product_id, actor_id, details)
        return True
    except (OSError, TypeError, ValueError):
        logging.exception("Не удалось записать журнал каталога")
        return False


@bot.message_handler(commands=["catalog_wizard"])
def catalog_wizard_cmd(message):
    """Start a local-only step-by-step catalog entry wizard."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id")
            or not message.from_user or message.from_user.id != db.get("admin_id")):
        return
    catalog_wizard_drafts[message.chat.id] = CatalogWizardDraft()
    bot.send_message(message.chat.id, catalog_wizard_drafts[message.chat.id].prompt(), reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_add"])
@_store_operation_gate.operation()
def catalog_add_cmd(message):
    """Добавить метаданные товара в локальный каталог; без операций продажи."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    if len(parts) != 11:
        bot.send_message(message.chat.id, "Формат: /catalog_add или /catalog_update id|category|name|source|source_id|purchase|sale|currency|quantity|delivery|risk", reply_markup=build_admin_keyboard())
        return
    try:
        product = Product(parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip(), parts[4].strip(), Decimal(parts[5].strip()), Decimal(parts[6].strip()), parts[7].strip(), int(parts[8].strip()), parts[9].strip(), parts[10].strip())
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            save_catalog(PRODUCTS_FILE, upsert_product(products, product))
            audit_ok = _append_catalog_audit("add", product.product_id, message.from_user.id)
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Товар <code>{_safe_html_text(product.product_id)}</code> добавлен в локальный каталог.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except OSError:
        bot.send_message(message.chat.id, "⚠️ Каталог не сохранён: ошибка локального хранилища. Проверь диск и права доступа.", reply_markup=build_admin_keyboard())
    except (ValueError, ArithmeticError):
        bot.send_message(message.chat.id, "⚠️ Товар не добавлен: неверные данные или такой ID уже существует.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_update"])
@_store_operation_gate.operation()
def catalog_update_cmd(message):
    """Заменить существующую запись товара в локальном каталоге."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    if len(parts) != 11:
        bot.send_message(message.chat.id, "Формат: /catalog_update id|category|name|source|source_id|purchase|sale|currency|quantity|delivery|risk", reply_markup=build_admin_keyboard())
        return
    try:
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            existing = next((item for item in products if item.product_id == parts[0].strip()), None)
            product = Product(
                parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip(),
                parts[4].strip(), Decimal(parts[5].strip()), Decimal(parts[6].strip()),
                parts[7].strip(), int(parts[8].strip()), parts[9].strip(), parts[10].strip(),
                existing.funpay_lot_id if existing else None,
                existing.funpay_sets_per_item if existing else None,
                existing.playerok_item_id if existing else None,
                existing.playerok_sets_per_item if existing else None,
                catalog_active=existing.catalog_active if existing else None,
                funpay_units_per_item=existing.funpay_units_per_item if existing else None,
                playerok_units_per_item=existing.playerok_units_per_item if existing else None,
            )
            save_catalog(PRODUCTS_FILE, update_product(products, product))
            audit_ok = _append_catalog_audit("update", product.product_id, message.from_user.id)
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Товар <code>{_safe_html_text(product.product_id)}</code> обновлён в локальном каталоге.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except OSError:
        bot.send_message(message.chat.id, "⚠️ Каталог не сохранён: ошибка локального хранилища. Проверь диск и права доступа.", reply_markup=build_admin_keyboard())
    except (ValueError, ArithmeticError):
        bot.send_message(message.chat.id, "⚠️ Товар не обновлён: неверные данные или ID отсутствует в каталоге.", reply_markup=build_admin_keyboard())

@bot.message_handler(commands=["catalog_quantity_set"])
@_store_operation_gate.operation()
def catalog_quantity_set_cmd(message):
    """Set only the catalog quantity metadata; does not alter a real warehouse."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    if len(parts) != 2:
        bot.send_message(message.chat.id, "Формат: /catalog_quantity_set product_id|quantity", reply_markup=build_admin_keyboard())
        return
    product_id, quantity_text = (part.strip() for part in parts)
    try:
        quantity = int(quantity_text)
        if quantity < 0:
            raise ValueError
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            existing = next((item for item in products if item.product_id == product_id), None)
            if existing is None:
                raise ValueError
            updated = replace_product(existing, quantity=quantity)
            save_catalog(PRODUCTS_FILE, update_product(products, updated))
            audit_ok = _append_catalog_audit("quantity_set", product_id, message.from_user.id, {"quantity": quantity})
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Локальное количество товара <code>{_safe_html_text(product_id)}</code> установлено: {quantity}. Реальный склад и выдача не изменялись.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (OSError, ValueError, ArithmeticError, TypeError):
        bot.send_message(message.chat.id, "⚠️ Количество не изменено: проверь ID товара и неотрицательное целое число.", reply_markup=build_admin_keyboard())


def _parse_catalog_binding_quantity(value):
    """Различать старые наборы Steam и явное число единиц цифрового товара."""
    value = value.strip()
    if value in ("1", "5"):
        return "sets", int(value)
    match = re.fullmatch(r"units=([0-9]{1,6})", value, re.ASCII)
    if match is not None:
        units = int(match.group(1))
        if 1 <= units <= 100_000:
            return "units", units
    raise ValueError("Недопустимое количество для привязки")


@bot.message_handler(commands=["catalog_funpay_bind"])
@_store_operation_gate.operation()
def catalog_funpay_bind_cmd(message):
    """Set or remove only the local catalog's explicit FunPay lot metadata."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    removing = len(parts) == 3 and parts[1].strip().lower() == "remove"
    if (removing and parts[2].strip() != "CONFIRM") or (
        not removing and (len(parts) != 4 or parts[3].strip() != "CONFIRM")
    ):
        bot.send_message(
            message.chat.id,
            "Формат: /catalog_funpay_bind product_id|lot_id|1 или 5 или units=N|CONFIRM. Удаление: product_id|remove|CONFIRM.",
            reply_markup=build_admin_keyboard(),
        )
        return
    product_id = parts[0].strip()
    lot_id = None if removing else parts[1].strip()
    try:
        kind, quantity = (None, None) if removing else _parse_catalog_binding_quantity(parts[2])
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            if kind == "units":
                updated = set_funpay_units_binding(products, product_id, lot_id, quantity)
            else:
                updated = set_funpay_lot_binding(products, product_id, lot_id, quantity)
            save_catalog(PRODUCTS_FILE, updated)
            saved_product = next(item for item in updated if item.product_id == product_id)
            details = {"removed": True} if removing else {
                "lot_id": saved_product.funpay_lot_id,
                ("units_per_item" if kind == "units" else "sets_per_item"): quantity,
            }
            audit_ok = _append_catalog_audit(
                "funpay_lot_unbind" if removing else "funpay_lot_bind",
                product_id,
                message.from_user.id,
                details,
            )
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        quantity_text = f"единиц товара на продажу {quantity}" if kind == "units" else f"размер набора {quantity}"
        outcome = "Привязка удалена" if removing else (
            f"Привязка к лоту FunPay {saved_product.funpay_lot_id}, {quantity_text}"
        )
        bot.send_message(
            message.chat.id,
            f"✅ {outcome} записана только в локальный каталог товара <code>{_safe_html_text(product_id)}</code>. "
            f"Лот FunPay не изменён, резерв и выдача не запускались.{warning}",
            reply_markup=build_admin_keyboard(),
            parse_mode="HTML",
        )
    except (OSError, ValueError, ArithmeticError, TypeError):
        bot.send_message(
            message.chat.id,
            "⚠️ Привязка не изменена: проверь product ID, числовой lot ID, размер набора (1/5) или units=N (1–100000) и уникальность лота.",
            reply_markup=build_admin_keyboard(),
        )


@bot.message_handler(commands=["playerok_key_status", "playerok_setup"])
def playerok_key_status_cmd(message):
    """Ключ настраивается только локально. Telegram не принимает секреты."""
    db = load_json(DB_FILE, {"admin_id": None})
    if (not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id")
            or not message.from_user or message.from_user.id != db.get("admin_id")):
        return
    try:
        access = получить_доступ_playerok()
        mode = {"api_key": "API-ключ настроен", "legacy": "Браузерный токен устарел"}[access.mode]
        if not access.secret:
            mode = "Ключ не настроен"
    except (ValueError, RuntimeError, OSError):
        mode = "Не удалось прочитать локальную настройку"
    bot.send_message(
        message.chat.id,
        f"Playerok — {mode}.\n"
        "Настройка выполняется на компьютере через configure_playerok_key.ps1. "
        "Не отправляйте ключ в Telegram. Проверка статуса не обращается к площадке.",
    )


@bot.message_handler(commands=["playerok_core_preview"])
def playerok_core_preview_cmd(message):
    """Сверить сохранённую сделку Playerok с общим контрактом без записи."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    deal_id = message.text.partition(" ")[2].strip() if message.text else ""
    if not deal_id or len(deal_id) > 128 or any(ord(char) < 32 for char in deal_id):
        bot.send_message(
            message.chat.id,
            "Формат: /playerok_core_preview deal_id. Команда только читает локальные данные.",
            reply_markup=build_admin_keyboard(),
        )
        return
    try:
        with playerok_orders_lock:
            ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
        matches = [
            record for record in ledger.get("orders", {}).values()
            if isinstance(record, dict) and record.get("deal_id") == deal_id
        ]
        if len(matches) != 1:
            text = "Сделка не найдена в локальном журнале." if not matches else "В журнале несколько записей с этим ID; нужна ручная сверка."
        else:
            with catalog_lock:
                products = load_catalog(PRODUCTS_FILE)
            result = разрешить_и_проецировать_playerok_заказ(matches[0], products)
            if result.заказ is None:
                text = (
                    f"⚠️ Сделка <code>{html.escape(deal_id)}</code> не разрешена в общем каталоге. "
                    f"Причина: <code>{html.escape(result.причина or 'unknown')}</code>. Нужна ручная проверка."
                )
            else:
                order = result.заказ
                text = (
                    f"🔎 <b>Предпросмотр Playerok → торговое ядро</b>\n"
                    f"Сделка: <code>{html.escape(order.идентификатор)}</code>\n"
                    f"Товар: <code>{html.escape(order.товар_id)}</code>\n"
                    f"Количество: {order.количество}\n"
                    f"Состояние: <code>{html.escape(order.состояние.value)}</code>\n"
                    "Режим read-only: ledger, резерв и выдача не изменялись."
                )
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        text = "⚠️ Предпросмотр заблокирован: локальный журнал или каталог недоступен либо повреждён."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["catalog_playerok_bind"])
@_store_operation_gate.operation()
def catalog_playerok_bind_cmd(message):
    """Изменить только явную локальную привязку объявления Playerok."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    removing = len(parts) == 3 and parts[1].strip().lower() == "remove"
    if (removing and parts[2].strip() != "CONFIRM") or (
        not removing and (len(parts) != 4 or parts[3].strip() != "CONFIRM")
    ):
        bot.send_message(
            message.chat.id,
            "Формат: /catalog_playerok_bind product_id|item_id|1 или 5 или units=N|CONFIRM. Удаление: product_id|remove|CONFIRM.",
            reply_markup=build_admin_keyboard(),
        )
        return
    product_id = parts[0].strip()
    item_id = None if removing else parts[1].strip()
    try:
        kind, quantity = (None, None) if removing else _parse_catalog_binding_quantity(parts[2])
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            if kind == "units":
                updated = set_playerok_units_binding(products, product_id, item_id, quantity)
            else:
                updated = set_playerok_item_binding(products, product_id, item_id, quantity)
            save_catalog(PRODUCTS_FILE, updated)
            saved_product = next(item for item in updated if item.product_id == product_id)
            audit_ok = _append_catalog_audit(
                "playerok_item_unbind" if removing else "playerok_item_bind",
                product_id,
                message.from_user.id,
                {"removed": True} if removing else {
                    "item_id": saved_product.playerok_item_id,
                    ("units_per_item" if kind == "units" else "sets_per_item"): quantity,
                },
            )
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        quantity_text = f"единиц товара на продажу {quantity}" if kind == "units" else f"размер набора {quantity}"
        outcome = "Привязка удалена" if removing else (
            f"Привязка к объявлению Playerok {_safe_html_text(saved_product.playerok_item_id)}, {quantity_text}"
        )
        bot.send_message(
            message.chat.id,
            f"✅ {outcome} записана только в локальный каталог товара <code>{_safe_html_text(product_id)}</code>. "
            f"Объявление Playerok не изменено, резерв и выдача не запускались.{warning}",
            reply_markup=build_admin_keyboard(), parse_mode="HTML",
        )
    except (OSError, ValueError, ArithmeticError, TypeError):
        bot.send_message(
            message.chat.id,
            "⚠️ Привязка не изменена: проверь product ID, точный item ID, размер набора (1/5) или units=N (1–100000) и уникальность объявления.",
            reply_markup=build_admin_keyboard(),
        )


@bot.message_handler(commands=["catalog_funpay_preview"])
def catalog_funpay_preview_cmd(message):
    """Read-only candidate match between a Cardinal event, ledger, and catalog."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.split(maxsplit=1) if message.text else []
    if len(parts) != 2:
        bot.send_message(
            message.chat.id,
            "Формат: /catalog_funpay_preview funpay_order_id",
            reply_markup=build_admin_keyboard(),
        )
        return
    order_id = parts[1].strip().lstrip("#")
    try:
        with funpay_orders_lock:
            ledger = load_funpay_orders()
        order_rows = [
            record for record in ledger.get("orders", {}).values()
            if isinstance(record, dict)
            and str(record.get("funpay_order_number", "")).lstrip("#").upper() == order_id.upper()
        ]
        if len(order_rows) != 1:
            raise ValueError("order is missing or ambiguous")
        event = read_order_event(os.path.join(DATA_DIR, "funpay_cardinal_inbox"), order_id)
        if event["lot_id"] is None:
            text = (
                "ℹ️ Событие Cardinal сохранено без кандидата на лот. "
                "Сопоставление требует ручной проверки."
            )
        else:
            try:
                with catalog_lock:
                    products = load_catalog(PRODUCTS_FILE)
            except (OSError, ValueError, TypeError):
                text = (
                    "⚠️ Локальный каталог недоступен или повреждён. "
                    "Ledger, каталог и склад не изменялись; выдача не запускалась."
                )
            else:
                candidate = preview_catalog_mapping_for_order(order_id, order_rows[0], event, products)
                if candidate is None:
                    raise ValueError("catalog mapping is not uniquely verifiable")
                product_id, sets_per_item = candidate
                product = next(item for item in products if item.product_id == product_id)
                text = (
                    f"⚠️ Кандидат каталога: <b>{_safe_html_text(product.name)}</b> "
                    f"(<code>{_safe_html_text(product_id)}</code>), наборов: {sets_per_item}.\n"
                    "ID Cardinal выводится из описания заказа, поэтому соответствие не подтверждено. "
                    "Ledger и склад не изменялись; резерв и выдача не запускались."
                )
    except (OSError, ValueError, TypeError, KeyError):
        text = (
            "ℹ️ Уникальное сопоставление заказа с локальным товаром не найдено. "
            "Ledger, каталог и склад не изменялись; выдача не запускалась."
        )
    bot.send_message(
        message.chat.id,
        text,
        reply_markup=build_admin_keyboard(),
        parse_mode="HTML",
    )


@bot.message_handler(commands=["catalog_remove"])
@_store_operation_gate.operation()
def catalog_remove_cmd(message):
    """Удалить метаданные товара из локального каталога, не меняя склад."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    product_id = message.text.partition(" ")[2].strip() if message.text else ""
    if not product_id:
        bot.send_message(message.chat.id, "Формат: /catalog_remove <product_id>", reply_markup=build_admin_keyboard())
        return
    try:
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            product = next((item for item in products if item.product_id == product_id), None)
            if product is not None and product.quantity > 0:
                bot.send_message(
                    message.chat.id,
                    "⚠️ Товар не удалён: сначала установи локальное количество в 0 командой /catalog_quantity_set.",
                    reply_markup=build_admin_keyboard(),
                )
                return
            save_catalog(PRODUCTS_FILE, remove_product(products, product_id))
            audit_ok = _append_catalog_audit("remove", product_id, message.from_user.id)
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Товар <code>{_safe_html_text(product_id)}</code> удалён из локального каталога.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (OSError, ValueError):
        bot.send_message(message.chat.id, "⚠️ Товар не удалён: каталог повреждён или ID не найден.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_price_set"])
@_store_operation_gate.operation()
def catalog_price_set_cmd(message):
    """Set only local catalog prices; marketplace prices are never changed."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    if len(parts) != 3:
        bot.send_message(message.chat.id, "Формат: /catalog_price_set product_id|purchase_price|sale_price", reply_markup=build_admin_keyboard())
        return
    product_id, purchase_text, sale_text = (part.strip() for part in parts)
    try:
        purchase_price = Decimal(purchase_text)
        sale_price = Decimal(sale_text)
        if not purchase_price.is_finite() or not sale_price.is_finite():
            raise ValueError
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            existing = next((item for item in products if item.product_id == product_id), None)
            if existing is None:
                raise ValueError
            updated = replace_product(existing, purchase_price=purchase_price, sale_price=sale_price)
            save_catalog(PRODUCTS_FILE, update_product(products, updated))
            audit_ok = _append_catalog_audit("price_set", product_id, message.from_user.id, {"purchase_price": str(purchase_price), "sale_price": str(sale_price)})
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        margin_warning = " ⚠️ Продажная цена ниже закупочной: проверь экономику." if sale_price < purchase_price else ""
        bot.send_message(message.chat.id, f"✅ Локальные цены <code>{_safe_html_text(product_id)}</code>: закупка {purchase_price}, продажа {sale_price}. Цены на FunPay/Playerok не изменялись.{margin_warning}{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (OSError, ValueError, ArithmeticError, TypeError):
        bot.send_message(message.chat.id, "⚠️ Цены не изменены: проверь ID товара и неотрицательные числа.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_audit"])
def catalog_audit_cmd(message):
    """Show the local catalog change history; no external operation is performed."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        events = load_catalog_events(CATALOG_AUDIT_FILE, 20)
    except ValueError:
        bot.send_message(message.chat.id, "⚠️ Журнал каталога повреждён; просмотр заблокирован.", reply_markup=build_admin_keyboard())
        return
    lines = ["🧾 <b>Журнал каталога</b>"]
    if not events:
        lines.append("Журнал пуст.")
    for event in reversed(events):
        details = event.get("details") if isinstance(event.get("details"), dict) else {}
        event_name = _safe_html_text(str(event.get("event", "unknown"))[:64])
        product_id = _safe_html_text(str(event.get("product_id", "unknown"))[:64])
        suffix = f" количество={_safe_html_text(str(details['quantity'])[:32])}" if "quantity" in details else ""
        if event.get("event") == "pricing_dry_run":
            proposal = details.get("proposed_price")
            proposal_text = "остановлено" if proposal is None else str(proposal)[:64]
            status = _safe_html_text(str(details.get("status", "unknown"))[:32])
            suffix += f" статус={status}; предложение={_safe_html_text(proposal_text)}"
        line = f"• {event_name}: <code>{product_id}</code>{suffix}"
        if len("\n".join((*lines, line, "ℹ️ Журнал отражает только локальные изменения метаданных."))) > 3400:
            marker = "… журнал сокращён по ограничению размера сообщения."
            if len("\n".join((*lines, marker, "ℹ️ Журнал отражает только локальные изменения метаданных."))) <= 3500:
                lines.append(marker)
            break
        lines.append(line)
    lines.append("ℹ️ Журнал отражает только локальные изменения метаданных.")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["pricing_preview"])
def pricing_preview_cmd(message):
    """Показать расчёт себестоимости и прибыли без изменения цен."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        products = load_catalog(PRODUCTS_FILE)
        lines = ["💰 <b>Предпросмотр цены и прибыли до комиссий</b>"]
        for item in products[:20]:
            expenses = РасходыТовара(закупка=item.purchase_price)
            calculation = expenses.рассчитать(item.sale_price)
            margin = "—" if calculation.маржа is None else f"{calculation.маржа * 100:.2f}%"
            if calculation.прибыль < 0:
                result_label = "убыток до комиссий"
            elif calculation.прибыль == 0:
                result_label = "безубыточно до комиссий"
            else:
                result_label = "прибыль до комиссий"
            lines.append(f"• <b>{_safe_html_text(item.name)}</b> <code>{_safe_html_text(item.product_id)}</code>: себестоимость {expenses.себестоимость} {_safe_html_text(item.currency)}, цена {item.sale_price}, результат: {result_label} {calculation.прибыль}, маржа до комиссий {margin}")
        if len(lines) == 1:
            lines.append("Каталог пуст; расчёт не выполнен.")
        lines.append("ℹ️ Прибыль до комиссий: комиссии площадки и другие расходы не включены. Read-only/dry-run: цены и лоты не изменялись.")
    except (TypeError, ValueError, ArithmeticError):
        lines = ["⚠️ Расчёт заблокирован: каталог содержит неполные или некорректные данные."]
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["pricing_dry_run"])
def pricing_dry_run_cmd(message):
    """Calculate a constrained price from explicit inputs; never update listings."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = (getattr(message, "text", "") or "").split()
    if len(parts) != 5:
        bot.send_message(message.chat.id, "Формат: /pricing_dry_run себестоимость комиссия_доля целевая_маржа базовая_цена (доля: 0–<1; суммы в одной валюте).", reply_markup=build_admin_keyboard())
        return
    try:
        expenses = РасходыТовара(закупка=parts[1], комиссия_продажи=parts[2])
        constraints = ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, минимальная_маржа=parts[3])
        result = рассчитать_цену(expenses, constraints, parts[4])
        shown = "остановлено" if result.цена is None else str(result.цена)
        floor_shown = (
            "не рассчитывалась" if result.минимальная_рентабельная_цена is None
            else str(result.минимальная_рентабельная_цена)
        )
        text = (f"🔎 <b>DRY RUN цены</b>\nСтатус: {html.escape(result.статус)}\n"
                f"Предложение: {html.escape(shown)}\nМинимальная цена с заданной маржой: {html.escape(floor_shown)}\n"
                "ℹ️ Только расчёт по введённым значениям. Рыночные данные не использованы; каталог и лоты не изменялись.")
        audit_ok = _append_catalog_audit(
            "pricing_dry_run",
            "manual-input",
            message.from_user.id,
            {
                "inputs": {
                    "cost": parts[1],
                    "fee_fraction": parts[2],
                    "target_margin": parts[3],
                    "base_price": parts[4],
                },
                "status": result.статус,
                "reason": result.причина,
                "proposed_price": None if result.цена is None else str(result.цена),
                "minimum_profitable_price": (
                    None if result.минимальная_рентабельная_цена is None
                    else str(result.минимальная_рентабельная_цена)
                ),
                "change_percent": None if result.изменение_процентов is None else str(result.изменение_процентов),
            },
        )
        text += (
            "\n📝 Предложение записано в локальный журнал."
            if audit_ok else "\n⚠️ Предложение рассчитано, но не сохранено в журнале."
        )
    except (TypeError, ValueError, ArithmeticError):
        text = "⚠️ Расчёт заблокирован: проверь числа, комиссию и маржу (0–<1)."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["pricing_scenario"])
def pricing_scenario_cmd(message):
    """Показать локальный рыночный ценовой сценарий без записи и внешних вызовов."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user or message.from_user.id != db.get("admin_id")
    ):
        return

    parts = (getattr(message, "text", "") or "").split()
    usage = (
        "Формат: /pricing_scenario safe|competitive маржа комиссия_продажи "
        "комиссия_поставщика_суммой_в_валюте_товара максимум_изменения_процентов [лимит_товаров_1–10]. "
        "Пример: /pricing_scenario safe 0.15 0.05 0.25 20 5. Доли вводятся от 0 до <1."
    )
    if len(parts) not in {6, 7}:
        bot.send_message(message.chat.id, usage, reply_markup=build_admin_keyboard())
        return

    mode_aliases = {"safe": "safe", "competitive": "competitive", "безопасный": "safe", "конкурентный": "competitive"}
    mode = mode_aliases.get(parts[1].casefold())
    number_pattern = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")
    try:
        if mode is None:
            raise ValueError
        values = parts[2:6]
        if any(len(value) > 64 or not number_pattern.fullmatch(value) for value in values):
            raise ValueError
        margin, sale_fee, supplier_fee, max_change = (Decimal(value) for value in values)
        if (
            any(not value.is_finite() or value < 0 for value in (margin, sale_fee, supplier_fee, max_change))
            or margin >= 1 or sale_fee >= 1 or margin + sale_fee >= 1 or max_change > 100
        ):
            raise ValueError
        raw_limit = parts[6] if len(parts) == 7 else "5"
        if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 2:
            raise ValueError
        limit = int(raw_limit)
        if not 1 <= limit <= 10:
            raise ValueError
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
        payload = build_pricing_dashboard_snapshot(
            products,
            MARKET_HISTORY_FILE,
            mode=mode,
            margin=parts[2],
            sale_fee=parts[3],
            supplier_fee=parts[4],
            max_change_percent=parts[5],
            limit=limit,
        )
        mode_label = "безопасный" if mode == "safe" else "конкурентный"
        lines = [
            "💹 <b>Сценарий цены — DRY RUN</b>",
            f"Режим: {mode_label}; маржа: {html.escape(parts[2])}; комиссия продажи: {html.escape(parts[3])}; "
            f"комиссия поставщика: {html.escape(parts[4])} на товар; предел изменения: {html.escape(parts[5])}%.",
        ]
        rows = payload.get("товары")
        if not isinstance(rows, (tuple, list)):
            raise ValueError
        if not rows:
            lines.append("В локальном каталоге нет товаров для расчёта.")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError
            name = html.escape(str(row.get("название", ""))[:64])
            product_id = html.escape(str(row.get("товар_id", ""))[:64])
            currency = html.escape(str(row.get("валюта", ""))[:12])
            current_price = html.escape(str(row.get("цена_сейчас") or "—")[:32])
            proposed_price = row.get("предложенная_цена")
            proposal_text = "остановлено" if proposed_price is None else html.escape(str(proposed_price)[:32])
            profit = row.get("прибыль_после_комиссии")
            profit_text = "—" if profit is None else html.escape(str(profit)[:32])
            status = "предложение (нужна ручная проверка)" if row.get("статус") == "dry_run" else "остановлено"
            market_summary = ""
            if mode == "competitive":
                market_price = row.get("минимум_рынка")
                market_currency = html.escape(str(row.get("валюта_рынка") or currency)[:12])
                market_text = "нет точного снимка" if market_price is None else f"{html.escape(str(market_price)[:32])} {market_currency}"
                market_time = row.get("снимок_utc")
                market_summary = f"; минимум рынка: {market_text}"
                if market_time:
                    market_summary += f" ({html.escape(str(market_time)[:24])})"
            lines.append(
                f"• <b>{name}</b> <code>{product_id}</code>: {current_price} {currency} → "
                f"{proposal_text} {currency}; прибыль после комиссии: {profit_text}; {status}{market_summary}."
            )
            if row.get("статус") != "dry_run":
                reason = html.escape(str(row.get("причина", "Расчёт остановлен."))[:128])
                lines.append(f"  Причина: {reason}")
        if payload.get("обрезано"):
            lines.append("Показана только часть товаров по заданному лимиту.")
        lines.append("Источник: локальный каталог и сохранённый снимок рынка; снимок может устареть. Цены, лоты и данные не изменялись.")
        footer = lines.pop()
        report_lines = lines
        for line in ("", footer):
            if len("\n".join((*report_lines, line))) > 3500:
                break
            report_lines.append(line)
        if report_lines[-1] != footer:
            marker = "… список сокращён по ограничению Telegram."
            while report_lines and len("\n".join((*report_lines, marker, footer))) > 3500:
                report_lines.pop()
            report_lines.extend((marker, footer))
        report = "\n".join(report_lines)
        bot.send_message(message.chat.id, report, reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (OSError, InvalidOperation, TypeError, ValueError, ArithmeticError):
        bot.send_message(
            message.chat.id,
            "⚠️ Параметры сценария некорректны либо локальный каталог/снимок рынка недоступен; изменения не внесены.",
            reply_markup=build_admin_keyboard(),
        )


def _configured_supplier_settings():
    """Вернуть общий runtime-реестр с сохранением legacy одиночных настроек."""
    registry = os.getenv("SUPPLIER_PROVIDERS_JSON", "")
    if registry.strip():
        return настройки_поставщиков_из_окружения()
    settings = настройки_из_окружения()
    return (settings,) if settings is not None else ()


def _supplier_http_client(settings):
    client_type = (
        LittleFoxПоставщикТолькоЧтение
        if getattr(settings, "adapter_type", "default") == "littlefox"
        else HTTPПоставщикТолькоЧтение
    )
    return client_type(settings)


def _persist_supplier_health_observation(
    success,
    started_at,
    provider_fingerprint,
    settings=None,
):
    duration_ms = max(0, min(120_000, round((time.monotonic() - started_at) * 1000)))
    try:
        with _store_operation_gate.operation():
            if settings is not None and (
                os.getenv("SUPPLIER_PROVIDERS_JSON", "").strip()
                or getattr(settings, "monitor_interval_seconds", None) is not None
            ):
                записать_результат_поставщика(
                    SUPPLIER_HEALTH_DIR,
                    settings,
                    успех=success,
                    длительность_мс=duration_ms,
                )
            else:
                записать_результат_каталога(
                    SUPPLIER_HEALTH_FILE,
                    успех=success,
                    длительность_мс=duration_ms,
                    provider_fingerprint=provider_fingerprint,
                )
    except Exception as exc:
        logging.warning("Не удалось сохранить статус API поставщика (%s)", type(exc).__name__)


def _request_supplier_catalog(settings):
    started_at = time.monotonic()
    try:
        provider_fingerprint = отпечаток_конфигурации_поставщика(settings)
    except (AttributeError, TypeError, ValueError):
        provider_fingerprint = None
    try:
        with _supplier_health_http_lock:
            result = _supplier_http_client(settings).каталог_результат()
    except Exception:
        if provider_fingerprint is not None:
            _persist_supplier_health_observation(False, started_at, provider_fingerprint, settings)
        raise
    if provider_fingerprint is not None:
        _persist_supplier_health_observation(
            getattr(result, "состояние", None) is СостояниеКаталога.УСПЕХ,
            started_at,
            provider_fingerprint,
            settings,
        )
    return result


def _probe_supplier_health(settings, stop_event):
    """Выполнить один bounded read-only GET без сохранения содержимого каталога."""
    acquired = False
    while not stop_event.is_set():
        try:
            acquired = _supplier_health_http_lock.acquire(timeout=0.1)
        except Exception:
            return False
        if acquired:
            break
    if not acquired or stop_event.is_set():
        if acquired:
            _supplier_health_http_lock.release()
        return None
    try:
        return _supplier_http_client(settings).проверить_доступность()
    finally:
        _supplier_health_http_lock.release()


def _persist_supplier_health_monitor_result(settings, success, started_at):
    try:
        fingerprint = отпечаток_конфигурации_поставщика(settings)
    except (AttributeError, TypeError, ValueError):
        return
    _persist_supplier_health_observation(success, started_at, fingerprint, settings)


def start_supplier_health_monitor():
    """Запустить монитор только при наличии явного interval opt-in."""
    global _supplier_health_monitor_thread
    try:
        providers = _configured_supplier_settings()
        monitored = tuple(
            item for item in providers
            if getattr(item, "monitor_interval_seconds", None) is not None
        )
    except Exception as exc:
        logging.error("Фоновая проверка API поставщиков не запущена: конфигурация отклонена (%s).", type(exc).__name__)
        return False
    if not monitored:
        logging.info("Фоновая проверка API поставщиков выключена; интервалы не заданы.")
        return False
    if _supplier_health_monitor_thread is not None and _supplier_health_monitor_thread.is_alive():
        return True
    _supplier_health_monitor_stop.clear()
    monitor = SupplierHealthMonitor(
        get_providers=_configured_supplier_settings,
        probe=_probe_supplier_health,
        persist=_persist_supplier_health_monitor_result,
        logger=logging.getLogger(__name__),
    )
    try:
        thread = threading.Thread(
            target=monitor.run,
            args=(_supplier_health_monitor_stop,),
            name="supplier-health-monitor",
            daemon=True,
        )
        thread.start()
    except Exception as exc:
        _supplier_health_monitor_stop.set()
        _supplier_health_monitor_thread = None
        logging.error("Не удалось запустить фоновый монитор поставщиков (%s).", type(exc).__name__)
        return False
    _supplier_health_monitor_thread = thread
    return True


def stop_supplier_health_monitor():
    """Остановить read-only monitor и ограниченно дождаться его потока."""
    _supplier_health_monitor_stop.set()
    thread = _supplier_health_monitor_thread
    if thread is None:
        return
    try:
        thread.join(timeout=6)
    except Exception as exc:
        logging.warning("Не удалось штатно остановить монитор поставщиков (%s).", type(exc).__name__)


@bot.message_handler(commands=["supplier_catalog"])
def supplier_catalog_cmd(message):
    """Явный read-only GET каталога поставщика; без покупки и импорта склада."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        providers = _configured_supplier_settings()
        if not providers:
            bot.send_message(message.chat.id, "Внешний поставщик не настроен через переменные окружения.", reply_markup=build_admin_keyboard())
            return
        _, _, raw_index = (message.text or "").partition(" ")
        raw_index = raw_index.strip()
        if raw_index and (not raw_index.isascii() or not raw_index.isdigit()):
            bot.send_message(message.chat.id, "Укажи номер поставщика из команды /suppliers.", reply_markup=build_admin_keyboard())
            return
        index = int(raw_index) if raw_index else 1
        if not 1 <= index <= len(providers):
            bot.send_message(message.chat.id, "Такого номера поставщика нет. Проверь список командой /suppliers.", reply_markup=build_admin_keyboard())
            return
        settings = providers[index - 1]
        result = _request_supplier_catalog(settings)
        if result.состояние != СостояниеКаталога.УСПЕХ:
            bot.send_message(message.chat.id, "⚠️ Каталог поставщика недоступен; закупки и импорт не выполнялись.", reply_markup=build_admin_keyboard())
            return
        text = build_supplier_catalog_preview(settings.имя, result.товары)
        bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except Exception:
        bot.send_message(message.chat.id, "⚠️ Конфигурация поставщика некорректна; запрос не выполнен.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["supplier_import_preview"])
def supplier_import_preview_cmd(message):
    """Build one explicit supplier-to-local mapping preview; never save or buy."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    _, _, raw_mapping = (message.text or "").partition(" ")
    fields = raw_mapping.strip().split("|")
    if len(fields) != 7 or any(not field.strip() for field in fields):
        bot.send_message(
            message.chat.id,
            "Использование: /supplier_import_preview ВНЕШНИЙ_ID|ЛОКАЛЬНЫЙ_ID|КАТЕГОРИЯ|ЦЕНА_ПРОДАЖИ|ВАЛЮТА|СПОСОБ_ВЫДАЧИ|РИСК\n"
            "Команда только показывает предпросмотр и не меняет каталог или склад.",
            reply_markup=build_admin_keyboard(),
        )
        return
    external_id, product_id, category, sale_price, sale_currency, delivery_method, risk_level = (
        field.strip() for field in fields
    )
    try:
        if any(item.product_id == product_id for item in load_catalog(PRODUCTS_FILE)):
            raise ValueError("local product ID already exists")
        providers = _configured_supplier_settings()
        if not providers:
            raise ValueError("supplier is not configured")
        settings = providers[0]
        result = _request_supplier_catalog(settings)
        if result.состояние != СостояниеКаталога.УСПЕХ:
            raise ValueError("supplier catalog unavailable")
        matches = [item for item in result.товары if item.идентификатор_товара == external_id]
        if len(matches) != 1:
            raise ValueError("supplier item not uniquely found")
        text = build_supplier_import_preview(
            matches[0],
            product_id=product_id,
            category=category,
            sale_price=sale_price,
            sale_currency=sale_currency,
            delivery_method=delivery_method,
            risk_level=risk_level,
        )
    except Exception:
        bot.send_message(
            message.chat.id,
            "⚠️ Предпросмотр не построен: сопоставление некорректно или каталог поставщика недоступен. Каталог и склад не менялись.",
            reply_markup=build_admin_keyboard(),
        )
        return
    bot.send_message(
        message.chat.id,
        text,
        reply_markup=build_admin_keyboard(),
        parse_mode="HTML",
    )


@bot.message_handler(commands=["notify_test"])
def notify_test_cmd(message):
    """Проверить уведомления только в текущий личный чат администратора."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        ok = отправить_телеграм(TG_TOKEN, message.chat.id, "✅ Тестовое уведомление Steam Cart Bot доставлено.")
        bot.send_message(message.chat.id, "Уведомление отправлено." if ok else "Уведомление не подтверждено.", reply_markup=build_admin_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "⚠️ Уведомление не отправлено; проверь, что чат с ботом открыт.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["stock_thresholds"])
def stock_thresholds_cmd(message):
    """Показать явно настроенные пороги; пополнение не выполняется."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
        catalog_ids = {product.product_id for product in load_catalog(PRODUCTS_FILE)}
        products = config.get("products", {})
        lines = ["📏 <b>Пороги склада</b>"]
        for product_id in products:
            thresholds = stock_thresholds_from_config(config, product_id)
            if thresholds is not None:
                if product_id not in catalog_ids:
                    safe_product_id = html.escape(redact_text(str(product_id)))
                    lines.append(f"• <code>{safe_product_id}</code>: товар отсутствует в каталоге; пороги не применяются")
                else:
                    safe_product_id = html.escape(redact_text(str(product_id)))
                    lines.append(f"• <code>{safe_product_id}</code>: min={thresholds.minimum_quantity}, target={thresholds.target_quantity}, max={thresholds.maximum_quantity}")
        if len(lines) == 1:
            lines.append("Явные пороги не настроены.")
        lines.append("Изменить: /stock_threshold_set id|min|target|max; удалить: /stock_threshold_remove id")
        lines.append("ℹ️ Read-only: пополнение и изменение склада не выполнялись.")
    except (TypeError, ValueError):
        lines = ["⚠️ Конфигурация порогов повреждена или неполна; автоматизация заблокирована."]
    text = "\n".join(lines)
    if len(text) > 3500:
        text = "⚠️ Список порогов слишком велик для одного сообщения; сократите число записей."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["stock_threshold_set"])
def stock_threshold_set_cmd(message):
    """Задать явные пороги одного товара; склад и закупки не меняются."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    parts = message.text.partition(" ")[2].split("|") if message.text else []
    if len(parts) != 4:
        bot.send_message(message.chat.id, "Формат: /stock_threshold_set product_id|min|target|max", reply_markup=build_admin_keyboard())
        return
    try:
        product_id = parts[0].strip()
        minimum, target, maximum = (int(value.strip()) for value in parts[1:])
        with _store_operation_gate.operation(), stock_thresholds_lock:
            config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
            save_stock_threshold_config(STOCK_THRESHOLDS_FILE, set_stock_thresholds(config, product_id, minimum, target, maximum))
        safe_product_id = html.escape(redact_text(product_id))
        bot.send_message(message.chat.id, f"✅ Пороги <code>{safe_product_id}</code> сохранены: min={minimum}, target={target}, max={maximum}.", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (TypeError, ValueError, ArithmeticError, OSError):
        bot.send_message(message.chat.id, "⚠️ Пороги не изменены: проверь формат и условие min ≤ target ≤ max.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["stock_threshold_remove"])
def stock_threshold_remove_cmd(message):
    """Удалить явные пороги одного товара без изменения склада."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    product_id = message.text.partition(" ")[2].strip() if message.text else ""
    if not product_id:
        bot.send_message(message.chat.id, "Формат: /stock_threshold_remove product_id", reply_markup=build_admin_keyboard())
        return
    try:
        with _store_operation_gate.operation(), stock_thresholds_lock:
            config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
            save_stock_threshold_config(STOCK_THRESHOLDS_FILE, remove_stock_thresholds(config, product_id))
        safe_product_id = html.escape(redact_text(product_id))
        bot.send_message(message.chat.id, f"✅ Пороги <code>{safe_product_id}</code> удалены.", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except KeyError:
        bot.send_message(message.chat.id, "Пороги для указанного товара не найдены.", reply_markup=build_admin_keyboard())
    except (TypeError, ValueError, OSError):
        bot.send_message(message.chat.id, "⚠️ Пороги не изменены: конфигурация повреждена или недоступна.", reply_markup=build_admin_keyboard())

@bot.message_handler(commands=["automation_status"])
def automation_status_cmd(message):
    """Показать fail-closed решение автоматизации без выполнения действий."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    if остановка_активна(DATA_DIR):
        bot.send_message(
            message.chat.id, "Аварийная остановка активна. Отправки Steam и подтверждения ASF заблокированы.",
            reply_markup=build_admin_keyboard(),
        )
        return
    try:
        cache = load_json(CACHE_FILE, {})
        if cache:
            # Validate the source before the reservation filter can mask
            # malformed inventory as a legitimate zero balance.
            count_available_sets(cache)
        available_cache = apply_reserved_assets_to_cache(cache) if cache else cache
        available = None if not cache else count_available_sets(available_cache)[0]
        text = build_automation_status(КонтекстПаузы(available, None, None, False, False))
    except (TypeError, ValueError, ArithmeticError):
        text = "🛑 <b>Предохранитель автоматизации</b>\nСтатус: <code>пауза</code>\nПричина: <code>критическая_ошибка</code>"
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["automation_stop"])
def automation_stop_cmd(message):
    """Остановить новые отправки Steam и подтверждения ASF до ручного снятия."""
    db = load_json(DB_FILE, {"admin_id": None})
    if (not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id")
            or not message.from_user or message.from_user.id != db.get("admin_id")):
        return
    try:
        включить_аварийную_остановку(DATA_DIR)
    except OSError:
        bot.send_message(message.chat.id, "Не удалось записать аварийную остановку. Проверьте доступ к каталогу магазина.")
        return
    bot.send_message(
        message.chat.id,
        "Аварийная остановка включена. Новые отправки Steam и подтверждения ASF заблокированы. "
        "Уже начатый запрос мог завершиться. Проверьте незавершённые предложения вручную.",
    )

@bot.message_handler(commands=["supplier_compare"])
def supplier_compare_cmd(message):
    """Показать read-only сравнение явно сохранённых кандидатов поставщиков."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_supplier_comparison(load_supplier_candidates(SUPPLIER_CANDIDATES_FILE))
    except (OSError, TypeError, ValueError, ArithmeticError):
        text = "⚠️ Сравнение поставщиков заблокировано: файл кандидатов повреждён или неполон."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["plugins"])
def plugins_cmd(message):
    """Показать манифесты и установленное состояние модулей только для чтения."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_plugin_preview(load_plugin_manifests(PLUGINS_FILE))
    except (OSError, TypeError, ValueError):
        text = "⚠️ Реестр модулей заблокирован: файл манифестов повреждён или недоступен."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")
    try:
        installed_text = build_installed_plugin_preview(
            прочитать_состояние_модулей(PLUGIN_MANAGER_DB_FILE)
        )
    except (OSError, TypeError, ValueError):
        installed_text = build_installed_plugin_preview(None)
    bot.send_message(
        message.chat.id,
        installed_text,
        reply_markup=build_admin_keyboard(),
        parse_mode="HTML",
    )

def _plugin_plan_admin(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin = db.get("admin_id")
    return (type(admin) is int and admin > 0 and message.chat and message.chat.type == "private"
            and message.chat.id == admin and message.from_user and message.from_user.id == admin)


def _plugin_plan_storage():
    project = os.getenv("SCM_PLUGIN_PROJECT_DIR", "").strip()
    if not project:
        raise ValueError("Проектное хранилище не настроено")
    return PluginStaging(Path(project))


@bot.message_handler(commands=["plugin_plan"])
def plugin_plan_cmd(message):
    """Показать проектный план расширений только администратору."""
    if not _plugin_plan_admin(message):
        return
    try:
        state = _plugin_plan_storage().snapshot()
        if state["доступность"] != "доступна":
            text = "Проектное хранилище расширений ещё не создано."
        else:
            lines = ["🧩 <b>Подготовленные расширения</b>"]
            for item in state["модули"]:
                name, version = html.escape(item["название"]), html.escape(item["версия"])
                line = f"{name} {version} · {'включён в плане' if item['включён'] else 'отключён'}"
                if sum(map(len, lines)) + len(lines) + len(line) > 3350:
                    lines.append("Остальные записи скрыты по ограничению размера.")
                    break
                lines.append(line)
            if state.get("скрыто"):
                lines.append(f"Скрыто записей: {int(state['скрыто'])}")
            lines.append("Код расширений не запускается.")
            text = "\n".join(lines)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        text = "⚠️ Проектный план недоступен. Проверьте настройку SCM_PLUGIN_PROJECT_DIR и хранилище."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["plugin_plan_set"])
def plugin_plan_set_cmd(message):
    """Изменить только проектный план после явного подтверждения."""
    if not _plugin_plan_admin(message):
        return
    parts = (message.text or "").split()
    if len(parts) != 5 or parts[3] not in {"on", "off"} or parts[4] != "CONFIRM":
        text = "Формат: /plugin_plan_set имя версия on|off CONFIRM"
    else:
        try:
            _plugin_plan_storage().change_state(parts[1], parts[2], parts[3] == "on", actor_id=message.from_user.id)
            text = "✅ Проектный план сохранён. Код расширений не запускается."
        except (OSError, ValueError, TypeError, sqlite3.Error):
            text = "⚠️ Изменение отклонено. Проверьте настройку, версию, целостность и зависимости."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["plugin_plan_action"])
def plugin_plan_action_cmd(message):
    if not _plugin_plan_admin(message):
        return
    parts = (message.text or "").split()
    if len(parts) != 5 or parts[3] not in {"rollback", "remove"} or parts[4] != "CONFIRM":
        text = "Формат: /plugin_plan_action имя версия rollback|remove CONFIRM. Удаление стирает все версии из плана."
    else:
        try:
            _plugin_plan_storage().recover(parts[1], parts[2], parts[3], actor_id=message.from_user.id)
            text = "✅ Проектный план обновлён. Рабочая база не изменена."
        except (OSError, ValueError, TypeError, sqlite3.Error):
            text = "⚠️ Действие отклонено. Проверьте версию, сохранённые пакеты и зависимости."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["plugin_plan_preview"])
def plugin_plan_preview_cmd(message):
    if not _plugin_plan_admin(message):
        return
    parts = (message.text or "").split()
    if len(parts) != 4 or parts[3] != "CONFIRM":
        text = "Формат: /plugin_plan_preview имя версия CONFIRM"
    else:
        try:
            _plugin_plan_storage().preview(parts[1], parts[2])
            text = "✅ Изолированная проверка на синтетическом событии завершена. Рабочие данные не изменены."
        except (OSError, ValueError, TypeError, sqlite3.Error):
            text = "⚠️ Модуль отклонён или проверка не завершена. Проверьте версию и формат WebAssembly."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["plugin_plan_audit"])
def plugin_plan_audit_cmd(message):
    if not _plugin_plan_admin(message):
        return
    try:
        rows = _plugin_plan_storage().audit()
        lines = ["🧩 <b>Журнал проектного плана</b>"]
        for row in rows:
            line = f"{html.escape(row['name'])} {html.escape(row['version'])} · {html.escape(row['action'])} · оператор {row['actor_id']}"
            if sum(map(len, lines)) + len(lines) + len(line) > 3350:
                lines.append("Остальные записи скрыты по ограничению размера.")
                break
            lines.append(line)
        if not rows:
            lines.append("Журнал пуст.")
        text = "\n".join(lines)
    except (OSError, ValueError, TypeError, sqlite3.Error):
        text = "⚠️ Журнал проектного плана недоступен."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["market_preview"])
def market_preview_cmd(message):
    """Показать последний локальный снимок рынка без сетевого запроса."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    raw_filters = (message.text or "").partition(" ")[2].strip()
    filter_options = None
    if raw_filters:
        fields = raw_filters.split("|")
        if len(fields) != 3 or not fields[0].strip():
            bot.send_message(
                message.chat.id,
                "Формат: /market_preview ИСТОЧНИКИ_ЧЕРЕЗ_ЗАПЯТУЮ|ИСКЛЮЧЁННЫЕ_SELLER_ID_ЧЕРЕЗ_ЗАПЯТУЮ|МИН_РЕЙТИНГ\n"
                "Например: /market_preview FunPay,Shop|seller-1|4.5. Фильтры применяются только к предпросмотру и не сохраняются.",
                reply_markup=build_admin_keyboard(),
            )
            return
        allowed_sources = tuple(value.strip() for value in fields[0].split(",") if value.strip())
        excluded_sellers = tuple(value.strip() for value in fields[1].split(",") if value.strip())
        minimum_rating = fields[2].strip() or None
        if minimum_rating is not None:
            try:
                parsed_rating = Decimal(minimum_rating)
            except (ArithmeticError, TypeError, ValueError):
                parsed_rating = None
            if parsed_rating is None or not parsed_rating.is_finite() or parsed_rating < 0:
                bot.send_message(
                    message.chat.id,
                    "Минимальный рейтинг должен быть конечным неотрицательным числом.",
                    reply_markup=build_admin_keyboard(),
                )
                return
        filter_options = {
            "allowed_sources": allowed_sources,
            "excluded_sellers": excluded_sellers,
            "minimum_rating": minimum_rating,
        }
    try:
        products = load_catalog(PRODUCTS_FILE)
        if filter_options is None:
            text = build_market_preview(products, MARKET_HISTORY_FILE)
        else:
            text = build_market_preview(products, MARKET_HISTORY_FILE, **filter_options)
    except (OSError, TypeError, ValueError):
        text = "⚠️ Рыночная история заблокирована: файл повреждён или содержит некорректные данные."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["financial_preview"])
def financial_preview_cmd(message):
    """Показать отчёт только по явно сохранённым финансовым записям."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        args = (getattr(message, "text", "") or "").split()[1:]
        if len(args) > 1 or (args and not re.fullmatch(r"[A-Za-z]{3}", args[0], re.ASCII)):
            bot.send_message(message.chat.id, "Формат: /financial_preview [RUB]", reply_markup=build_admin_keyboard())
            return
        records = load_financial_records(FINANCIAL_RECORDS_FILE)
        currency = args[0].upper() if args else None
        if currency is None:
            text = build_financial_preview(records)
        else:
            try:
                report = build_financial_dashboard_period_snapshot(records, "all", currency=currency)
            except ValueError:
                bot.send_message(message.chat.id, "Валюта отсутствует в подтверждённом журнале или данные требуют проверки.", reply_markup=build_admin_keyboard())
                return
            if report["статус"] not in ("готово", "пусто"):
                text = "⚠️ Отчёт по валюте заблокирован. Проверьте суммы и валюты подтверждённых записей."
            else:
                selected = tuple({**row, "currency": currency} for row in records if row.get("confirmed") is True
                                 and row["currency"].strip().upper() == currency)
                text = f"Валюта отчёта: <b>{currency}</b>\n" + build_financial_preview(selected)
        try:
            expenses = load_financial_expenses(Path(DATA_DIR) / "financial_expenses.json")
        except ValueError:
            expenses = {}
        text += "\n" + format_store_expense_preview(records, expenses)
    except (OSError, TypeError, ValueError, ArithmeticError):
        text = "⚠️ Финансовый отчёт заблокирован: журнал отсутствует или повреждён."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["inventory_turnover"])
def inventory_turnover_cmd(message):
    """Показать агрегаты оборачиваемости только администратору в личном чате."""
    db = load_json(DB_FILE, {"admin_id": None})
    admin_id = db.get("admin_id") if isinstance(db, dict) else None
    if (type(admin_id) is not int or admin_id <= 0 or not message.chat or message.chat.type != "private"
            or message.chat.id != admin_id or not message.from_user or message.from_user.id != admin_id):
        return
    parts = (message.text or "").split()
    period = parts[1] if len(parts) == 2 else "7d"
    if len(parts) > 2 or period not in {"7d", "30d", "90d"}:
        text = "Укажите период в команде /inventory_turnover 7d, 30d или 90d."
    else:
        try:
            inputs = load_turnover_inputs(Path(DATA_DIR))
            records, valuations = inputs if inputs is not None else ((), None)
            text = format_inventory_turnover(build_inventory_turnover(records, valuations, period))
        except (OSError, TypeError, ValueError, ArithmeticError):
            text = "Данные оборачиваемости требуют проверки."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["watchdog_status"])
def watchdog_status_cmd(message):
    """Показать локальный read-only статус heartbeat и watchdog."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_watchdog_status(
            HEARTBEAT_FILE,
            WATCHDOG_HISTORY_FILE,
            recovery_marker_path=UPDATE_RECOVERY_MARKER,
        )
    except (OSError, TypeError, ValueError):
        text = "⚠️ Статус watchdog заблокирован: heartbeat или история перезапусков повреждены."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["demand_preview"])
def demand_preview_cmd(message):
    """Показать read-only анализ спроса по журналу FunPay."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_demand_preview(load_funpay_orders(), now=time.time())
    except (TypeError, ValueError, ArithmeticError):
        text = "⚠️ Анализ спроса заблокирован: журнал заказов повреждён или содержит некорректные данные."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["replenishment_preview"])
def replenishment_preview_cmd(message):
    """Показать dry-run пополнения по локальному каталогу; закупки не выполняются."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        products = load_catalog(PRODUCTS_FILE)
        config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
        text = build_replenishment_preview(products, config)
    except (TypeError, ValueError, ArithmeticError):
        text = "⚠️ Предпросмотр заблокирован: каталог или пороги повреждены/неполны."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["catalog"])
def catalog_cmd(message):
    """Read-only просмотр универсального каталога без изменения склада."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        products = load_catalog(PRODUCTS_FILE)
    except ValueError:
        bot.send_message(message.chat.id, "⚠️ Каталог повреждён; обработка заблокирована. Изменения не выполнялись.", reply_markup=build_admin_keyboard())
        return
    if not products:
        bot.send_message(message.chat.id, "📚 Каталог пуст. Закупки и изменение склада не выполнялись.", reply_markup=build_admin_keyboard())
        return
    lines = ["📚 <b>Универсальный каталог</b>"]
    for item in products[:20]:
        binding = ""
        if item.funpay_lot_id is not None:
            quantity = (f"единиц {item.funpay_units_per_item}" if item.funpay_units_per_item is not None
                        else f"наборов {item.funpay_sets_per_item}")
            binding += f", FunPay лот <code>{_safe_html_text(item.funpay_lot_id)}</code> ({quantity})"
        if item.playerok_item_id is not None:
            quantity = (f"единиц {item.playerok_units_per_item}" if item.playerok_units_per_item is not None
                        else f"наборов {item.playerok_sets_per_item}")
            binding += f", Playerok объявление <code>{_safe_html_text(item.playerok_item_id)}</code> ({quantity})"
        lines.append(f"• <b>{_safe_html_text(item.name)}</b> <code>{_safe_html_text(item.product_id)}</code> [{_safe_html_text(item.category)}] — {item.sale_price} {_safe_html_text(item.currency)}, локальное количество {item.quantity}{binding}")
    if len(products) > 20:
        lines.append(f"… и ещё {len(products) - 20}")
    lines.append("Изменить локальное количество: /catalog_quantity_set id|quantity")
    lines.append("ℹ️ Количество каталога ведётся отдельно и не синхронизируется с Steam-кэшем или PIN-выдачей.")
    lines.append("ℹ️ Read-only: реальный склад и цены не изменялись.")
    text = "\n".join(lines)
    if len(text) > 3500:
        text = "⚠️ Предпросмотр каталога слишком велик; сократите длину названий или категорий."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["suppliers"])
def suppliers_status_cmd(message):
    """Показать безопасный статус настроек поставщика без сетевого запроса."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    try:
        providers = _configured_supplier_settings()
        if not providers:
            text = безопасное_описание(None)
        else:
            text = "\n\n".join(
                f"Поставщик {index}:\n{безопасное_описание(settings)}"
                + (
                    f"\nФоновая проверка: каждые {settings.monitor_interval_seconds // 60} мин."
                    if getattr(settings, "monitor_interval_seconds", None) is not None
                    else "\nФоновая проверка: выключена."
                )
                for index, settings in enumerate(providers, start=1)
            )
            if len(providers) > 1:
                text += "\n\nПроверить каталог вручную: /supplier_catalog НОМЕР"
    except (TypeError, ValueError) as exc:
        text = f"Конфигурация поставщика заблокирована: {type(exc).__name__}"
    bot.send_message(message.chat.id, "📦 <b>Поставщик (read-only)</b>\n" + html.escape(text), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["ai"])
def ai_consultant_cmd(message):
    """Read-only рекомендации для администратора; торговых действий не выполняет."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict) or type(db.get("admin_id")) is not int or db["admin_id"] <= 0:
        return
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    components = [
        КомпонентСостояния("FunPay", Состояние.ОК if _funpay_connection_is_fresh() else Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("Steam", Состояние.НЕИЗВЕСТНО),
        компонент_playerok(_get_playerok_monitor_status()),
        КомпонентСостояния("Telegram", Состояние.ОК),
        КомпонентСостояния("склад", Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("заказы", Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("внешние API", Состояние.НЕИЗВЕСТНО),
    ]
    snapshot = собрать_снимок(components)
    question = (getattr(message, "text", "") or "").split(maxsplit=1)
    if len(question) == 2:
        from dashboard_logs import read_local_logs
        def optional(provider):
            try:
                return provider()
            except Exception:
                return None
        report = сформировать_отчёт_администратора(
            snapshot, optional(lambda: read_local_logs(DATA_DIR)),
            финансовые_записи=optional(lambda: load_financial_records(FINANCIAL_RECORDS_FILE)),
            журнал_расходов=optional(lambda: load_financial_expenses(Path(DATA_DIR) / "financial_expenses.json")),
            каталог=optional(lambda: load_catalog(PRODUCTS_FILE) if Path(PRODUCTS_FILE).is_file() else None),
        )
        try:
            result = ответ_администратору(question[1], report, optional(lambda: local_provider_for_project(BASE_DIR)))
            lines = ["<b>Ответ помощника</b>", html.escape(result["сообщение"])]
            lines.extend(html.escape(f'{item["тема"]} · {item["текст"]}') for item in result["факты"])
            lines.extend(html.escape(f'{item["тема"]} · {item["наблюдение"]} {item["действие"]}')
                         for item in result["советы"])
            kept = []
            for line in lines:
                if sum(len(part) + 1 for part in kept) + len(line) > 3700:
                    kept.append("Остальные сведения доступны в панели.")
                    break
                kept.append(line)
            text = "\n".join(kept)
        except ValueError:
            text = "Формат: /ai вопрос. Длина вопроса до 500 символов."
        bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")
        return
    answer = проанализировать(snapshot)
    lines = ["🧠 <b>Read-only рекомендации</b>", f"Общий статус: <code>{html.escape(собрать_снимок(components).состояние.value)}</code>"]
    lines.extend(f"• {html.escape(item.текст)}" for item in answer.рекомендации)
    diagnostics = сформировать_отчёт_администратора(snapshot, None)
    lines.extend(f"• {html.escape(item.наблюдение)} {html.escape(item.действие)}" for item in diagnostics.советы)
    lines.append("ℹ️ Изменения цен, закупки, выдача и финансовые операции не выполнялись.")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["buyer_preview"])
def buyer_preview_cmd(message):
    """Проверить ответ по утверждённой базе для администратора."""
    db = load_json(DB_FILE, {"admin_id": None})
    if (not isinstance(db, dict) or not message.chat or message.chat.type != "private"
            or message.chat.id != db.get("admin_id") or not message.from_user
            or message.from_user.id != db.get("admin_id")):
        return
    arguments = str(getattr(message, "text", "") or "").split(maxsplit=3)
    text = "Формат: /buyer_preview product_id ru|en вопрос"
    if len(arguments) == 4 and arguments[2] in {"ru", "en"}:
        try:
            products = load_catalog(PRODUCTS_FILE)
            ids = tuple(p.product_id for p in products)
            if arguments[1] not in ids or ids.count(arguments[1]) != 1:
                raise ValueError()
            knowledge = BuyerKnowledge.from_file(os.path.join(DATA_DIR, "buyer_faq.json"), ids)
            provider = local_provider_for_project(BASE_DIR)
            result = (suggest_buyer_answer(knowledge, arguments[1], arguments[3], arguments[2], provider)
                      if provider else preview_buyer_answer(knowledge, arguments[1], arguments[3], arguments[2]))
            text = ("Передайте вопрос оператору. Ответ покупателю не отправлен." if result.handoff_required else
                    "🧪 <b>Черновик из утверждённой базы</b>\n" + _safe_html_text(result.answer, 1000)
                    + "\nПокупателю не отправлен.")
        except Exception:
            text = "База ответов или локальная модель недоступна. Передайте вопрос оператору."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["faq_preview"])
def faq_preview_cmd(message):
    """Preview a catalog-grounded reply for an admin; never send it to a buyer."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict):
        return
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return

    command = str(getattr(message, "text", "") or "").split(maxsplit=1)
    arguments = command[1].split(maxsplit=1) if len(command) == 2 else []
    if len(arguments) != 2:
        text = "Формат: /faq_preview product_id вопрос — показывает только черновик из локального каталога."
    else:
        product_id, question = arguments
        try:
            products = load_catalog(PRODUCTS_FILE)
        except ValueError:
            products = None
        product = next((item for item in products or () if item.product_id == product_id), None)
        if products is None:
            text = "⚠️ FAQ preview заблокирован: локальный каталог повреждён или недоступен."
        elif product is None:
            text = "⚠️ FAQ preview заблокирован: товар ID не найден в локальном каталоге."
        else:
            try:
                preview = preview_product_faq(product, question)
                if preview.handoff_required:
                    detail = (
                        "Остаток площадки не подтверждается каталогом."
                        if preview.reason == "marketplace_stock_not_verified"
                        else "Вопрос слишком длинный для безопасного preview."
                        if preview.reason == "question_too_long"
                        else "Подтверждённого ответа в полях каталога нет."
                    )
                    text = (
                        "🧪 <b>FAQ preview — операторская проверка</b>\n"
                        f"Товар: <code>{_safe_html_text(product.product_id, 128)}</code>\n"
                        f"{detail} Автоматически покупателю не отправлено."
                    )
                else:
                    text = (
                        "🧪 <b>Черновик FAQ — не отправлен покупателю</b>\n"
                        f"Товар: <code>{_safe_html_text(product.product_id, 128)}</code>\n"
                        f"Предложенный текст: {_safe_html_text(preview.answer, 1000)}\n"
                        "Источник: только поля локального каталога. Проверь перед ручной отправкой оператором."
                    )
            except Exception:
                text = "⚠️ FAQ preview заблокирован из-за внутренней ошибки; данные не изменены."
    if len(text) > 3500:
        text = "⚠️ FAQ preview слишком велик; ответ заблокирован."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")


def _funpay_reconciliation_component():
    """Показать состояние обработчика без запуска и запросов FunPay."""
    from services.funpay_reconciliation_runtime import РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА, РЕЖИМ_АТТЕСТАЦИЙ

    name = "Сверка очереди FunPay"
    if os.getenv("FUNPAY_CORE_RECONCILIATION", "") not in (РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА, РЕЖИМ_АТТЕСТАЦИЙ):
        return КомпонентСостояния(
            name, Состояние.ОК,
            подробности="Выключена. Источник лота требует отдельной проверки. Выдача не подключена.",
        )
    state = _funpay_core_runtime.state() if _funpay_core_runtime is not None else "stopped"
    if state == "running":
        return КомпонентСостояния(
            name, Состояние.ОК, подробности="Поток локальной сверки запущен. Выдача не подключена.",
        )
    return КомпонентСостояния(
        name, Состояние.ПРЕДУПРЕЖДЕНИЕ if state == "stopping" else Состояние.ОШИБКА,
        ошибка="Обработчик не запущен." if state != "stopping" else "",
        подробности="Останавливается." if state == "stopping" else "Режим выбран, но обработчик не работает.",
    )


def _collect_store_status_snapshot(*, steam_session_valid=None, playerok_state=None):
    """Собрать общий read-only снимок для Telegram и локальной веб-панели."""
    if playerok_state is None:
        try:
            playerok_state = _get_playerok_monitor_status()
        except Exception:
            playerok_state = {"state": "error"}
    if steam_session_valid is None:
        steam_session = load_json(SESSION_FILE, {})
        steam_session_valid = bool(
            steam_session.get("steamLoginSecure")
            and _steam_session_cookie_is_valid(steam_session.get("steamLoginSecure"))
        )
    queue_summary = None
    funpay_queue_summary = None
    queue_errors = None
    if _playerok_core_store is not None:
        queue_errors = 0
        try:
            from services.sqlite_task_queue import SQLiteОчередьЗадач

            counts = SQLiteОчередьЗадач(
                _playerok_core_store, namespace="Playerok",
            ).сводка(включить_аренды=True)
            queue_summary = СводкаОчереди(
                готово=counts["готово"],
                отложено=counts["отложено"],
                обрабатывается=counts["обрабатывается"],
                ручная_проверка=counts["ручная_проверка"],
                завершено=counts.get("завершено", 0),
                аренда_истекла=counts.get("аренда_истекла"),
                аренда_неизвестна=counts.get("аренда_неизвестна"),
            )
        except Exception:
            queue_errors = 1
        try:
            funpay_counts = SQLiteОчередьЗадач(
                _playerok_core_store, namespace="FunPay",
            ).сводка(включить_аренды=True)
            funpay_queue_summary = СводкаОчереди(**funpay_counts)
        except Exception:
            queue_errors = 1
    available_sets, funpay_order_rows = _collect_verified_dashboard_counts()
    core_warehouse_summary = None
    core_warehouse_error = False
    try:
        core_warehouse_summary = прочитать_сводку_склада(TRADING_CORE_DB_FILE)
    except ОшибкаЧтенияСводкиСклада:
        core_warehouse_error = True
    backup_component, update_component = компоненты_локальной_инфраструктуры(
        backup_directory=os.getenv("CARDBOT_BACKUP_DIR"),
        update_recovery_marker=UPDATE_RECOVERY_MARKER,
    )
    supplier_api_components = None
    try:
        supplier_settings_list = _configured_supplier_settings()
        has_registry = bool(os.getenv("SUPPLIER_PROVIDERS_JSON", "").strip())
        if (
            has_registry
            or len(supplier_settings_list) > 1
            or any(getattr(item, "monitor_interval_seconds", None) is not None for item in supplier_settings_list)
        ):
            supplier_api_components = компоненты_состояния_поставщиков(
                SUPPLIER_HEALTH_DIR,
                supplier_settings_list,
            )
        else:
            supplier_settings = supplier_settings_list[0] if supplier_settings_list else None
            supplier_fingerprint = (
                отпечаток_конфигурации_поставщика(supplier_settings)
                if supplier_settings is not None
                else None
            )
            supplier_api_component = компонент_состояния_поставщика(
                SUPPLIER_HEALTH_FILE,
                provider_fingerprint=supplier_fingerprint,
            )
    except (AttributeError, TypeError, ValueError):
        supplier_api_component = компонент_состояния_поставщика(
            SUPPLIER_HEALTH_FILE,
            provider_fingerprint="",
        )
    return собрать_снимок_магазина(
        funpay_online=_funpay_connection_is_fresh(),
        steam_session_valid=steam_session_valid,
        playerok_state=playerok_state,
        ошибки=queue_errors,
        сводка_очереди=queue_summary,
        сводка_очереди_funpay=funpay_queue_summary,
        компонент_сверки_funpay=_funpay_reconciliation_component(),
        доступные_сеты=available_sets,
        записи_заказов_funpay=funpay_order_rows,
        сводка_склада_ядра=core_warehouse_summary,
        ошибка_склада_ядра=core_warehouse_error,
        компонент_резервной_копии=backup_component,
        компонент_восстановления_обновления=update_component,
        компонент_api_поставщика=(
            supplier_api_component if supplier_api_components is None else None
        ),
        компоненты_api_поставщиков=supplier_api_components,
    )


def _format_funpay_queue_status(snapshot):
    counts = snapshot.сводка_очереди_funpay
    if counts is None:
        return "не подтверждена"
    return (
        f"готово {counts.готово}, отложено {counts.отложено}, "
        f"обрабатывается {counts.обрабатывается}, ручная проверка {counts.ручная_проверка}, "
        f"завершено {counts.завершено}"
    )


def _format_queue_leases_status(snapshot):
    lines = []
    for name, summary in (("FunPay", snapshot.сводка_очереди_funpay), ("Playerok", snapshot.сводка_очереди)):
        if summary is None or summary.аренда_истекла is None:
            lines.append(f"Аренды {name}: не подтверждены")
        else:
            lines.append(f"Аренды {name}: истекло {summary.аренда_истекла}, "
                         f"срок неизвестен {summary.аренда_неизвестна}")
    return "\n".join(lines)


def _format_local_infrastructure_status(snapshot):
    labels = {"Резервная копия", "Восстановление обновления", "API поставщиков"}
    return "\n".join(
        f"{html.escape(item.имя)}: <code>{html.escape(item.состояние.value)}</code>; "
        f"{html.escape(item.подробности or item.ошибка or 'состояние не подтверждено')}"
        for item in snapshot.компоненты
        if item.имя in labels or item.имя.startswith("API поставщика ")
    )


def _collect_verified_dashboard_counts():
    """Вернуть только проверенные агрегаты; повреждённые или устаревшие данные — None."""
    available_sets = None
    funpay_order_rows = None
    ledger = None
    try:
        if os.path.isfile(FP_ORDERS_FILE):
            with funpay_orders_lock:
                ledger = load_funpay_orders()
            funpay_order_rows = len(ledger["orders"])
    except (OSError, TypeError, ValueError, KeyError):
        ledger = None
        funpay_order_rows = None

    try:
        if ledger is None or not os.path.isfile(CACHE_FILE) or not os.path.isfile(DB_FILE):
            return available_sets, funpay_order_rows
        cache = load_json(CACHE_FILE, None)
        if not isinstance(cache, dict) or inventory_cache_freshness_error(cache):
            return available_sets, funpay_order_rows
        count_available_sets(cache)  # Reject malformed and duplicate asset IDs before projection.
        db = load_json_for_update(DB_FILE, None)
        if not isinstance(db, dict) or not isinstance(db.get("vouchers"), dict):
            return available_sets, funpay_order_rows
        filtered = apply_reserved_assets_to_cache(
            cache,
            orders=ledger["orders"],
            vouchers=db["vouchers"],
            consumed_asset_ids=ledger.get("consumed_asset_ids", []),
        )
        available_sets, _details = count_available_sets(filtered)
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        available_sets = None
    return available_sets, funpay_order_rows


@bot.message_handler(commands=["status"])
def status_cmd(message):
    """Показать read-only диагностику основных компонентов магазина."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict):
        return
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    cfg = load_json(FP_CONFIG_FILE, {})
    playerok_configured = playerok_настроен()
    steam_session = load_json(SESSION_FILE, {})
    steam_session_valid = bool(
        steam_session.get("steamLoginSecure")
        and _steam_session_cookie_is_valid(steam_session.get("steamLoginSecure"))
    )
    try:
        cache_age = time.time() - os.path.getmtime(CACHE_FILE)
        cache_status = f"обновлён {int(cache_age // 60)} мин. назад"
    except OSError:
        cache_status = "файл отсутствует"
    steam_status = "подтверждена сервером" if steam_session_valid else "отсутствует или устарела"
    installed_revision = get_installed_revision()
    revision_text = installed_revision[:12] if installed_revision else "не определена"
    playerok_state = _get_playerok_monitor_status()
    status_snapshot = _collect_store_status_snapshot(
        steam_session_valid=steam_session_valid,
        playerok_state=playerok_state,
    )
    # Never construct a store here: construction can run migrations.
    queue_status = "не подключена"
    if status_snapshot.сводка_очереди is not None:
        queue_counts = status_snapshot.сводка_очереди
        queue_status = (
            f"готово {queue_counts.готово}, отложено {queue_counts.отложено}, "
            f"обрабатывается {queue_counts.обрабатывается}, "
            f"ручная проверка {queue_counts.ручная_проверка}, "
            f"завершено {queue_counts.завершено}"
        )
    elif status_snapshot.ошибки:
        queue_status = "счётчики недоступны"
    core_stock = status_snapshot.сводка_склада_ядра
    core_stock_status = (
        f"свободно {core_stock.доступно}, резерв {core_stock.зарезервировано}, "
        f"использовано {core_stock.использовано}, ручная проверка {core_stock.ручная_проверка}"
        if core_stock is not None
        else "недоступно" if any(
            item.имя == "Общее торговое ядро" and item.состояние is Состояние.ОШИБКА
            for item in status_snapshot.компоненты
        )
        else "не подтверждено"
    )
    diagnostics = (
        "🔎 <b>Диагностика магазина</b>\n"
        f"Общий статус: <code>{html.escape(status_snapshot.состояние.value)}</code>\n"
        f"Версия программы: <code>{html.escape(revision_text)}</code>\n"
        f"Steam: {steam_status}; логин {'задан' if STEAM_LOGIN else 'не задан'}\n"
        f"Кэш склада: {cache_status}\n"
        f"Доступные полные Steam-сеты: {status_snapshot.доступные_сеты if status_snapshot.доступные_сеты is not None else 'не подтверждено'}\n"
        f"Записи в журнале заказов FunPay: {status_snapshot.записи_заказов_funpay if status_snapshot.записи_заказов_funpay is not None else 'не подтверждено'}\n"
        f"Склад торгового ядра (локально): {core_stock_status}\n"
        f"FunPay: {'онлайн' if fp_state.get('online') else 'не подтверждён'}; ключ {'настроен' if str(cfg.get('golden_key', '')).strip() else 'не задан'}\n"
        f"Playerok: {'токен задан' if playerok_configured else 'не настроен'}; {подпись_состояния_playerok(playerok_state)}\n"
        f"Очередь ядра Playerok: {queue_status}\n"
        f"Очередь ядра FunPay: {_format_funpay_queue_status(status_snapshot)}\n"
        f"{_format_queue_leases_status(status_snapshot)}\n"
        f"{_format_local_infrastructure_status(status_snapshot)}\n"
        "ℹ️ Read-only: операции, изменения цен и выдача не выполнялись."
    )
    bot.send_message(message.chat.id, diagnostics, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["start"])
@_store_operation_gate.operation()
def start_cmd(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    configured_admin_raw = os.getenv("TG_ADMIN_ID", "").strip()
    configured_admin_id = (
        int(configured_admin_raw)
        if configured_admin_raw.isascii()
        and configured_admin_raw.isdigit()
        and len(configured_admin_raw) <= 19
        else None
    )
    if not isinstance(db, dict):
        if (
            configured_admin_id is not None
            and 0 < configured_admin_id < (1 << 63)
            and message.chat
            and message.chat.type == "private"
            and message.chat.id == configured_admin_id
            and message.from_user
            and message.from_user.id == configured_admin_id
        ):
            bot.send_message(
                message.chat.id,
                "⚠️ Структура локального хранилища неверна; данные не перезаписаны.",
            )
        return
    if (
        db.get("admin_id") is None
        and configured_admin_id is not None
        and 0 < configured_admin_id < (1 << 63)
        and message.chat
        and message.chat.type == "private"
        and message.chat.id == configured_admin_id
        and message.from_user
        and message.from_user.id == configured_admin_id
    ):
        with delivery_lock:
            try:
                db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
            except ValueError:
                bot.send_message(
                    message.chat.id,
                    "⚠️ Локальное хранилище повреждено или недоступно; назначение администратора отменено, данные не перезаписаны.",
                )
                return
            if not isinstance(db, dict) or not isinstance(db.get("vouchers"), dict):
                bot.send_message(
                    message.chat.id,
                    "⚠️ Структура локального хранилища неверна; назначение администратора отменено, данные не перезаписаны.",
                )
                return
            if db.get("admin_id") is None:
                db["admin_id"] = configured_admin_id
                save_json(DB_FILE, db)

    if message.chat and message.chat.id == db.get("admin_id"):
        bot.send_message(
            message.chat.id,
            f"👋 **Комбайн v5.2 MULTI-MARKET (Изолированные базы FunPay / Playerok) запущен!**\n"
            f"🤖 Бот для покупателей: `@{BOT_USERNAME}`\n\n"
            f"• Заказы FunPay и Playerok учитываются раздельно.\n"
            f"• Автовыдача остаётся отключённой до завершения проверок.",
            reply_markup=build_admin_keyboard(),
            parse_mode="Markdown"
        )
    else:
        bot.send_message(
            message.chat.id,
            "👋 **Добро пожаловать!**\n\n"
            "По вопросам заказа используй чат площадки, на которой была совершена покупка.\n"
            "Если продавец запросил трейд-ссылку Steam, отправляй именно ссылку на обмен, а не ссылку на профиль.",
            reply_markup=build_customer_keyboard(),
            parse_mode="Markdown"
        )

@bot.message_handler(commands=["reset"])
@_store_operation_gate.operation()
def reset_voucher_cmd(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    parts = message.text.split()
    if len(parts) < 2:
        bot.send_message(message.chat.id, "Использование: `/reset SET1-XXXXXX`", parse_mode="Markdown")
        return
    code = parts[1].strip().upper()
    voucher = db.get("vouchers", {}).get(code)
    if not isinstance(voucher, dict):
        bot.send_message(message.chat.id, f"❌ Код `{code}` не найден в базе.", parse_mode="Markdown")
        return

    if voucher.get("platform", "funpay") == "playerok":
        # Preserve the existing isolated Playerok reset path.
        reset_block = voucher_reset_block_reason(voucher)
        if reset_block:
            bot.send_message(
                message.chat.id,
                f"⛔ Код `{code}` не сброшен. {reset_block}",
                parse_mode="Markdown",
            )
            return

        voucher["used"] = False
        voucher["sent_to_fp"] = False
        voucher.pop("used_at", None)
        voucher.pop("delivery_error", None)
        if voucher.get("delivery_state") == "failed":
            voucher.pop("delivery_state", None)
            voucher.pop("reserved_asset_ids", None)
        save_json(DB_FILE, db)
    else:
        # Serialize with delivery and inspect the current record, never a stale snapshot.
        with delivery_lock:
            db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
            if (
                not message.chat
                or message.chat.type != "private"
                or message.chat.id != db.get("admin_id")
                or not message.from_user
                or message.from_user.id != db.get("admin_id")
            ):
                return
            voucher = db.get("vouchers", {}).get(code)
            if not isinstance(voucher, dict):
                bot.send_message(message.chat.id, f"❌ Код `{code}` не найден в базе.", parse_mode="Markdown")
                return
            reset_block = voucher_reset_block_reason(voucher)
            if reset_block:
                bot.send_message(
                    message.chat.id,
                    f"⛔ Код `{code}` не сброшен. {reset_block}",
                    parse_mode="Markdown",
                )
                return

            voucher["used"] = False
            voucher["sent_to_fp"] = False
            voucher.pop("used_at", None)
            voucher.pop("delivery_error", None)
            if voucher.get("delivery_state") == "failed":
                voucher.pop("delivery_state", None)
                voucher.pop("reserved_asset_ids", None)
            save_json(DB_FILE, db)
    bot.send_message(message.chat.id, f"✅ Код `{code}` сброшен. Проверки повторной выдачи сохранены.", parse_mode="Markdown")


def _archive_funpay_ledger(source_path, stamp):
    """Create a unique, exclusive byte-for-byte copy before ledger clearing."""
    import os
    import shutil

    for attempt in range(1000):
        suffix = "" if attempt == 0 else f"_{attempt}"
        backup_path = f"{source_path}.backup_{stamp}{suffix}.json"
        try:
            descriptor = os.open(
                backup_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            continue
        try:
            with os.fdopen(descriptor, "wb") as backup_stream:
                with open(source_path, "rb") as source_stream:
                    shutil.copyfileobj(source_stream, backup_stream)
                backup_stream.flush()
                os.fsync(backup_stream.fileno())
        except Exception:
            try:
                os.unlink(backup_path)
            except OSError:
                pass
            raise
        return backup_path
    raise FileExistsError("could not allocate a unique FunPay ledger backup path")


@bot.message_handler(commands=["fpcoldstart"])
@_store_operation_gate.operation()
def funpay_cold_start_cmd(message):
    """Safely archive and clear only the FunPay order ledger after confirmation."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return

    parts = (message.text or "").strip().split(maxsplit=1)
    with funpay_orders_lock:
        data = load_funpay_orders()
        orders = data.get("orders", {})
        if len(parts) < 2 or parts[1].strip().upper() != "CONFIRM":
            counts = {}
            for item in orders.values():
                if isinstance(item, dict):
                    status = str(item.get("status", "unknown"))
                    counts[status] = counts.get(status, 0) + 1
            summary = ", ".join(f"{status}: {count}" for status, count in sorted(counts.items())) or "нет записей"
            bot.send_message(
                message.chat.id,
                "🧹 <b>Подготовка к чистому старту FunPay</b>\n"
                f"Записей в журнале: {len(orders)}\nСтатусы: {html.escape(summary)}\n\n"
                "Команда удалит только журнал заказов FunPay после создания резервной копии. "
                "Склад, кэш карточек, коды, настройки и Playerok не изменятся.\n"
                "Если заказов действительно нет и ты хочешь продолжить, отправь: "
                "<code>/fpcoldstart CONFIRM</code>",
                parse_mode="HTML",
            )
            return

        blockers = funpay_cold_start_blockers(orders)
        if blockers:
            preview = ", ".join(
                f"{key} ({status})" for key, status in blockers[:5]
            )
            more = f" и ещё {len(blockers) - 5}" if len(blockers) > 5 else ""
            bot.send_message(
                message.chat.id,
                "❌ Журнал FunPay не очищен: есть незавершённые заказы или активные резервы. "
                "Очистка потеряла бы защиту от повторной продажи тех же карточек.\n"
                f"Заказы: {html.escape(preview + more)}\n"
                "Сначала завершите заказ или выполните /fprelease только если Steam-предложение точно не создавалось. "
                "Для отправленного/неопределённого предложения сначала проверьте Steam и используйте "
                "/fpofferresolve КЛЮЧ accepted STEAM_ID ЧИСЛО_КАРТОЧЕК | returned.\n"
                "После завершения всех заказов команда /fpcoldstart CONFIRM снова станет доступна."
            )
            return

        retained_consumed_ids = collect_consumed_asset_ids(
            orders, data.get("consumed_asset_ids", [])
        )
        if retained_consumed_ids is None:
            bot.send_message(
                message.chat.id,
                "❌ Журнал FunPay не очищен: список проданных Steam asset ID повреждён. "
                "Резервная копия создана не была; проверь ledger вручную.",
            )
            return

        if not orders:
            bot.send_message(message.chat.id, "Журнал FunPay уже пуст. Склад и остальные данные не менялись.")
            return

        from datetime import datetime
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_path = _archive_funpay_ledger(FP_ORDERS_FILE, stamp)
        terminal_keys = dict(data.get("terminal_order_keys", {}))
        terminal_keys.update({
            key: record["status"]
            for key, record in orders.items()
            if isinstance(record, dict)
            and record.get("status") in {"completed", "cancelled", "refunded"}
            and not record.get("reservation")
        })
        cleared_data = {**data, "orders": {}, "terminal_order_keys": terminal_keys}
        retained_by_owner = collect_consumed_asset_ids_by_steamid(
            orders, data.get("consumed_asset_ids_by_steamid", {})
        )
        if retained_consumed_ids:
            cleared_data["consumed_asset_ids"] = retained_consumed_ids
        else:
            cleared_data.pop("consumed_asset_ids", None)
        if retained_by_owner:
            cleared_data["consumed_asset_ids_by_steamid"] = retained_by_owner
        save_json(FP_ORDERS_FILE, cleared_data)
        log_funpay_audit(
            "",
            "manual_state_change",
            "ledger_nonempty",
            "fpcoldstart",
            "ledger_cleared",
            source="funpay_admin",
        )
        logging.warning("Admin requested FunPay cold start; archived %s orders to %s", len(orders), backup_path)

    bot.send_message(
        message.chat.id,
        "✅ Журнал заказов FunPay очищен. Резервная копия сохранена: "
        f"<code>{html.escape(backup_path)}</code>\n"
        "Кэш склада, карточки, коды, настройки и данные Playerok не затронуты.",
        parse_mode="HTML",
    )


@bot.message_handler(commands=["fpdiag"])
def funpay_chat_diagnostic_cmd(message):
    """Read-only diagnosis for one FunPay chat; never reserves or sends cards."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not db.get("admin_id")
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
        or message.chat.type != "private"
    ):
        return

    parts = (message.text or "").strip().split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.send_message(
            message.chat.id,
            "Использование: /fpdiag CHAT_ID\n"
            "Пример: /fpdiag 297865070\n"
            "Команда только читает FunPay/журнал/склад и ничего не отправляет в Steam."
        )
        return

    node_id = parts[1]
    bot.send_message(
        message.chat.id,
        f"🩺 Проверяю FunPay-чат #{node_id}. Это диагностика без выдачи и без изменения заказа."
    )
    lines = [
        "🩺 ДИАГНОСТИКА FUNPAY — БЕЗ ВЫДАЧИ",
        f"Чат: #{node_id}",
    ]

    session, _cfg, session_error = get_fp_session()
    if session_error:
        bot.send_message(
            message.chat.id,
            "\n".join(lines + [f"❌ Сессия FunPay: {session_error}"]),
        )
        return

    try:
        home = session.get("https://funpay.com/", timeout=15)
        home.raise_for_status()
        if "PHPSESSID" in session.cookies:
            fp_state["phpsessid"] = session.cookies["PHPSESSID"]
        app_data_match = re.search(r'data-app-data="([^"]+)"', home.text)
        if not app_data_match:
            bot.send_message(
                message.chat.id,
                "\n".join(lines + ["❌ FunPay не вернул app-data. Проверь golden_key/сессию."]),
            )
            return
        app_data = json.loads(html.unescape(app_data_match.group(1)))
        if not app_data.get("userId"):
            bot.send_message(
                message.chat.id,
                "\n".join(lines + ["❌ FunPay не подтвердил авторизацию golden_key."]),
            )
            return

        history_response = session.get(
            "https://funpay.com/chat/history",
            params={
                "node": node_id,
                "last_message": "99999999999999999999999",
            },
            headers={
                "Accept": "*/*",
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=15,
        )
        history_response.raise_for_status()
        timeline = parse_funpay_history_payload(
            history_response.json(),
            expected_chat_id=node_id,
        )
        if "PHPSESSID" in session.cookies:
            fp_state["phpsessid"] = session.cookies["PHPSESSID"]
        fp_state["online"] = True
        fp_state["last_ping_monotonic"] = time.monotonic()
        fp_state["error"] = None
    except Exception as exc:
        logging.warning(
            "Read-only FunPay diagnostics failed for node %s: %s",
            node_id,
            type(exc).__name__,
        )
        bot.send_message(
            message.chat.id,
            "\n".join(lines + [
                f"❌ Не удалось прочитать чат FunPay: {type(exc).__name__}.",
                "Никаких изменений заказа, склада или Steam не выполнялось.",
            ]),
        )
        return

    orders_data = load_funpay_orders()
    orders = orders_data.get("orders", {})
    summary = summarize_funpay_chat_diagnostics(timeline, orders, node_id)
    policy = get_funpay_delivery_policy()

    buyer_id = summary.get("buyer_id")
    latest = summary.get("latest") or {}
    buyer_input = summary.get("latest_buyer_input") or {}

    # Read-only P1-07 risk preview: no reservation, Steam request or state change.
    open_orders = open_orders_for_chat(orders, node_id)
    risk_preview_lines = []
    if len(open_orders) == 1:
        cache_data = load_json(CACHE_FILE, {})
        try:
            доступные_наборы, _ = _count_available_sets_after_reservation_filter(
                cache_data,
                orders=orders,
                vouchers=db.get("vouchers", {}),
                consumed_asset_ids=orders_data.get("consumed_asset_ids", []),
            )
        except (AttributeError, TypeError, ValueError):
            доступные_наборы = None
        получатель_проверен = получатель_подтверждён_для_предпросмотра(
            open_orders[0], buyer_input.get("trade_partner_id")
        )
        risk_result, risk_preview = оценить_выдачу_в_пробном_режиме(
            open_orders[0],
            ссылка_проверена=bool(buyer_input.get("has_trade_url") and получатель_проверен),
            авторизован=True,
            доступные_наборы=доступные_наборы,
        )
        risk_preview_lines.append(
            "Проверка получателя: "
            + ("✅ expected ID совпадает с последней Trade URL" if получатель_проверен
               else "🔴 независимое подтверждение или совпадение ID отсутствует")
        )
        risk_preview_lines.extend([
            "Контроль риска P1-07: "
            + ("🟢 пробный запуск разрешён" if risk_result.решение.value == "разрешить" else "🔴 остановлен"),
            f"Причина: {risk_result.причина}",
            (
                "Предварительный просмотр: "
                f"заказ {risk_preview.ключ_заказа or 'без ключа'}, "
                f"статус {risk_preview.статус}, "
                f"наборов {risk_preview.наборов}, "
                f"карточек {risk_preview.карточек}, "
                f"резерв {'готов' if risk_preview.резерв_готов else 'не готов'}, "
                f"склад {'готов' if risk_preview.склад_готов else 'не готов'}"
                + (
                    f", доступно наборов {risk_preview.доступных_наборов}"
                    if risk_preview.доступных_наборов is not None
                    else ""
                )
            ),
        ])
    elif len(open_orders) > 1:
        risk_preview_lines.append(
            "Контроль риска P1-07: 🔴 остановлен — в чате несколько активных заказов; "
            "без выбора заказа пробный запуск не разрешается."
        )
    else:
        risk_preview_lines.append(
            "Контроль риска P1-07: 🔴 остановлен — активный оплаченный заказ не найден."
        )
    lines.extend(risk_preview_lines)
    lines.extend([
        "FunPay API: ✅ доступен",
        f"ID покупателя в чате: {buyer_id if buyer_id is not None else 'не определён'}",
        f"История сообщений: {summary.get('message_count', 0)}",
        (
            "Последнее событие: "
            f"{latest.get('author_kind', 'unknown')} "
            f"(ID {latest.get('message_id') or 'нет'})"
        ),
        (
            "Последнее сообщение покупателя: "
            f"{'найдено' if buyer_input.get('message_id') else 'нет нового сообщения'}; "
            f"Steam-ссылка: {'да' if buyer_input.get('has_trade_url') else 'нет'}; "
            f"текстовое вложение: {'да' if buyer_input.get('has_text_attachment') else 'нет'}"
        ),
    ])

    system_lines = []
    timeline_event_text = {
        str(event.get("id")): str(event.get("text") or "")
        for event in timeline.get("system_events", [])
        if isinstance(event, dict)
    }
    for event in summary.get("system_events", []):
        event_id = event.get("order_number")
        if not event_id:
            continue
        event_text = timeline_event_text.get(str(event.get("message_id")), "")
        if is_funpay_refund_notification(event_text):
            event_kind = "возврат"
        elif is_paid_order_notification(event_text):
            event_kind = "оплата"
        else:
            event_kind = "системное событие"
        # The diagnostic shows IDs and states only; it never prints message bodies.
        record = orders.get(f"fp-order-{event_id}")
        record_status = record.get("status") if isinstance(record, dict) else None
        node_match = (
            str(record.get("node_id")) == str(node_id)
            if isinstance(record, dict) else False
        )
        system_lines.append(
            f"{event_kind} #{event_id}: "
            f"{record_status or 'нет записи в журнале'}"
            + ("; чат совпадает" if node_match else ("; другой чат" if record else ""))
        )
    lines.append("Оплата/возвраты: " + ("; ".join(system_lines[:6]) if system_lines else "системных событий с ID заказа нет"))

    open_orders = summary.get("open_orders", [])
    if open_orders:
        order_lines = [
            f"#{item.get('order_number')} — {item.get('status')} — {item.get('sets_total')} сет."
            for item in open_orders[:6]
        ]
        lines.append(f"Активные заказы в этом чате: {len(open_orders)}")
        lines.extend("  " + item for item in order_lines)
    else:
        lines.append("Активные заказы в этом чате: 0")

    cache = load_json(CACHE_FILE, {})
    try:
        cache_age_minutes = int(max(0, time.time() - os.path.getmtime(CACHE_FILE)) // 60)
    except OSError:
        cache_age_minutes = None
    freshness_error = inventory_cache_freshness_error(cache)
    try:
        stock_db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
        if not isinstance(stock_db, dict) or not isinstance(stock_db.get("vouchers"), dict):
            raise ValueError("Invalid voucher state; stock diagnostic is blocked.")
        available_sets, _details = _count_available_sets_after_reservation_filter(
            cache,
            orders=orders,
            vouchers=stock_db["vouchers"],
        )
    except Exception:
        available_sets = 0
        freshness_error = freshness_error or "Не удалось безопасно посчитать доступный склад."
    lines.append(
        "Склад: "
        + (f"{available_sets} полных сетов доступно" if freshness_error is None else "проверка не пройдена")
        + (f"; кэш {cache_age_minutes} мин. назад" if cache_age_minutes is not None else "; кэш отсутствует")
    )
    if freshness_error:
        lines.append("  Причина: " + freshness_error)

    steam_session = load_json(SESSION_FILE, {})
    steam_age = time.time() - float(steam_session.get("timestamp", 0) or 0)
    steam_ok = bool(steam_session.get("steamLoginSecure")) and 0 <= steam_age < 43200
    lines.append("Steam-сессия: " + ("актуальна по локальному сроку" if steam_ok else "отсутствует/устарела"))
    asf_ok, _asf_message = проверить_доступность_asf()
    lines.append("ASF: " + ("доступен" if asf_ok else "не отвечает/не запущен"))
    lines.append("Приём ссылок: " + ("ВКЛ" if policy["allow_chat_trade_url"] else "ВЫКЛ"))
    lines.append("Автовыдача: " + ("ВКЛ" if policy["auto_delivery"] else "ВЫКЛ"))
    revision = get_installed_revision()
    lines.append("Версия программы: " + (revision[:12] if revision else "не определена"))

    blockers = []
    if not policy["allow_chat_trade_url"]:
        blockers.append("приём trade-ссылок выключен")
    if not policy["auto_delivery"]:
        blockers.append("автовыдача выключена — Steam-отправка заблокирована настройкой")
    if buyer_id is None:
        blockers.append("FunPay не удалось определить ID покупателя")
    if latest.get("author_kind") == "system":
        blockers.append("последнее событие системное; старую ссылку нельзя использовать повторно")
    elif latest.get("author_kind") != "buyer":
        blockers.append("последнее сообщение не подтверждено как сообщение покупателя")
    elif not buyer_input.get("has_trade_url") and not buyer_input.get("has_text_attachment"):
        blockers.append("в последнем сообщении покупателя не найдена Steam-ссылка или текстовое вложение")
    if not open_orders:
        blockers.append("в журнале нет активного оплаченного заказа для этого чата")
    elif len(open_orders) > 1:
        blockers.append("несколько активных заказов — требуется точный выбор")
    if freshness_error:
        blockers.append("кэш склада не прошёл проверку свежести/целостности")
    unreserved_requirements = sum(
        int(item.get("sets_total", 0) or 0)
        for item in open_orders
        if not item.get("has_reservation")
    )
    if unreserved_requirements and available_sets < unreserved_requirements:
        blockers.append("доступного склада недостаточно для заказов без резерва")
    if not steam_ok:
        blockers.append("Steam-сессия отсутствует или устарела")
    if not asf_ok:
        blockers.append("ASF недоступен")

    lines.append("")
    lines.append("БЛОКИРУЮЩИЕ ПРИЧИНЫ:")
    lines.extend("• " + item for item in blockers[:8])
    if not blockers:
        lines.append("По read-only проверкам явных блокеров нет. Эта команда не отправляла Steam-предложение.")

    bot.send_message(
        message.chat.id,
        _bound_telegram_lines(lines[:32], limit=3500, marker="… Диагностика сокращена по ограничению размера."),
    )


def _bound_telegram_lines(lines, *, limit=3500, marker="… Остальная часть сообщения опущена."):
    """Keep plain-text/HTML Telegram output within a stable character limit."""
    output = []
    for line in lines:
        value = str(line)
        candidate = "\n".join((*output, value))
        if len(candidate) <= limit:
            output.append(value)
            continue
        marker = marker[:limit]
        while output and len("\n".join(output)) + len(marker) + 1 > limit:
            output.pop()
        used = len("\n".join(output))
        prefix_budget = max(0, limit - used - len(marker) - 1 - (1 if output else 0))
        if len(value) > prefix_budget:
            value = value[:prefix_budget]
            if value:
                output.append(value)
        output.append(marker)
        break
    result = "\n".join(output)
    return result[:limit]


@bot.message_handler(commands=["fporders"])
def funpay_orders_cmd(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    with funpay_orders_lock:
        orders = list(load_funpay_orders()["orders"].values())
    if not orders:
        bot.send_message(message.chat.id, "📋 Журнал FunPay пока пуст.")
        return
    orders.sort(key=lambda item: item.get("updated_at", 0), reverse=True)
    lines = ["📋 <b>Последние заказы FunPay</b>"]
    markup = types.InlineKeyboardMarkup(row_width=1)
    omitted = False
    for item in orders[:10]:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        number = str(item.get("funpay_order_number") or key or "—")
        status = str(item.get("status") or "unknown")
        input_kind = str(item.get("input_kind") or "нет")
        sets_total = item.get("sets_total")
        sets_text = str(sets_total) if isinstance(sets_total, int) and not isinstance(sets_total, bool) and 0 <= sets_total <= 999999999 else "?"
        line = (
            f"• <code>{_safe_html_text(number, 80)}</code> — {sets_text} сет., "
            f"{_safe_html_text(status, 64)}, данные: {_safe_html_text(input_kind, 64)}\n"
            f"  ключ: <code>{_safe_html_text(key, 80)}</code>"
        )
        if len("\n".join((*lines, line))) > 3300:
            omitted = True
            break
        lines.append(line)
        callback_data = f"fporder:{key}"
        if key and redact_text(key) == key and len(callback_data.encode("utf-8")) <= 64:
            button_label = redact_text(number)[:40]
            markup.add(types.InlineKeyboardButton(f"🔎 Открыть {button_label}", callback_data=callback_data))
    if omitted:
        lines.append("… Остальные заказы не помещены в это сообщение.")
    text = "\n".join(lines)
    if len(text) > 3500:
        text = "⚠️ Список заказов слишком велик; открой отдельные карточки заказов."
    bot.send_message(message.chat.id, text, parse_mode="HTML", reply_markup=markup)


_funpay_order_card_text = карточка_заказа


def _funpay_order_card_markup(order_key):
    markup = types.InlineKeyboardMarkup(row_width=2)
    buttons = []
    for label, prefix in (
        ("🔎 Проверить Steam", "fporder_steam:"),
        ("🔄 Обновить карточку", "fporder:"),
    ):
        callback_data = prefix + str(order_key)
        if len(callback_data.encode("utf-8")) <= 64:
            buttons.append(types.InlineKeyboardButton(label, callback_data=callback_data))
    if not buttons:
        return None
    markup.add(*buttons)
    return markup


@bot.message_handler(commands=["fporder"])
def funpay_order_card_cmd(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user or message.from_user.id != db.get("admin_id")
    ):
        return
    key = (message.text or "").strip().partition(" ")[2].strip()
    with funpay_orders_lock:
        order = load_funpay_orders()["orders"].get(key)
    bot.send_message(
        message.chat.id,
        _funpay_order_card_text(order),
        reply_markup=_funpay_order_card_markup(key) if order else build_admin_keyboard(),
        parse_mode="HTML",
    )


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fporder:"))
def funpay_order_card_callback(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or not call.from_user
        or call.message.chat.type != "private"
        or call.message.chat.id != db.get("admin_id")
        or call.from_user.id != db.get("admin_id")
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    key = call.data.partition(":")[2]
    with funpay_orders_lock:
        order = load_funpay_orders()["orders"].get(key)
    bot.edit_message_text(
        _funpay_order_card_text(order), call.message.chat.id, call.message.message_id,
        reply_markup=_funpay_order_card_markup(key) if order else build_admin_keyboard(), parse_mode="HTML",
    )
    bot.answer_callback_query(call.id, "Карточка обновлена.")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fporder_steam:"))
def funpay_order_steam_callback(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or not call.from_user
        or call.message.chat.type != "private"
        or call.message.chat.id != db.get("admin_id")
        or call.from_user.id != db.get("admin_id")
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    bot.answer_callback_query(call.id, "Проверяю Steam в режиме только чтения.")
    steam_offers_status_cmd(call.message)


@bot.message_handler(commands=["fpreceiver"])
@_store_operation_gate.operation()
def funpay_expected_recipient_cmd(message):
    """Store an explicitly operator-verified Steam ID before any uncertain send."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not isinstance(db, dict)
        or not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return

    parts = (message.text or "").strip().split()
    if len(parts) != 4 or parts[3] != "CONFIRM_INDEPENDENT":
        bot.send_message(
            message.chat.id,
            "Использование: /fpreceiver КЛЮЧ STEAM_ID CONFIRM_INDEPENDENT\n"
            "Укажи ID, независимо проверенный оператором по аккаунту покупателя, а не из Trade URL. "
            "Команда только фиксирует expected ID; Steam offer не отправляется.",
        )
        return

    key = parts[1]
    expected_partner = normalize_steam_account_id(parts[2])
    if not expected_partner:
        bot.send_message(message.chat.id, "❌ Некорректный Steam Account ID/SteamID64; заказ не изменён.")
        return

    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data.get("orders", {}).get(key)
        if not isinstance(record, dict):
            bot.send_message(message.chat.id, "❌ Заказ не найден; ledger не изменён.")
            return
        state_before = str(record.get("status") or "unknown")
        if record.get("steam_trade_offer_id") or record.get("funpay_refunded") or state_before in {
            "sending", "delivery_uncertain", "offer_sent", "offer_pending_confirmation",
            "completion_review", "refund_review", "completed", "refunded", "cancelled",
        }:
            bot.send_message(
                message.chat.id,
                "❌ Получателя нельзя менять после отправки, неопределённого результата, возврата или закрытия заказа. "
                "Ledger и резерв не изменены.",
            )
            return
        if state_before not in {"awaiting_input", "input_received", "reserved", "retry_required", "review"}:
            bot.send_message(message.chat.id, "❌ Текущий статус не допускает установки expected recipient ID.")
            return
        if state_before == "review" and record.get("manual_review_reason") != "recipient_unverified":
            bot.send_message(message.chat.id, "❌ Review заказа не относится к неподтверждённому recipient.")
            return

        existing_partner = normalize_steam_account_id(record.get("expected_steam_partner_id"))
        if existing_partner:
            if existing_partner == expected_partner:
                bot.send_message(message.chat.id, "ℹ️ Этот expected Steam ID уже записан; ledger не менялся.")
            else:
                bot.send_message(
                    message.chat.id,
                    "❌ Expected Steam ID уже установлен и не может быть заменён этой командой.",
                )
            return

        verified_at = int(time.time())
        record["expected_steam_partner_id"] = expected_partner
        record["expected_recipient_verification"] = {
            "source": "admin_independent_attestation",
            "expected_partner_id": expected_partner,
            "verified_by": int(message.from_user.id),
            "verified_at": verified_at,
        }
        record["updated_at"] = verified_at
        record.setdefault("notes", []).append(
            "Оператор независимо сверил expected Steam ID по аккаунту покупателя; trade URL не использовался как источник."
        )
        try:
            save_json(FP_ORDERS_FILE, data)
        except Exception as exc:
            logging.error(
                "Could not persist independent FunPay recipient verification (%s)",
                type(exc).__name__,
            )
            bot.send_message(
                message.chat.id,
                "⚠️ Независимая проверка получателя не сохранена: хранилище недоступно. "
                "Ledger и резерв не изменены; повтори команду после проверки диска.",
            )
            return
        log_funpay_audit(
            record.get("key") or key,
            "recipient_verification",
            state_before,
            "set_expected_steam_partner_id",
            "verified",
            source="funpay_admin",
        )

    bot.send_message(
        message.chat.id,
        "✅ Независимо проверенный expected Steam ID записан. Следующая trade-ссылка будет сверена с ним; "
        "эта команда не отправляла Steam offer и не меняла резерв.",
    )


@bot.message_handler(commands=["fpofferresolve"])
@_store_operation_gate.operation()
def funpay_offer_resolve_cmd(message):
    """Manually reconcile an offer only after its real status was checked in Steam."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not isinstance(db, dict)
        or not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    parts = (message.text or "").strip().split()
    if (
        len(parts) not in {3, 5}
        or parts[2].lower() not in {"accepted", "returned"}
        or (parts[2].lower() == "accepted" and len(parts) != 5)
        or (parts[2].lower() == "returned" and len(parts) != 3)
    ):
        bot.send_message(
            message.chat.id,
            "Использование: /fpofferresolve КЛЮЧ accepted STEAM_ID ЧИСЛО_КАРТОЧЕК | returned\n"
            "Указывайте данные только после ручной проверки истории предложения в Steam."
        )
        return

    key, resolution = parts[1], parts[2].lower()
    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data["orders"].get(key)
        if not isinstance(record, dict):
            bot.send_message(message.chat.id, "❌ Заказ не найден.")
            return
        state_before = record.get("status")
        if state_before == "sending":
            bot.send_message(
                message.chat.id,
                "❌ Ручная сверка недоступна: текущая отправка Steam ещё не завершена."
            )
            return
        if state_before not in {
            "offer_sent", "offer_pending_confirmation", "delivery_uncertain", "completion_review"
        }:
            bot.send_message(message.chat.id, "❌ У заказа нет предложения, которое нужно сверить.")
            return
        manual_recipient_evidence = None
        if resolution == "accepted":
            stored_offer_id = str(record.get("steam_trade_offer_id") or "")
            if not stored_offer_id.isascii() or not stored_offer_id.isdigit():
                bot.send_message(
                    message.chat.id,
                    "❌ Заказ не завершён: в ledger нет проверяемого числового Steam offer ID. "
                    "Резерв сохранён для ручной сверки Steam history.",
                )
                return
            expected_partner = normalize_steam_account_id(record.get("expected_steam_partner_id"))
            actual_partner = normalize_steam_account_id(parts[3])
            reservation = record.get("reservation")
            asset_ids = reservation.get("asset_ids") if isinstance(reservation, dict) else None
            valid_assets = (
                isinstance(asset_ids, list)
                and bool(asset_ids)
                and all(str(asset_id).isascii() and str(asset_id).isdigit() for asset_id in asset_ids)
                and len({str(asset_id) for asset_id in asset_ids}) == len(asset_ids)
            )
            asset_count = parts[4]
            if (
                not expected_partner
                or not actual_partner
                or actual_partner != expected_partner
                or not asset_count.isascii()
                or not asset_count.isdigit()
                or len(asset_count) > 10
                or not valid_assets
                or int(asset_count) != len(asset_ids)
            ):
                bot.send_message(
                    message.chat.id,
                    "❌ Заказ не завершён: требуется независимо подтверждённый expected Steam ID, "
                    "совпадающий ID из Steam history и точное число зарезервированных карточек. "
                    "Использование: /fpofferresolve КЛЮЧ accepted STEAM_ID ЧИСЛО_КАРТОЧЕК. Резерв сохранён.",
                )
                return
            manual_recipient_evidence = {
                "source": "steam_offer_history",
                "partner_id": actual_partner,
                "asset_count": int(asset_count),
                "verified_by": int(message.from_user.id),
                "verified_at": int(time.time()),
            }
            if not consume_reservation_from_cache(reservation) or not record_consumed_asset_ids(record, reservation):
                bot.send_message(
                    message.chat.id,
                    "❌ Заказ не закрыт: проданные asset ID не удалось надёжно удалить из складского кэша. Резерв сохранён.",
                )
                return
            record["reservation"] = None
            record["status"] = "completed"
            record["resolved_at"] = int(time.time())
            record["manual_recipient_verification"] = manual_recipient_evidence
            record.setdefault("notes", []).append(
                "Администратор сверил Steam recipient ID и число карточек с независимым expected ID и резервом."
            )
            result_text = "✅ Заказ отмечен завершённым. Карточки обратно в склад не возвращались."
        else:
            reservation = record.get("reservation")
            if not isinstance(reservation, dict) or not reservation.get("asset_locations"):
                bot.send_message(
                    message.chat.id,
                    "❌ У заказа нет полного резерва. Автоматическое восстановление невозможно; нужна ручная сверка склада."
                )
                return
            assets_present, inventory_message = _reservation_assets_present_on_steam(reservation)
            if not assets_present:
                bot.send_message(
                    message.chat.id,
                    "❌ Резерв не восстановлен: Steam не подтвердил наличие точных карточек в инвентаре продавца. "
                    + str(inventory_message),
                )
                return
            restored = restore_reservation_to_cache(reservation)
            if not restored:
                bot.send_message(message.chat.id, "❌ Не удалось восстановить резерв; данные заказа не изменены.")
                return
            record["reservation"] = None
            record.pop("steam_trade_offer_id", None)
            record["steam_offer_confirmed"] = False
            record["status"] = "retry_required"
            record["resolved_at"] = int(time.time())
            record.setdefault("notes", []).append(
                "Администратор подтвердил, что предложение отменено/отклонено/истекло и карточки вернулись в инвентарь."
            )
            result_text = "✅ Резерв восстановлен. Заказ ждёт новую trade-ссылку/текстовый файл."
        record["updated_at"] = int(time.time())
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(
            "",
            "manual_state_change",
            state_before,
            "fpofferresolve",
            resolution,
            source="funpay_admin",
        )
    bot.send_message(message.chat.id, result_text)


def _reservation_assets_present_on_steam(reservation):
    """Prove exact reserved assets are still on the seller before a refund restore."""
    if not isinstance(reservation, dict):
        return False, "Резерв отсутствует."
    raw_ids = reservation.get("asset_ids")
    steam_id = str(reservation.get("steam_id") or STEAM_ID or "").strip()
    if not isinstance(raw_ids, list) or not raw_ids or not steam_id.isdigit():
        return False, "В резерве нет проверяемых asset_id/steam_id."
    expected = {str(value) for value in raw_ids if str(value).isdigit()}
    if len(expected) != len(raw_ids):
        return False, "Резерв содержит некорректные asset_id."

    cookie, error = get_steam_session()
    if not cookie:
        return False, "Steam-сессия не подтверждена: " + str(error or "нужна авторизация.")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json",
    })
    cookies = {
        "steamLoginSecure": cookie,
        "Steam_Language": "english",
        "sessionid": "".join(random.choices("0123456789abcdef", k=24)),
    }
    seen = set()
    cursor = None
    try:
        for _page in range(20):
            params = {"l": "english", "count": 2000}
            if cursor is not None:
                params["start_assetid"] = cursor
            response = session.get(
                f"https://steamcommunity.com/inventory/{steam_id}/753/6",
                params=params,
                cookies=cookies,
                timeout=20,
            )
            if response.status_code == 429:
                return False, "Steam ограничил частоту запросов; повтори позже."
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not payload.get("success"):
                return False, "Steam не подтвердил чтение инвентаря."
            for asset in payload.get("assets") or []:
                if isinstance(asset, dict) and str(asset.get("assetid") or "").isdigit():
                    seen.add(str(asset["assetid"]))
            if not payload.get("more_items"):
                break
            next_cursor = str(payload.get("last_assetid") or "").strip()
            if not next_cursor.isdigit() or next_cursor == cursor:
                return False, "Steam вернул некорректную пагинацию инвентаря."
            cursor = next_cursor
        else:
            return False, "Инвентарь Steam слишком большой для безопасной проверки."
    except (requests.RequestException, ValueError, TypeError):
        return False, "Не удалось безопасно прочитать инвентарь Steam."

    missing = expected - seen
    if missing:
        return False, f"В инвентаре Steam отсутствуют {len(missing)} из {len(expected)} зарезервированных предметов."
    return True, f"Все {len(expected)} зарезервированных предметов найдены в инвентаре Steam."


@bot.message_handler(commands=["fprefundresolve"])
@_store_operation_gate.operation()
def funpay_refund_resolve_cmd(message):
    """Restore a refund reservation only after exact assets are proven on Steam."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    parts = (message.text or "").strip().split()
    if len(parts) != 3 or parts[2].lower() != "confirm":
        bot.send_message(
            message.chat.id,
            "Использование: /fprefundresolve КЛЮЧ confirm\n"
            "Команда вернёт резерв в склад только если все asset_id найдены в Steam. "
            "Без confirm ничего не меняется.",
        )
        return
    key = parts[1]
    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data["orders"].get(key)
        if not isinstance(record, dict):
            bot.send_message(message.chat.id, "❌ Заказ не найден.")
            return
        state_before = record.get("status")
        if state_before != "refund_review":
            bot.send_message(message.chat.id, "❌ Команда доступна только для статуса refund_review.")
            return
        reservation = record.get("reservation")
        proven, proof_message = _reservation_assets_present_on_steam(reservation)
        if not proven:
            bot.send_message(message.chat.id, "❌ Резерв не снят: " + proof_message)
            return
        if not restore_reservation_to_cache(reservation):
            bot.send_message(message.chat.id, "❌ Резерв не снят: склад не удалось восстановить; заказ сохранён.")
            return
        record["reservation"] = None
        record["status"] = "refunded"
        record["resolved_at"] = int(time.time())
        record.setdefault("notes", []).append(
            "Администратор подтвердил возврат после проверки точных asset_id в Steam; резерв восстановлен в склад."
        )
        record["updated_at"] = int(time.time())
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(
            record.get("key") or key,
            "manual_state_change",
            state_before,
            "fprefundresolve",
            "reservation_restored",
            source="funpay_admin",
        )
    bot.send_message(message.chat.id, "✅ " + proof_message + " Резерв возвращён в склад, заказ отмечен refunded.")


@bot.message_handler(commands=["fprelease"])
@_store_operation_gate.operation()
def funpay_release_cmd(message):
    """Release an undelivered reservation by its journal key, with an audit note."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        bot.send_message(message.chat.id, "Использование: `/fprelease КЛЮЧ_ИЗ_fporders`", parse_mode="Markdown")
        return
    key = parts[1].strip()
    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data["orders"].get(key)
        if not isinstance(record, dict):
            bot.send_message(message.chat.id, "❌ Заказ не найден.")
            return
        if record.get("status") == "cancelled" and not record.get("reservation"):
            bot.send_message(message.chat.id, "ℹ️ Заказ уже отменён.")
            return
        if record.get("status") == "refund_review":
            bot.send_message(
                message.chat.id,
                "❌ Резерв не снят: после возврата требуется ручная сверка состояния выдачи в Steam и FunPay."
            )
            return
        if record.get("manual_review_reason") == "wrong_recipient":
            bot.send_message(
                message.chat.id,
                "❌ Резерв не снят: заказ помечен как wrong_recipient. Сначала вручную сверь историю Steam; "
                "неопределённый результат нельзя разрешить снятием резерва.",
            )
            return
        if record.get("status") in {"sending", "delivery_uncertain", "completion_review", "offer_sent", "offer_pending_confirmation", "completed"} or record.get("steam_trade_offer_id"):
            bot.send_message(
                message.chat.id,
                "❌ У заказа есть или могло быть создано предложение Steam. Используй /fpofferresolve КЛЮЧ accepted STEAM_ID ЧИСЛО_КАРТОЧЕК | returned после проверки Steam history."
            )
            return
        if record.get("status") == "retry_required" and not record.get("reservation"):
            bot.send_message(message.chat.id, "❌ Резерва уже нет; заказ ожидает новые данные, а не снятие резерва.")
            return
        if record.get("status") == "delivered":
            bot.send_message(message.chat.id, "❌ Нельзя снять резерв с уже выданного заказа.")
            return
        reservation = record.get("reservation")
        if reservation:
            restored = restore_reservation_to_cache(reservation)
            if not restored:
                # Never erase the only reservation journal when stock restoration fails.
                bot.send_message(
                    message.chat.id,
                    "❌ Резерв не снят: запись неполная или склад не удалось восстановить. "
                    "Заказ и резерв сохранены для ручной проверки."
                )
                return
        else:
            restored = False

        record["reservation"] = None
        record["status"] = "cancelled"
        record["updated_at"] = int(time.time())
        record.setdefault("notes", []).append(
            "Резерв снят администратором через /fprelease."
            if restored else "Заказ отменён администратором; активного резерва не было."
        )
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(
            "",
            "manual_state_change",
            "reservation_present" if restored else "no_reservation",
            "fprelease",
            "reservation_restored" if restored else "cancelled_without_reservation",
            source="funpay_admin",
        )
    bot.send_message(
        message.chat.id,
        "✅ Резерв снят и карточки возвращены на склад."
        if restored else "✅ Заказ помечен отменённым; активного резерва не было."
    )

@bot.message_handler(func=lambda m: m.text == "🔗 Где взять трейд-ссылку?")
def customer_help_tradeurl(message):
    bot.send_message(
        message.chat.id,
        "🔗 **Где найти вашу ссылку на обмен (Trade URL):**\n\n"
        "1. Нажмите кнопку ниже (или зайдите в **Steam ➔ Инвентарь ➔ Предложения обмена ➔ Кто может отправлять мне предложения обмена**).\n"
        "2. Пролистайте в самый низ до раздела **«Сторонние сайты»** и скопируйте ссылку, в которой есть слова `tradeoffer/new/?partner=...&token=...`\n"
        "3. ⚠️ Убедитесь, что ваш **Инвентарь открыт (Публичный)**!",
        reply_markup=get_tradeurl_help_markup(),
        parse_mode="Markdown"
    )

@bot.message_handler(func=lambda m: m.text == "❓ Как получить карточки?")
def customer_help_howto(message):
    bot.send_message(
        message.chat.id,
        "❓ **Инструкция по активации пин-кода:**\n\n"
        "Отправьте пин-код (`SET...`) и вашу **Трейд-ссылку** (`https://steamcommunity.com/tradeoffer/new/?partner=...&token=...`) в одном или двух сообщениях.\n\n"
        "⚠️ Обычная ссылка на профиль (`/profiles/...` или `/id/...`) не является трейд-ссылкой!",
        reply_markup=get_tradeurl_help_markup(),
        parse_mode="Markdown"
    )

@bot.message_handler(func=lambda m: m.text and m.text.startswith("⚙️ Автозапуск Windows:"))
def handle_toggle_autostart(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    _, msg = toggle_autostart()
    bot.send_message(message.chat.id, msg, reply_markup=build_admin_keyboard())

@bot.message_handler(func=lambda m: m.text == "🔑 Ключ FunPay: задан 🟢" or m.text == "🔑 Ключ FunPay: НЕ задан 🔴")
def show_funpay_key_status(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict):
        return
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    config = load_json(FP_CONFIG_FILE, {})
    key = config.get("golden_key", "") if isinstance(config, dict) else None
    if not isinstance(key, str):
        bot.send_message(
            message.chat.id,
            "⚠️ Не удалось проверить конфигурацию FunPay; Golden Key и настройки не изменены.",
            reply_markup=build_admin_keyboard(),
        )
        return
    key = key.strip()
    if key:
        status = "🟢 Ключ FunPay сохранён. Для замены используй /fp_set_key."
    else:
        status = "🔴 Ключ FunPay не задан."
    bot.send_message(
        message.chat.id,
        f"{status}\n\nЧтобы задать или заменить ключ, отправь команду:\n`/fp_set_key ТВОЙ_GOLDEN_KEY`\n\nПолный ключ не показывается в панели.",
        parse_mode="Markdown",
        reply_markup=build_admin_keyboard()
    )

def _send_funpay_readonly_status(message):
    """Show FunPay status without changing config or raising lots."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict):
        return
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return

    cfg = load_json(FP_CONFIG_FILE, {})
    golden_key = cfg.get("golden_key", "") if isinstance(cfg, dict) else None
    if not isinstance(golden_key, str):
        bot.send_message(
            message.chat.id,
            "⚠️ Не удалось проверить конфигурацию FunPay; соединение не проверялось.",
            reply_markup=build_admin_keyboard(),
        )
        return
    ok, check_message = funpay_ping_and_raise(raise_lots=False)
    golden_key_configured = bool(golden_key.strip())

    if ok:
        connection_detail = "Подключение FunPay подтверждено."
    elif not golden_key_configured:
        connection_detail = "Ключ FunPay не настроен. Задать его можно отдельной административной командой /fp_set_key."
    else:
        connection_detail = redact_text(
            str(check_message or fp_state.get("error") or "Не удалось подтвердить подключение.")
        )[:300]

    status_icon = "🟢 ОНЛАЙН" if fp_state.get("online") else "🔴 НЕ ПОДТВЕРЖДЁН"
    key_status = "настроен" if golden_key_configured else "не задан"
    text = (
        "📡 <b>Статус FunPay</b>\n\n"
        f"• Подключение: <b>{status_icon}</b>\n"
        f"• ID аккаунта: <code>{html.escape(str(fp_state.get('user_id') or '—'))}</code>\n"
        f"• Последний пинг: <code>{html.escape(str(fp_state.get('last_ping', 'Никогда')))}</code>\n"
        f"• Ключ: <b>{key_status}</b>\n"
        f"• Диагностика: {html.escape(connection_detail)}\n"
        f"• Автоподнятие лотов: <code>{html.escape(str(fp_state.get('last_raise', 'Без изменений этой проверкой')))}</code>\n\n"
        "🔒 Команда работает только в режиме чтения: конфигурация и Golden Key не изменяются, "
        "поднятие лотов не запускается."
    )
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["fp"])
def funpay_status_cmd(message):
    """Read-only /fp status command; never accepts or persists a Golden Key."""
    parts = (message.text or "").split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    if command != "/fp" or (len(parts) > 1 and parts[1].strip().lower() != "status"):
        bot.send_message(
            message.chat.id,
            "Использование: `/fp` или `/fp status` для просмотра статуса. "
            "Для установки/замены Golden Key используй `/fp_set_key`.",
            parse_mode="Markdown",
        )
        return
    _send_funpay_readonly_status(message)


@bot.message_handler(commands=["fp_status"])
def funpay_status_alias_cmd(message):
    """Read-only alias for FunPay status."""
    _send_funpay_readonly_status(message)


@bot.message_handler(commands=["asf_status"])
def статус_asf_cmd(message):
    """Read-only ASF status command; never changes ASF configuration."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return

    доступен, _результат = проверить_доступность_asf()
    if доступен:
        текст = "🟢 ASF доступен через IPC."
    else:
        текст = "🔴 ASF недоступен через IPC."

    bot.send_message(
        message.chat.id,
        текст,
        reply_markup=build_admin_keyboard(),
    )


@bot.message_handler(commands=["fp_set_key"])
def set_fp_key(message):
    """Explicit admin-only Golden Key configuration; never raises lots."""
    command_deleted = False
    if message.chat and getattr(message, "message_id", None) is not None:
        try:
            bot.delete_message(message.chat.id, message.message_id)
            command_deleted = True
        except Exception:
            logging.info("Could not delete FunPay key command message.")

    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    if not command_deleted:
        bot.send_message(
            message.chat.id,
            "❌ Не удалось удалить сообщение с Golden Key; ключ не сохранён. Проверь возможность удаления и повтори команду в личном чате.",
        )
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        bot.send_message(
            message.chat.id,
            "Использование: `/fp_set_key ТВОЙ_GOLDEN_KEY`. "
            "Команда изменяет только сохранённый Golden Key.",
            parse_mode="Markdown",
        )
        return

    key = parts[1].strip()
    try:
        update_funpay_config(lambda config: config.update({"golden_key": key}))
    except (OSError, TypeError, ValueError):
        bot.send_message(
            message.chat.id,
            "⚠️ Конфигурация FunPay повреждена или недоступна; Golden Key и настройки не изменены.",
        )
        return
    # The safety gate remains owned by startup migration; key configuration
    # must not reset raise throttling or trigger a lot-raise request.

    bot.send_message(message.chat.id, "⏳ Проверяю ключ `golden_key` на FunPay без поднятия лотов...", parse_mode="Markdown")
    ok, msg = funpay_ping_and_raise(raise_lots=False)
    if ok:
        bot.send_message(
            message.chat.id,
            f"✅ **Golden Key сохранён, подключение FunPay подтверждено.** (ID: `{fp_state['user_id']}`)\n"
            "Поднятие лотов этой командой не выполняется. Автоматизация принимает Steam Trade URL обычным сообщением или небольшим текстовым файлом, прикреплённым к чату заказа. Внешние ссылки не используются.",
            reply_markup=build_admin_keyboard(),
            parse_mode="Markdown",
        )
    else:
        safe_error = redact_text(str(msg))[:500]
        bot.send_message(message.chat.id, f"⚠️ Golden Key сохранён, но подключение не подтверждено: {safe_error}")

def build_funpay_dashboard_text():
    """Build a read-only owner dashboard; never triggers delivery or lot raising."""
    policy = get_funpay_delivery_policy()
    with funpay_orders_lock:
        ledger = load_funpay_orders()
        order_records = ledger["orders"]
        orders = list(order_records.values())

    counts = {}
    for order in orders:
        status = str(order.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1

    cache = load_json(CACHE_FILE, {})
    stock_known = isinstance(cache, dict) and bool(cache)
    available_sets = 0
    if stock_known:
        try:
            count_available_sets(cache)
            stock_db = load_json_for_update(DB_FILE, {"admin_id": None, "vouchers": {}})
            if not isinstance(stock_db, dict) or not isinstance(stock_db.get("vouchers"), dict):
                raise ValueError("Invalid voucher state; dashboard stock is blocked.")
            cache = apply_reserved_assets_to_cache(
                cache,
                orders=order_records,
                vouchers=stock_db["vouchers"],
                consumed_asset_ids=ledger.get("consumed_asset_ids", []),
            )
            available_sets, _ = count_available_sets(cache)
        except (AttributeError, TypeError, ValueError):
            stock_known = False
    if not stock_known:
        freshness_error = "остаток не прошёл проверку целостности."
    else:
        freshness_error = inventory_cache_freshness_error(cache)
    reserved = sum(1 for order in orders if order.get("reservation"))
    pending = sum(1 for order in orders if order.get("status") in {"awaiting_input", "input_received", "reserved", "retry_required"})
    review = sum(counts.get(status, 0) for status in {"review", "delivery_uncertain", "completion_review"})
    offers_sent = counts.get("offer_sent", 0)
    offers_pending_confirmation = counts.get("offer_pending_confirmation", 0)
    completed = counts.get("completed", 0)
    cancelled = counts.get("cancelled", 0)
    return панель_funpay({
        "online": _funpay_connection_is_fresh(),
        "last_ping": fp_state.get("last_ping", "Никогда"),
        "available_sets": available_sets if stock_known else None,
        "freshness_error": freshness_error,
        "orders": len(orders),
        "pending": pending,
        "reserved": reserved,
        "review": review,
        "offers_sent": offers_sent,
        "offers_pending_confirmation": offers_pending_confirmation,
        "completed": completed,
        "cancelled": cancelled,
        "input_mode": policy.get("input_mode", "both"),
        "auto_delivery": policy.get("auto_delivery") is True,
        "last_error": redact_text(fp_state.get("error")) if fp_state.get("error") else None,
    })


def build_funpay_dashboard_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🔄 Обновить сводку", callback_data="fpdash_refresh"),
        types.InlineKeyboardButton("📋 Последние заказы", callback_data="fpdash_orders"),
    )
    markup.add(
        types.InlineKeyboardButton("🩺 Диагностика чата", callback_data="fpdiag_help")
    )
    return markup


@bot.message_handler(func=lambda m: m.text in {"🚦 Автовыдача: ВКЛ 🟢", "🚦 Автовыдача: ВЫКЛ 🔴"})
def toggle_funpay_auto_delivery(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    cfg = update_funpay_config(
        lambda current: current.update({
            "auto_delivery_funpay": not (current.get("auto_delivery_funpay", False) is True)
        })
    )
    state = "ВКЛЮЧЕНА" if cfg["auto_delivery_funpay"] else "ВЫКЛЮЧЕНА"
    bot.send_message(message.chat.id, f"🚦 Автовыдача FunPay {state}.", reply_markup=build_admin_keyboard())

@bot.message_handler(func=lambda m: m.text in {"📨 Приём ссылок: ВКЛ 🟢", "📨 Приём ссылок: ВЫКЛ 🔴"})
def toggle_funpay_link_input(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    cfg = update_funpay_config(
        lambda current: current.update({
            "allow_chat_trade_url": not (current.get("allow_chat_trade_url", True) is True)
        })
    )
    state = "ВКЛЮЧЁН" if cfg["allow_chat_trade_url"] else "ВЫКЛЮЧЕН"
    bot.send_message(message.chat.id, f"📨 Приём ссылок из чата FunPay {state}.", reply_markup=build_admin_keyboard())

@bot.message_handler(func=lambda m: m.text == "📋 Панель FunPay — сводка")
def show_funpay_dashboard(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    bot.send_message(
        message.chat.id,
        build_funpay_dashboard_text(),
        reply_markup=build_funpay_dashboard_markup(),
        parse_mode="HTML",
    )


@bot.callback_query_handler(func=lambda call: call.data in {"fpdash_refresh", "fpdash_orders", "fpdiag_help"})
def funpay_dashboard_callback(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or not call.from_user
        or call.message.chat.type != "private"
        or call.message.chat.id != db.get("admin_id")
        or call.from_user.id != db.get("admin_id")
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    if call.data == "fpdiag_help":
        bot.answer_callback_query(call.id, "Диагностика без выдачи.")
        bot.send_message(
            call.message.chat.id,
            "Для проверки конкретной переписки отправь команду:\n"
            "<code>/fpdiag 297865070</code>\n"
            "Замени номер на ID нужного чата FunPay. Команда ничего не отправляет в Steam.",
            parse_mode="HTML",
        )
        return
    if call.data == "fpdash_orders":
        with funpay_orders_lock:
            orders = list(load_funpay_orders()["orders"].values())
        orders.sort(key=lambda item: item.get("updated_at", 0), reverse=True)
        lines = ["📋 <b>ПОСЛЕДНИЕ ЗАКАЗЫ FUNPAY</b>"]
        for item in orders[:10]:
            number = _safe_html_text(item.get("funpay_order_number") or item.get("key") or "без номера", 128)
            status = _safe_html_text(item.get("status", "unknown"), 80)
            kind = _safe_html_text(item.get("input_kind") or "данные не получены", 80)
            raw_sets = item.get("sets_total", 0)
            sets_total = raw_sets if (
                isinstance(raw_sets, int) and not isinstance(raw_sets, bool) and 0 <= raw_sets <= 500
            ) else "?"
            line = (
                f"• <b>{number}</b> — {sets_total} сет. — {status}\n"
                f"  Вход: {kind}"
            )
            if len("\n".join((*lines, line))) > 3400:
                omitted = min(10, len(orders)) - (len(lines) - 1)
                marker = f"… ещё {max(1, omitted)} заказов не помещено в это сообщение."
                if len("\n".join((*lines, marker))) <= 3500:
                    lines.append(marker)
                break
            lines.append(line)
        text = "\n".join(lines) if len(lines) > 1 else "📋 Журнал заказов FunPay пока пуст."
    else:
        text = build_funpay_dashboard_text()
    try:
        bot.edit_message_text(
            text, call.message.chat.id, call.message.message_id,
            reply_markup=build_funpay_dashboard_markup(), parse_mode="HTML"
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logging.exception("Не удалось обновить панель FunPay")
    bot.answer_callback_query(call.id, "Сводка обновлена." if call.data == "fpdash_refresh" else "Журнал обновлён.")


@bot.callback_query_handler(func=lambda call: call.data in {"podash_refresh", "podash_orders"})
def playerok_dashboard_callback(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or call.message.chat.id != db.get("admin_id")
        or call.from_user.id != db.get("admin_id")
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    text = build_playerok_dashboard_text(show_orders=(call.data == "podash_orders"))
    try:
        bot.edit_message_text(
            text, call.message.chat.id, call.message.message_id,
            reply_markup=build_playerok_dashboard_markup(), parse_mode="HTML"
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logging.exception("Не удалось обновить панель Playerok")
    bot.answer_callback_query(call.id, "Сделки обновлены." if call.data == "podash_refresh" else "Журнал обновлён.")

@bot.message_handler(func=lambda m: m.text == "🟢 Статус FunPay 24/7")
def check_fp_status(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    # Read the last known state only. Connectivity checks and scheduled lot raises
    # are handled by the background worker, never by this read-only dashboard.
    funpay_online = _funpay_connection_is_fresh()
    status_icon = "🟢 ОНЛАЙН АКТИВЕН" if funpay_online else "🔴 НЕ ПОДКЛЮЧЕН"
    auto_status = "ВКЛЮЧЕН 🟢" if is_autostart_enabled() else "ВЫКЛЮЧЕН 🔴"
    cfg = load_json(FP_CONFIG_FILE, {})
    if not isinstance(cfg, dict) or (
        "golden_key" in cfg and not isinstance(cfg["golden_key"], str)
    ):
        bot.send_message(
            message.chat.id,
            "⚠️ Конфигурация FunPay повреждена. Статус не подтверждён; данные не изменены.",
            reply_markup=build_admin_keyboard(),
        )
        return
    golden_key_configured = bool(str(cfg.get("golden_key", "")).strip())
    if fp_state.get("error"):
        connection_detail = redact_text(str(fp_state["error"]))[:300]
    elif not golden_key_configured:
        connection_detail = "Ключ FunPay не настроен. Для подключения задай Golden Key отдельной командой /fp_set_key."
    elif not funpay_online:
        connection_detail = "Нет свежего подтверждения соединения. Проверь статус командой /fp_status или /fp status."
    else:
        connection_detail = "Подключение подтверждено."
    text = (
        f"📡 <b>Статус системы FunPay:</b>\n\n"
        f"• Статус: <b>{status_icon}</b> (ID: <code>{html.escape(str(fp_state['user_id']))}</code>)\n"
        f"• Последний пинг: <code>{html.escape(str(fp_state['last_ping']))}</code>\n"
        f"• Автоподнятие лотов: <code>{html.escape(str(fp_state['last_raise']))}</code>\n"
        f"• Диагностика: {html.escape(connection_detail)}\n"
        f"• Автовыдача FunPay: <b>Приостановлена до подтверждения разрешенного способа передачи</b>\n"
        f"• Автозапуск Windows: <b>{auto_status}</b>\n\n"
        "🔐 Не отправляй golden_key в групповые чаты и не публикуй его в сообщениях покупателям."
    )
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.callback_query_handler(func=lambda call: call.data.startswith("fpreply_"))
def callback_fp_reply(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or not call.from_user
        or call.message.chat.type != "private"
        or call.message.chat.id != db.get("admin_id")
        or call.from_user.id != db.get("admin_id")
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    parts = call.data.split("_", 2)
    if len(parts) != 2 or not parts[1].isascii() or not parts[1].isdigit():
        bot.answer_callback_query(call.id, "Некорректная цель ответа.", show_alert=True)
        return
    node_id = parts[1]
    active_reply_target[call.message.chat.id] = node_id
    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        f"✍️ Напиши следующим сообщением ответ покупателю (чат #node{node_id}).\n"
        f"Отправь /cancel для отмены."
    )

@bot.message_handler(func=lambda m: m.text == "🔄 Обновить кэш склада")
def handle_refresh_cache(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    bot.send_message(message.chat.id, "🔐 Авторизуюсь в Steam через ASF и скачиваю инвентарь...")
    cache_data, err = update_inventory_cache()
    if err:
        bot.send_message(message.chat.id, f"⚠️ {redact_text(str(err))[:1000]}")
        return
    total_sets, details = count_available_sets(cache_data)
    total_cards = cache_data.get("total_cards") if isinstance(cache_data, dict) else None
    total_cards_text = str(total_cards) if isinstance(total_cards, int) and not isinstance(total_cards, bool) and total_cards >= 0 else "неизвестно"
    lines = [
        "✅ <b>Кэш успешно обновлён!</b>",
        f"Всего карточек: <b>{total_cards_text} шт.</b>",
        f"Готовых полных сетов: <b>{total_sets} шт.</b>",
    ]
    for g_name, u_cnt, s_cnt in details:
        lines.append(
            f"• <b>{_safe_html_text(g_name, limit=120)}</b> "
            f"({u_cnt} карт): <code>{s_cnt} сет.</code>"
        )
    text = _bound_telegram_lines(
        lines, limit=3500, marker="… Список игр сокращён по ограничению размера сообщения."
    )
    bot.send_message(message.chat.id, text, parse_mode="HTML")

MAX_STOCK_STATUS_CHARS = 3500


def _render_stock_status_lines(lines):
    """Keep the read-only stock summary safely below Telegram's message limit."""
    text = "\n".join(lines)
    if len(text) > MAX_STOCK_STATUS_CHARS:
        return (
            "⚠️ Сводка склада заблокирована: подробный список превышает безопасный размер сообщения. "
            "Склад, коды, цены и пороги не изменялись."
        )
    return text


@bot.message_handler(func=lambda m: m.text == "📊 Остатки в кэше")
def handle_show_cache(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    cache_data = load_json(CACHE_FILE, {})
    catalog_lines = []
    try:
        products = load_catalog(PRODUCTS_FILE)
        thresholds_config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
        for product in products[:20]:
            thresholds = stock_thresholds_from_config(thresholds_config, product.product_id)
            threshold_text = (
                f"; min/target/max {thresholds.minimum_quantity}/{thresholds.target_quantity}/{thresholds.maximum_quantity}"
                if thresholds is not None else "; пороги не настроены"
            )
            low_stock_warning = (
                " ⚠️ <b>ДОСТИГНУТ МИНИМАЛЬНЫЙ ПОРОГ ИЛИ НИЖЕ</b> (пополнение не выполнялось)"
                if thresholds is not None and product.quantity <= thresholds.minimum_quantity
                else ""
            )
            catalog_lines.append(
                f"• Каталог <b>{_safe_html_text(product.name)}</b> "
                f"<code>{_safe_html_text(product.product_id)}</code>: "
                f"локальное количество {product.quantity}{threshold_text}{low_stock_warning}"
            )
        if len(products) > 20:
            catalog_lines.append(f"… и ещё {len(products) - 20} товаров каталога")
    except (OSError, TypeError, ValueError):
        catalog_lines = ["⚠️ Универсальный каталог заблокирован: файл или пороги повреждены."]

    if not cache_data:
        try:
            ledger = load_funpay_orders()
            reserved_sets = count_reserved_sets(ledger)
            sold_sets = count_sold_sets(ledger)
        except (AttributeError, TypeError, ValueError):
            lines = [
                "⚠️ Кэш Steam еще не создан.",
                "⚠️ Сводка учёта FunPay заблокирована: журнал заказов недоступен или повреждён.",
                "",
                "📚 <b>Универсальный каталог</b>",
            ]
            lines.extend(catalog_lines or ["Каталог пуст."])
            bot.send_message(message.chat.id, _render_stock_status_lines(lines), parse_mode="HTML")
            return
        lines = [
            "⚠️ Кэш Steam еще не создан.",
            f"⏳ Зарезервировано для FunPay: <b>{reserved_sets} сетов</b>",
            f"✅ Завершено заказов FunPay: <b>{sold_sets} сетов</b> (исторически)",
            "",
            "📚 <b>Универсальный каталог</b>",
        ]
        lines.extend(catalog_lines or ["Каталог пуст."])
        bot.send_message(message.chat.id, _render_stock_status_lines(lines), parse_mode="HTML")
        return
    try:
        if not isinstance(cache_data, dict) or not isinstance(cache_data.get("games"), dict):
            raise ValueError("invalid Steam cache shape")
        # Reservation filtering fails closed to an empty projection on malformed
        # cache data; validate the source first so status cannot report false zero.
        count_available_sets(cache_data)
        ledger = load_funpay_orders()
        reserved_sets = count_reserved_sets(ledger)
        sold_sets = count_sold_sets(ledger)
        cache_data = apply_reserved_assets_to_cache(
            cache_data,
            orders=ledger.get("orders", {}),
            consumed_asset_ids=ledger.get("consumed_asset_ids", []),
        )
        total_sets, details = count_available_sets(cache_data)
        freshness_error = inventory_cache_freshness_error(cache_data)
    except (AttributeError, TypeError, ValueError):
        lines = [
            "⚠️ <b>Кэш Steam заблокирован</b> или журнал FunPay повреждён: складские данные неполны.",
            "Изменения склада, кодов и выдача не выполнялись.",
            "",
            "📚 <b>Универсальный каталог</b>",
        ]
        lines.extend(catalog_lines or ["Каталог пуст."])
        bot.send_message(message.chat.id, _render_stock_status_lines(lines), parse_mode="HTML")
        return

    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    vouchers = db.get("vouchers") if isinstance(db, dict) else None
    if not isinstance(vouchers, dict) or any(not isinstance(value, dict) for value in vouchers.values()):
        lines = [
            "⚠️ <b>Журнал кодов заблокирован</b>: структура повреждена или неполна.",
            "Свободные коды не рассчитаны; изменения склада, кодов и выдача не выполнялись.",
            "",
            "📚 <b>Универсальный каталог</b>",
        ]
        lines.extend(catalog_lines or ["Каталог пуст."])
        bot.send_message(message.chat.id, _render_stock_status_lines(lines), parse_mode="HTML")
        return
    fp_1 = sum(1 for v in vouchers.values() if v.get("platform", "funpay") == "funpay" and v.get("sets") == 1 and not v.get("used") and not v.get("sent_to_fp"))
    fp_5 = sum(1 for v in vouchers.values() if v.get("platform", "funpay") == "funpay" and v.get("sets") == 5 and not v.get("used") and not v.get("sent_to_fp"))
    pl_1 = sum(1 for v in vouchers.values() if v.get("platform") == "playerok" and v.get("sets") == 1 and not v.get("used"))
    pl_5 = sum(1 for v in vouchers.values() if v.get("platform") == "playerok" and v.get("sets") == 5 and not v.get("used"))

    lines = [
        "📊 <b>Сводка склада и пулов кодов</b>",
        f"📦 Доступно полных сетов Steam: <b>{total_sets} шт.</b>",
        (
            f"⚠️ Свежесть Steam-кэша не подтверждена: {html.escape(freshness_error)}"
            if freshness_error else "✅ Свежесть Steam-кэша подтверждена."
        ),
        f"⏳ Зарезервировано для FunPay: <b>{reserved_sets} сетов</b>",
        f"✅ Завершено заказов FunPay: <b>{sold_sets} сетов</b> (исторически)",
        f"🟢 Свободных кодов <b>FunPay</b>: <code>{fp_1} шт.</code> (по 1 сету) | <code>{fp_5} шт.</code> (по 5 сетов)",
        f"🔵 Свободных кодов <b>Playerok</b>: <code>{pl_1} шт.</code> (по 1 сету) | <code>{pl_5} шт.</code> (по 5 сетов)"
    ]
    for g_name, u_cnt, s_cnt in details:
        lines.append(f"• <b>{_safe_html_text(g_name, limit=120)}</b> ({u_cnt} карт): <code>{s_cnt} сет.</code>")
    lines.extend(["", "📚 <b>Универсальный каталог</b>"])
    lines.extend(catalog_lines or ["Каталог пуст."])
    lines.append("ℹ️ Read-only: склад, коды, цены и пороги не изменялись.")
    bot.send_message(message.chat.id, _render_stock_status_lines(lines), parse_mode="HTML")


@bot.message_handler(commands=["stock_status"])
def stock_status_cmd(message):
    """Показать read-only сводку склада и пулов кодов из локальных данных."""
    handle_show_cache(message)


@bot.message_handler(func=lambda m: m.text in [
    "🟢 Коды FunPay (1 сет)", "🟢 Коды FunPay (5 сетов)",
    "🔵 Коды Playerok (1 сет)", "🔵 Коды Playerok (5 сетов)"
])
@_store_operation_gate.operation()
def gen_codes_formatted(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if message.chat.id != db["admin_id"]:
        return

    is_playerok = "Playerok" in message.text
    platform_tag = "playerok" if is_playerok else "funpay"
    sets_count = 1 if "1 сет" in message.text else 5
    count_to_gen = 5 if is_playerok else 10

    def generate_codes():
        lines = []
        for _ in range(count_to_gen):
            code = f"SET{sets_count}-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
            db["vouchers"][code] = {
                "sets": sets_count,
                "used": False,
                "platform": platform_tag,
                "sent_to_fp": False,
                "created_at": int(time.time())
            }
            if is_playerok:
                lines.append(
                    f"Ваш пин-код ({sets_count} полн. сет): {code} | Для мгновенного получения карточек (24/7) введите этот код и вашу трейд-ссылку в нашем боте автовыдачи (поиск в TG: @{BOT_USERNAME}), либо просто напишите вашу трейд-ссылку сюда в чат заказа!"
                )
            else:
                lines.append(f"{code}")
        return lines

    if is_playerok:
        # Keep Playerok generation on its existing isolated path.
        ready_lines = generate_codes()
        save_json(DB_FILE, db)
    else:
        with delivery_lock:
            db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
            if message.chat.id != db.get("admin_id"):
                return
            ready_lines = generate_codes()
            save_json(DB_FILE, db)

    if is_playerok:
        out_block = "\n".join(ready_lines)
        bot.send_message(
            message.chat.id,
            f"🔵 **Сгенерировано 5 изолированных кодов для Playerok ({sets_count} сет.):**\n"
            f"_(Автоответчик FunPay их НЕ трогает! Копируй по 1 строчке в объявление на Playerok)_\n\n"
            f"```text\n{out_block}\n```",
            parse_mode="Markdown"
        )
    else:
        codes_list = "\n".join(ready_lines)
        bot.send_message(
            message.chat.id,
            f"🟢 **Добавлено 10 кодов по {sets_count} сет(ов) в изолированный пул FunPay!**\n\n"
            f"Список кодов:\n`{codes_list}`",
            parse_mode="Markdown"
        )

def _handle_steam_password_input(message, text):
    if text == "/cancel":
        pending_steam_password_admin.discard(message.chat.id)
        bot.send_message(message.chat.id, "Авторизация отменена.", reply_markup=build_admin_keyboard())
        return

    pending_steam_password_admin.discard(message.chat.id)
    try:
        bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        logging.info("Could not delete Steam password message from Telegram chat.")
        bot.send_message(
            message.chat.id,
            "❌ Не удалось удалить сообщение с паролем Steam. Пароль не проверялся; повтори вход в личном чате после проверки возможности удаления.",
            reply_markup=build_admin_keyboard(),
        )
        return

    status_msg = bot.send_message(message.chat.id, "⏳ Проверяю пароль и подтверждение Steam Guard. Сообщение с паролем удалено.")
    password_once = text
    try:
        session_value, auth_error = get_steam_session(force_new=True, password_override=password_once)
    finally:
        password_once = ""
    try:
        bot.delete_message(message.chat.id, status_msg.message_id)
    except Exception:
        pass
    if session_value:
        bot.send_message(message.chat.id, "✅ Steam авторизован. Сессия сохранена локально; при обычном перезапуске пароль повторно вводить не потребуется.", reply_markup=build_admin_keyboard())
    else:
        bot.send_message(message.chat.id, "❌ " + (auth_error or "Авторизация не завершена.") + "\nПодтверди запрос в Steam Guard, если он появился, затем попробуй снова.", reply_markup=build_admin_keyboard())


@bot.message_handler(func=lambda m: True)
def handle_all_messages(message):
    global restart_requested
    text = (message.text or "").strip()
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not isinstance(db, dict):
        return

    # Catalog wizard is local-only: it never calls suppliers, payment, Steam, or delivery.
    is_admin_private = (message.chat and message.chat.type == "private"
        and message.chat.id == db.get("admin_id") and message.from_user
        and message.from_user.id == db.get("admin_id"))
    if is_admin_private and message.chat.id in catalog_wizard_drafts:
        if text == "/cancel":
            catalog_wizard_drafts.pop(message.chat.id, None)
            bot.send_message(message.chat.id, "Добавление товара отменено.", reply_markup=build_admin_keyboard())
            return
        if text.startswith("/"):
            bot.send_message(message.chat.id, "Сейчас ожидается значение поля или /cancel.")
            return
        draft = catalog_wizard_drafts[message.chat.id]
        product = None
        try:
            prompt, product = draft.advance(text)
            if product is None:
                bot.send_message(message.chat.id, prompt)
            else:
                with _store_operation_gate.operation(), catalog_lock:
                    products = load_catalog(PRODUCTS_FILE)
                    save_catalog(PRODUCTS_FILE, upsert_product(products, product))
                    audit_ok = _append_catalog_audit("add", product.product_id, message.from_user.id, {"source": "wizard"})
                catalog_wizard_drafts.pop(message.chat.id, None)
                warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
                bot.send_message(message.chat.id, f"✅ Товар <code>{_safe_html_text(product.product_id)}</code> добавлен в локальный каталог. Покупка, импорт, оплата и выдача не выполнялись.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
        except OSError as exc:
            if product is not None:
                catalog_wizard_drafts.pop(message.chat.id, None)
            logging.warning("Catalog wizard persistence failed (%s)", type(exc).__name__)
            bot.send_message(
                message.chat.id,
                "⚠️ Не удалось сохранить локальный каталог. Товар не подтверждён; черновик сброшен. "
                "Проверь доступ к файлу и начни мастер заново.",
            )
        except (ValueError, ArithmeticError):
            if product is not None:
                catalog_wizard_drafts.pop(message.chat.id, None)
                bot.send_message(
                    message.chat.id,
                    "⚠️ Товар не добавлен: проверь ID и целостность каталога. "
                    "Черновик сброшен; запусти мастер заново.",
                )
            else:
                bot.send_message(message.chat.id, "⚠️ Значение не принято. Исправь его и отправь снова; этап не изменён.")
        return

    # Admin-only Steam login flow. Passwords are never intentionally persisted or logged.
    if message.chat.id == db.get("admin_id") and message.from_user and message.from_user.id == db.get("admin_id") and message.chat.type == "private":
        if message.chat.id in pending_steam_password_admin:
            _handle_steam_password_input(message, text)
            return
        if text == "🔐 Авторизация Steam":
            sess = load_json(SESSION_FILE, {})
            valid = bool(sess.get("steamLoginSecure") and _steam_session_cookie_is_valid(sess.get("steamLoginSecure")))
            markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
            markup.add("🔑 Войти в Steam", "📡 Статус Steam")
            markup.add("⬅️ Назад")
            bot.send_message(message.chat.id, "🔐 <b>Авторизация Steam</b>\nСессия: " + ("действует по локальному таймеру" if valid else "нет действующей локальной сессии") + "\nПароль запрашивается только по команде входа. Не отправляй пароль в группы; бот попробует удалить сообщение сразу после получения. Удаление не гарантировано.", reply_markup=markup, parse_mode="HTML")
            return
        if text == "👤 Steam-аккаунты":
            steam_accounts_cmd(message)
            return
        if text == "📡 Статус Steam":
            sess = load_json(SESSION_FILE, {})
            valid = bool(sess.get("steamLoginSecure") and _steam_session_cookie_is_valid(sess.get("steamLoginSecure")))
            asf_ok, _ = проверить_доступность_asf()
            bot.send_message(message.chat.id, "Steam-сессия: " + ("подтверждена сервером" if valid else "отсутствует или устарела") + "\nЛогин задан: " + ("да" if STEAM_LOGIN else "нет") + "\nASF: " + ("доступен" if asf_ok else "не отвечает/не запущен"), reply_markup=build_admin_keyboard())
            return
        if text == "🔑 Войти в Steam":
            pending_steam_password_admin.add(message.chat.id)
            bot.send_message(message.chat.id, "Отправь пароль Steam следующим сообщением в личный чат. Бот не запишет его в файл или лог и попробует удалить сообщение сразу. Если передумал — отправь /cancel. Учти: сообщение проходит через Telegram, поэтому локальная консоль безопаснее.")
            return

    # Admin navigation is handled here so all existing actions can reuse
    # build_admin_keyboard() and return to the currently open submenu. Require
    # both identities and a private chat before dispatching admin actions.
    if (
        message.chat
        and message.chat.type == "private"
        and message.chat.id == db.get("admin_id")
        and message.from_user
        and message.from_user.id == db.get("admin_id")
    ):
        if text == "🧠 ИИ-консультант":
            ai_consultant_cmd(message)
            return
        if text == "❓ Помощь":
            admin_help_cmd(message)
            return
        if text == "📚 Каталог":
            catalog_cmd(message)
            return
        if text == "📝 Добавить товар":
            catalog_wizard_cmd(message)
            return
        if text == "🧾 Журнал каталога":
            catalog_audit_cmd(message)
            return
        if text == "📏 Пороги склада":
            stock_thresholds_cmd(message)
            return
        if text == "🔁 Предпросмотр пополнения":
            replenishment_preview_cmd(message)
            return
        if text == "📈 Анализ спроса":
            demand_preview_cmd(message)
            return
        if text == "💰 Предпросмотр цен":
            pricing_preview_cmd(message)
            return
        if text == "💹 Сценарий цены":
            pricing_scenario_cmd(message)
            return
        section_buttons = {
            "📦 Склад и коды": "stock",
            "📦 Склад": "stock",
            "🛒 Заказы": "orders",
            "🟢 FunPay": "funpay",
            "🔵 Playerok": "playerok",
            "📈 Продажи и аналитика": "sales",
            "📊 Аналитика": "sales",
            "🧰 Инструменты": "tools",
            "⚙️ Настройки": "settings",
        }
        if text in section_buttons:
            admin_menu_state[message.chat.id] = section_buttons[text]
            section_titles = {
                "stock": "📦 <b>СКЛАД И ЗАКАЗЫ</b>\nПроверка кэша, остатков и заказов без лишних действий.",
                "orders": "🛒 <b>ЗАКАЗЫ</b>\nВыбери площадку для просмотра заказов и состояния выдачи.",
                "funpay": "🟢 <b>FUNPAY</b>\nСводка заказов, диагностика и безопасное управление выдачей.",
                "playerok": "🔵 <b>PLAYEROK</b>\nМониторинг сделок и состояние интеграции.",
                "sales": "📈 <b>ПРОДАЖИ И АНАЛИТИКА</b>\nПродажи, склад, рынок и финансовые предпросмотры.",
                "tools": "🧰 <b>ИНСТРУМЕНТЫ</b>\nКаталог, поставщики, прогнозы и безопасные предпросмотры.",
                "settings": "⚙️ <b>НАСТРОЙКИ И СИСТЕМА</b>\nSteam, ASF, автозапуск, watchdog и обновления.",
            }
            bot.send_message(
                message.chat.id,
                section_titles[section_buttons[text]],
                reply_markup=build_admin_keyboard(),
                parse_mode="HTML",
            )
            return
        if text in {ADMIN_BACK_MENU, ADMIN_MAIN_MENU}:
            admin_menu_state[message.chat.id] = "main"
            bot.send_message(message.chat.id, "Главное меню:", reply_markup=build_admin_keyboard())
            return
        if text in {"📋 Последние заказы FunPay", "📋 Заказы FunPay"}:
            funpay_orders_cmd(message)
            return
        if text in {"📋 Последние сделки Playerok", "📋 Сделки Playerok"}:
            bot.send_message(message.chat.id, build_playerok_dashboard_text(show_orders=True), reply_markup=build_playerok_dashboard_markup(), parse_mode="HTML")
            return
        if text == "🔄 Проверить соединение FunPay":
            bot.send_message(message.chat.id, "Статус подключения отображается в сводке FunPay. Обновление состояния выполняется фоновым монитором.", reply_markup=build_admin_keyboard())
            return
        if text == "🔎 Проверить обновления":
            begin_bot_update_check(message.chat.id)
            return
        if text == "🔁 Перезапустить бота":
            bot.send_message(message.chat.id, "♻️ Перезапускаю Telegram-бота. Windows запустит его снова.")
            restart_requested = True
            threading.Thread(target=lambda: (time.sleep(1), bot.stop_polling()), daemon=True).start()
            return
        if text == "🛑 Автоматизация":
            automation_status_cmd(message)
            return
        if text == "📦 Сравнить поставщиков":
            supplier_compare_cmd(message)
            return
        if text == "📦 Каталог поставщика":
            supplier_catalog_cmd(message)
            return
        if text == "🛒 Предпросмотр закупки":
            purchase_preview_cmd(message)
            return
        if text == "🧩 Модули":
            plugins_cmd(message)
            return
        if text == "📊 Рынок":
            market_preview_cmd(message)
            return
        if text == "💼 Финансы":
            financial_preview_cmd(message)
            return
        if text == "🛡 Статус watchdog":
            watchdog_status_cmd(message)
            return
        if text == "🔎 Проверить Steam-предложения":
            steam_offers_status_cmd(message)
            return
        if text == "🔄 Состояние системы":
            status_cmd(message)
            return
        if text == "🔄 Проверить состояние бота":
            cfg = load_json(FP_CONFIG_FILE, {})
            playerok_configured = playerok_настроен()
            steam_session = load_json(SESSION_FILE, {})
            steam_session_valid = bool(
                steam_session.get("steamLoginSecure")
                and _steam_session_cookie_is_valid(steam_session.get("steamLoginSecure"))
            )
            try:
                cache_age = time.time() - os.path.getmtime(CACHE_FILE)
                cache_status = f"обновлён {int(cache_age // 60)} мин. назад"
            except OSError:
                cache_status = "файл отсутствует"
            if steam_session_valid:
                steam_status = "подтверждена сервером"
            elif steam_session.get("steamLoginSecure"):
                steam_status = "отсутствует или отозвана; нужна повторная авторизация"
            else:
                steam_status = "не найдена; нужна авторизация"
            installed_revision = get_installed_revision()
            revision_text = installed_revision[:12] if installed_revision else "не определена"
            playerok_state = _get_playerok_monitor_status()
            status_snapshot = _collect_store_status_snapshot(
                steam_session_valid=steam_session_valid,
                playerok_state=playerok_state,
            )
            queue_status = "не подключена"
            if status_snapshot.сводка_очереди is not None:
                counts = status_snapshot.сводка_очереди
                queue_status = (
                    f"готово {counts.готово}, отложено {counts.отложено}, "
                    f"обрабатывается {counts.обрабатывается}, ручная проверка {counts.ручная_проверка}"
                    f", завершено {counts.завершено}"
                )
            elif status_snapshot.ошибки:
                queue_status = "счётчики недоступны"
            diagnostics = (
                "🔎 <b>Диагностика</b>\n"
                f"Общий статус: <code>{html.escape(status_snapshot.состояние.value)}</code>\n"
                f"Версия программы: <code>{html.escape(revision_text)}</code>\n"
                f"Steam: {steam_status}; "
                f"логин {'задан' if STEAM_LOGIN else 'не задан'}, ID {'задан' if STEAM_ID else 'не задан'}\n"
                f"Кэш склада: {cache_status}\n"
                f"FunPay: {'онлайн' if fp_state.get('online') else 'не подтверждён'}; "
                f"{'ключ настроен' if str(cfg.get('golden_key', '')).strip() else 'ключ не задан'}\n"
                f"Playerok: {'токен задан' if playerok_configured else 'не настроен'}; {подпись_состояния_playerok(playerok_state)}\n"
                f"Очередь ядра Playerok: {queue_status}\n"
                f"Очередь ядра FunPay: {_format_funpay_queue_status(status_snapshot)}\n"
                f"{_format_queue_leases_status(status_snapshot)}\n"
                f"{_format_local_infrastructure_status(status_snapshot)}\n"
                f"Автозапуск Windows: {'включён' if is_autostart_enabled() else 'выключен'}\n"
                f"Автоподнятие лотов: {fp_state.get('last_raise', 'Нет данных')}\n"
                f"Приём Steam trade-ссылок в чате FunPay: {'включён' if cfg.get('allow_chat_trade_url', True) is True else 'выключен'}\n"
                f"Автовыдача FunPay: {'включена настройкой' if cfg.get('auto_delivery_funpay', False) is True else 'выключена настройкой'}; фактическая выдача может быть ограничена защитой модерации.\n"
                "Автовыдача Playerok: выключена."
            )
            bot.send_message(message.chat.id, diagnostics, reply_markup=build_admin_keyboard(), parse_mode="HTML")
            return

    # Route admin actions only from the private chat of the configured admin.
    admin_private = bool(
        message.chat
        and message.chat.type == "private"
        and message.chat.id == db.get("admin_id")
        and message.from_user
        and message.from_user.id == db.get("admin_id")
    )

    # Route the dashboard action explicitly before general customer processing.
    if text == "🛍 Каталог":
        storefront_cmd(message)
        return

    if text == "📋 Панель FunPay — сводка" and admin_private:
        show_funpay_dashboard(message)
        return

    if text in {"📈 Продажи и склад", "/sales"} and admin_private:
        bot.send_message(
            message.chat.id,
            build_sales_analytics_text(),
            reply_markup=build_admin_keyboard(),
            parse_mode="Markdown",
        )
        return

    if text in {"🔵 Playerok — панель", "/playerok_status"} and admin_private:
        bot.send_message(
            message.chat.id,
            build_playerok_dashboard_text(),
            reply_markup=build_playerok_dashboard_markup(),
            parse_mode="HTML",
        )
        return

    if text == "/playerok_orders" and admin_private:
        bot.send_message(
            message.chat.id,
            build_playerok_dashboard_text(show_orders=True),
            reply_markup=build_playerok_dashboard_markup(),
            parse_mode="HTML",
        )
        return

    # 1. Ответ админа в чат FunPay
    if admin_private:
        if text == "/cancel":
            active_reply_target.pop(message.chat.id, None)
            bot.send_message(message.chat.id, "❎ Режим ответа отменен.")
            return

        target_node = None
        if message.reply_to_message and message.reply_to_message.text:
            m_node = re.search(r'#node(\d+)', message.reply_to_message.text)
            if m_node:
                target_node = m_node.group(1)
        elif message.chat.id in active_reply_target:
            # The admin explicitly entered reply mode; send the next text verbatim,
            # including codes or URLs that would otherwise be mistaken for customer input.
            target_node = active_reply_target[message.chat.id]

        if target_node:
            bot.send_message(message.chat.id, f"⏳ Отправляю ответ в чат FunPay #node{target_node}...")
            ok, res_msg = send_funpay_chat_message(target_node, text)
            if ok:
                active_reply_target.pop(message.chat.id, None)
                bot.send_message(message.chat.id, f"✅ Ответ отправлен на FunPay в чат #node{target_node}.")
            else:
                safe_error = redact_text(str(res_msg))[:500]
                bot.send_message(message.chat.id, f"❌ Не удалось отправить: {safe_error}\nРежим ответа оставлен включенным; можно повторить сообщение или отправить /cancel.")
            return

    # 2. Поиск пин-кода, трейд-ссылки ИЛИ ошибочной ссылки на профиль
    code_match = re.search(r'\b(SET\d+-[A-Z0-9]{6})\b', text.upper())
    url_match = re.search(r'(https?://steamcommunity\.com/tradeoffer/new/\?[^\s]+)', text)
    profile_url_match = re.search(r'https?://steamcommunity\.com/(?:profiles|id)/[^\s]+', text)

    code = code_match.group(1) if code_match else None
    trade_url = url_match.group(1).replace("&amp;", "&") if url_match else None
    is_profile_link = bool(profile_url_match and not trade_url)

    if text == "/cancel":
        pending_code = pending_customer_codes.pop(message.chat.id, None)
        if pending_code:
            bot.send_message(message.chat.id, "❎ Сохраненный пин-код удален. Начните заново, отправив новый код.")
        else:
            bot.send_message(message.chat.id, "Сейчас нет сохраненного пин-кода для отмены.")
        return

    # Если покупатель отправил код и трейд-ссылку отдельными сообщениями,
    # подставляем сохраненный код к следующей ссылке.
    if not code and (trade_url or is_profile_link):
        code = pending_customer_codes.get(message.chat.id)

    # Случай А: Прислали и пин-код, и настоящую трейд-ссылку
    if code and trade_url:
        if code not in db["vouchers"] or db["vouchers"][code]["used"]:
            bot.send_message(message.chat.id, "❌ Этот пин-код не найден или уже был активирован ранее!")
            return
        execute_delivery(message.chat.id, code, trade_url, db)
        return

    # Случай Б: Прислали пин-код (или пин-код + ошибочную ссылку на профиль)
    if code and not trade_url:
        if code not in db["vouchers"] or db["vouchers"][code]["used"]:
            bot.send_message(message.chat.id, "❌ Этот пин-код не найден или уже был активирован ранее!")
            return
        pending_customer_codes[message.chat.id] = code
        sets_cnt = db["vouchers"][code]["sets"]
        if is_profile_link:
            bot.send_message(
                message.chat.id,
                f"✅ **Пин-код `{code}` ({sets_cnt} сет.) сохранен!**\n\n"
                f"⚠️ **ОШИБКА ССЫЛКИ:** Вы прислали ссылку на ваш **ПРОФИЛЬ** Steam (`/profiles/...`), а по ней отправить карточки невозможно!\n\n"
                f"👉 Пожалуйста, нажмите кнопку ниже, скопируйте вашу **Трейд-ссылку** (в ней должны быть слова `tradeoffer/new/?partner=...&token=...`) и отправьте её сюда:",
                reply_markup=get_tradeurl_help_markup(),
                parse_mode="Markdown"
            )
        else:
            bot.send_message(
                message.chat.id,
                f"✅ **Пин-код `{code}` на {sets_cnt} полных сет(ов) принят!**\n\n"
                f"👉 **Теперь отправьте вашу трейд-ссылку Steam** (вида `https://steamcommunity.com/tradeoffer/new/?partner=...&token=...`), и я мгновенно отправлю вам карточки!",
                reply_markup=get_tradeurl_help_markup(),
                parse_mode="Markdown"
            )
def acquire_python_instance_mutex():
    from runtime.process_guards import acquire_polling_instance

    return acquire_polling_instance(BASE_DIR)


def acquire_deployment_guard(timeout_ms=180000):
    """Serialize bot runtime against the updater's file replacement window."""
    if os.name != "nt":
        from runtime.process_guards import acquire_posix_file_lock
        lock = acquire_posix_file_lock("deployment", BASE_DIR, timeout_ms=timeout_ms)
        if lock is None:
            raise TimeoutError("updater deployment guard remained busy")
        return lock

    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    create_mutex.restype = ctypes.c_void_p
    wait = kernel32.WaitForSingleObject
    wait.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    wait.restype = ctypes.c_uint32
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_bool

    ctypes.set_last_error(0)
    handle = create_mutex(None, False, "Local\\CardBotDeploymentGuard")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    result = wait(handle, timeout_ms)
    if result in (0x00000000, 0x00000080):  # WAIT_OBJECT_0 / WAIT_ABANDONED
        return handle
    close_handle(handle)
    if result == 0x00000102:  # WAIT_TIMEOUT
        raise TimeoutError("updater deployment guard remained busy")
    raise ctypes.WinError(ctypes.get_last_error())


def _update_recovery_marker_blocks_startup():
    try:
        os.lstat(UPDATE_RECOVERY_MARKER)
    except FileNotFoundError:
        return False
    except OSError:
        logging.exception("Не удалось проверить маркер восстановления обновления; запуск заблокирован.")
        return True
    return True


def _start_store_backup_service():
    """Запускать копирование только после явной настройки владельцем."""
    output = os.getenv("SCM_LIVE_BACKUP_DIRECTORY", "").strip()
    proof = os.getenv("SCM_LIVE_BACKUP_RECOVERY_PROOF", "").strip()
    if not output and not proof:
        return None
    if not output or not proof:
        logging.error("Для копирования нужны каталог архива и подтверждение ключа восстановления.")
        return None
    source = os.getenv("SCM_LIVE_BACKUP_CREDENTIAL", "").strip() or ("windows" if os.name == "nt" else "")
    if not ((source == "windows" and os.name == "nt") or (source == "systemd" and sys.platform == "linux")):
        logging.error("Источник ключа копирования не поддерживается на этой системе.")
        return None
    try:
        from runtime.store_backup_service import StoreBackupService
        service = StoreBackupService(
            data_dir=Path(DATA_DIR), project_dir=Path(BASE_DIR), output_dir=Path(output),
            proof_file=Path(proof), gate=_store_operation_gate, credential_source=source,
        )
        service.validate_paths()
    except (OSError, ValueError):
        logging.error("Автоматическое копирование не запущено: проверьте пути проекта, данных и подтверждения ключа.")
        return None
    stop = threading.Event()
    thread = threading.Thread(target=service.run, args=(stop,), name="store-backup", daemon=True)
    thread.start()
    return stop, thread


def run_bot():
    """Start the singleton polling process; importing bot.py remains side-effect free."""
    global _instance_mutex, _store_data_lock
    if _update_recovery_marker_blocks_startup():
        logging.error("Маркер восстановления обновления присутствует; автоматический запуск бота заблокирован.")
        raise SystemExit(24)
    _instance_mutex = acquire_python_instance_mutex()
    if _instance_mutex is None:
        logging.error("Повторный запуск пропущен: уже работает другой экземпляр Telegram-бота.")
        raise SystemExit(23)
    deployment_mutex = None
    dashboard_server = None
    dashboard_thread = None
    store_backup_worker = None
    try:
        try:
            deployment_mutex = acquire_deployment_guard()
        except (OSError, TimeoutError) as exc:
            logging.error("Не удалось получить deployment guard (%s); запуск заблокирован.", type(exc).__name__)
            raise SystemExit(25)
        # An updater may have created the recovery marker while this process
        # waited for the deployment guard. Recheck before any services start.
        if _update_recovery_marker_blocks_startup():
            logging.error("Маркер восстановления обновления появился во время ожидания; запуск заблокирован.")
            raise SystemExit(24)
        try:
            _store_data_lock = acquire_store_data_lock(DATA_DIR)
        except OSError as exc:
            logging.error("Не удалось заблокировать каталог магазина (%s).", type(exc).__name__)
            raise SystemExit(26)
        if _store_data_lock is None:
            logging.error("Каталог магазина занят другим процессом.")
            raise SystemExit(26)
        # Keep the handle until process exit, including while daemon workers shut down.
        _configure_runtime_logging()
        validate_required_handlers(bot.message_handlers)
        _recover_trading_core_before_workers()
        HeartbeatService(
            HEARTBEAT_FILE,
            get_installed_revision,
            logger=logging.getLogger(__name__),
            operation=_store_operation_gate.operation,
        ).start()
        threading.Thread(target=funpay_background_worker, daemon=True).start()
        start_funpay_core_inbox_worker()
        start_playerok_core_inbox_worker()
        start_playerok_monitor()
        start_supplier_health_monitor()
        store_backup_worker = _start_store_backup_service()
        try:
            from web_dashboard import запустить_если_включена, запустить_в_потоке

            from services.gengine_snapshot_library import GEngineSnapshotLibrary
            from services.gengine_sources import GEngineSources
            from services.littlefox_snapshots import LittleFoxSnapshotLibrary, LittleFoxSources
            gengine_sources = GEngineSources(GEngineSnapshotLibrary(BASE_DIR), BASE_DIR)
            littlefox_sources = LittleFoxSources(LittleFoxSnapshotLibrary(BASE_DIR), BASE_DIR)
            supplier_sources = ConfiguredSupplierCatalogs(gengine_sources, littlefox_sources)
            mapping_store = SupplierMappingStore(BASE_DIR, supplier_sources.names,
                lambda: load_supplier_candidates(SUPPLIER_CANDIDATES_FILE))
            dashboard_server = запустить_если_включена(
                _collect_store_status_snapshot,
                поставщик_манифестов=lambda: load_plugin_manifests(PLUGINS_FILE),
                поставщик_установленных_модулей=lambda: прочитать_состояние_модулей(
                    PLUGIN_MANAGER_DB_FILE
                ),
                поставщик_сравнения=lambda: build_supplier_comparison(
                    load_supplier_candidates(SUPPLIER_CANDIDATES_FILE)
                ),
                поставщик_отчёта_поставщиков=lambda quantity: supplier_comparison_report(
                    load_supplier_candidates(SUPPLIER_CANDIDATES_FILE), quantity
                ),
                поставщик_каталогового_отчёта=lambda quantity: catalog_supplier_report(
                    mapping_store.effective(lambda: load_supplier_candidates(SUPPLIER_CANDIDATES_FILE)), supplier_sources.read, quantity
                ),
                хранилище_сопоставлений=mapping_store,
                библиотека_gengine=gengine_sources.library,
                хранилище_источников_gengine=gengine_sources,
                библиотека_littlefox=littlefox_sources.library,
                хранилище_источников_littlefox=littlefox_sources,
                хранилище_аттестаций_funpay=FunPayReviewedBindings(BASE_DIR),
                хранилище_подтверждений_playerok=PlayerokReviewedQuantities(BASE_DIR),
                поставщик_повтора_playerok=_повторить_сверку_playerok,
                поставщик_проверки_аттестации_funpay=поставщик_проверки_аттестации_funpay(
                    BASE_DIR, FunPayReviewedBindings(BASE_DIR)),
                поставщик_заказов=lambda лимит, площадка, состояние, заказ_id=None: прочитать_заказы_панели(
                    TRADING_CORE_DB_FILE,
                    FP_ORDERS_FILE,
                    PLAYEROK_ORDERS_FILE,
                    лимит=лимит,
                    площадка=площадка,
                    состояние=состояние,
                    заказ_id=заказ_id,
                ),
                поставщик_сводки_заказов=lambda: прочитать_сводку_заказов(TRADING_CORE_DB_FILE),
                поставщик_событий_проверки=lambda source, before: прочитать_события_на_проверке(TRADING_CORE_DB_FILE, source, before),
                поставщик_событий_очереди=lambda source, before, state: прочитать_события_очереди(TRADING_CORE_DB_FILE, source, before, state),
                поставщик_истории_заказа=lambda площадка, заказ_id, лимит: прочитать_историю_заказа(
                    TRADING_CORE_DB_FILE, площадка, заказ_id, лимит=лимит,
                ),
                поставщик_каталога=lambda: load_catalog(PRODUCTS_FILE, missing_ok=False),
                поставщик_остатков_склада=lambda лимит: прочитать_остатки_склада(
                    TRADING_CORE_DB_FILE, лимит=лимит,
                ),
                поставщик_действий_ядра=lambda лимит: прочитать_последние_действия_ядра(TRADING_CORE_DB_FILE, лимит=лимит),
                поставщик_истории_склада=lambda лимит: прочитать_историю_операций_склада(
                    TRADING_CORE_DB_FILE, лимит=лимит,
                ),
                поставщик_финансовых_записей=lambda: load_financial_records(FINANCIAL_RECORDS_FILE),
                поставщик_расходов_магазина=lambda: load_financial_expenses(Path(DATA_DIR) / "financial_expenses.json"),
                поставщик_рынка=lambda лимит: build_market_dashboard_snapshot(
                    load_catalog(PRODUCTS_FILE), MARKET_HISTORY_FILE, limit=лимит
                ),
                поставщик_сравнения_цен=lambda лимит, режим, маржа, комиссии, поставщик, предел: build_platform_pricing_preview(
                    load_catalog(PRODUCTS_FILE), MARKET_HISTORY_FILE, mode=режим, margin=маржа,
                    sale_fees=комиссии, supplier_fee=поставщик, max_change_percent=предел, limit=лимит,
                ),
                поставщик_предпросмотра_цен=lambda лимит, режим, маржа, комиссия_продажи, комиссия_поставщика, предел_изменения: build_pricing_dashboard_snapshot(
                    load_catalog(PRODUCTS_FILE),
                    MARKET_HISTORY_FILE,
                    mode=режим,
                    margin=маржа,
                    sale_fee=комиссия_продажи,
                    supplier_fee=комиссия_поставщика,
                    max_change_percent=предел_изменения,
                    limit=лимит,
                ),
                поставщик_аккаунтов_steam=lambda: загрузить_аккаунты(STEAM_ACCOUNTS_FILE),
                поставщик_резервов_steam=lambda owners: прочитать_резервы_профилей_steam(TRADING_CORE_DB_FILE, owners),
            )
            if dashboard_server is not None:
                dashboard_thread = запустить_в_потоке(dashboard_server)
                logging.info(
                    "Локальная веб-панель состояния запущена на http://127.0.0.1:%s",
                    dashboard_server.server_port,
                )
        except Exception as exc:
            dashboard_server = None
            logging.error(
                "Локальная веб-панель не запущена (%s); Telegram-бот продолжает работу.",
                type(exc).__name__,
            )
        bot.infinity_polling(timeout=45, skip_pending=False)
        if restart_requested:
            raise SystemExit(43 if update_restart_requested else 42)
    finally:
        if store_backup_worker is not None:
            stop, thread = store_backup_worker
            stop.set()
            thread.join(timeout=35)
            if thread.is_alive():
                logging.warning("Резервное копирование ещё завершается.")
        stop_supplier_health_monitor()
        stop_playerok_monitor()
        _stop_funpay_core_inbox_worker()
        _stop_playerok_core_inbox_worker()
        if dashboard_server is not None:
            try:
                dashboard_server.shutdown()
                dashboard_server.server_close()
                if dashboard_thread is not None:
                    dashboard_thread.join(timeout=3)
            except Exception as exc:
                logging.warning("Не удалось штатно остановить веб-панель (%s).", type(exc).__name__)
        if os.name == "nt":
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
            kernel32.ReleaseMutex.restype = ctypes.c_bool
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_bool
            if deployment_mutex:
                kernel32.ReleaseMutex(deployment_mutex)
                kernel32.CloseHandle(deployment_mutex)
            kernel32.CloseHandle(_instance_mutex)
        else:
            if deployment_mutex:
                deployment_mutex.close()
            if _instance_mutex:
                _instance_mutex.close()


if __name__ == "__main__":
    run_bot()
