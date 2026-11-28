import os
import re
import html
import json
import logging
from logging.handlers import RotatingFileHandler
import time
import base64
import random
import string
import tempfile
import threading
import uuid
from decimal import Decimal
import urllib.parse
import requests
import rsa
import telebot
from telebot import types, apihelper
from funpay_risk import оценить_выдачу_в_пробном_режиме, оценить_реальную_выдачу
from runtime_paths import resolve_runtime_paths
from steam_asf import получить_код_2фа_asf, подтвердить_2фа_asf, проверить_доступность_asf, получить_статус_бота_asf
from log_redaction import RedactingFormatter
from telegram_handler_checks import validate_required_handlers
from catalog_wizard import CatalogWizardDraft
from catalog_audit import append_catalog_event, load_catalog_events
from supplier_preview import build_supplier_catalog_preview
from services.steam_service import (
    SteamInventoryPaginationError,
    SteamInventoryRateLimitError,
    collect_inventory_pages,
    parse_retry_after_seconds,
)
from steam_accounts import загрузить_аккаунты, выбрать_аккаунт
from services.steam_offer_service import (
    classify_recipient_match,
    найти_строгие_подтверждения,
    normalize_steam_account_id,
)
from services.funpay_order_service import карточка_заказа

# --- КОНФИГУРАЦИЯ ---
TG_TOKEN = os.getenv("TG_TOKEN", "")
STEAM_ID = os.getenv("STEAM_ID", "")
STEAM_LOGIN = os.getenv("STEAM_LOGIN", "")
STEAM_PASSWORD = os.getenv("STEAM_PASSWORD", "")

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
HEARTBEAT_FILE = os.path.join(DATA_DIR, "bot_heartbeat.json")
WATCHDOG_HISTORY_FILE = os.path.join(DATA_DIR, "watchdog_restarts.json")
STEAM_ACCOUNTS_FILE = os.path.join(DATA_DIR, "steam_accounts.json")
STEAM_SELECTION_FILE = os.path.join(DATA_DIR, "steam_account_selection.json")
PRODUCTS_FILE = os.path.join(DATA_DIR, "products.json")
CATALOG_AUDIT_FILE = os.path.join(DATA_DIR, "catalog_audit.jsonl")
catalog_lock = threading.Lock()
STOCK_THRESHOLDS_FILE = os.path.join(DATA_DIR, "stock_thresholds.json")
FINANCIAL_RECORDS_FILE = os.path.join(DATA_DIR, "financial_records.json")
MARKET_HISTORY_FILE = os.path.join(DATA_DIR, "market_history.json")
PLUGINS_FILE = os.path.join(DATA_DIR, "plugins.json")
SUPPLIER_CANDIDATES_FILE = os.path.join(DATA_DIR, "supplier_candidates.json")
PURCHASE_CANDIDATES_FILE = os.path.join(DATA_DIR, "purchase_candidates.json")
stock_thresholds_lock = threading.Lock()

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
        try:
            with open(filename, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, UnicodeError, json.JSONDecodeError, TypeError) as exc:
            # Runtime state is intentionally fail-closed, but the failure must be
            # observable so a corrupted ledger/config cannot look like an empty one.
            logging.warning("Could not load JSON state %s: %s", filename, type(exc).__name__)
    return default

def save_json(filename, data):
    target = os.path.abspath(filename)
    directory = os.path.dirname(target)
    fd, temp_path = tempfile.mkstemp(prefix=".cardbot-", suffix=".tmp", dir=directory)
    try:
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

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
logging.basicConfig(
    level=logging.INFO,
    handlers=[
        RotatingFileHandler(
            os.path.join(DATA_DIR, "bot_errors.log"),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    ],
)
for _handler in logging.getLogger().handlers:
    _handler.setFormatter(RedactingFormatter(_LOG_FORMAT))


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
    "last_raise": "Ожидание лотов",
    "error": None
}

active_reply_target = {}
pending_customer_codes = {}
delivery_lock = threading.Lock()
funpay_orders_lock = threading.Lock()
pending_funpay_input_selections = {}
playerok_orders_lock = threading.RLock()
playerok_monitor = None

def get_fp_session():
    cfg = load_json(FP_CONFIG_FILE, {"golden_key": ""})
    golden_key = cfg.get("golden_key", "").strip()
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
            fp_state["error"] = "Не удалось прочитать FunPay."
            return False, fp_state["error"]

        app_data = json.loads(html.unescape(match.group(1)))
        user_id = app_data.get("userId", 0)
        csrf_token = app_data.get("csrf-token", "")

        if not user_id:
            fp_state["online"] = False
            fp_state["error"] = "Неверный или устаревший golden_key!"
            return False, fp_state["error"]

        fp_state["online"] = True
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
        last_raise_ts = float(cfg.get("last_raise_ts", 0) or 0)
        last_raise_attempt_ts = float(cfg.get("last_raise_attempt_ts", last_raise_ts) or 0)
        if force_raise or (time.time() - last_raise_attempt_ts >= 14400):
            # Record the attempt before network calls so outages cannot trigger a
            # raise request every 15 seconds from the background polling loop.
            attempt_time = time.time()
            cfg["last_raise_attempt_ts"] = attempt_time
            save_json(FP_CONFIG_FILE, cfg)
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
                    cfg["last_raise_ts"] = attempt_time
                    fp_state["last_raise"] = f"Поднятие подтверждено: {raised_cnt}/{len(nodes)} разделов в {time.strftime('%H:%M')}"
                else:
                    fp_state["last_raise"] = f"Поднятие не полностью подтверждено: {raised_cnt}/{len(nodes)} разделов; ошибок/пропусков: {failed_cnt}"
                save_json(FP_CONFIG_FILE, cfg)

        return True, f"Онлайн активен (ID: {user_id})"
    except Exception as e:
        fp_state["online"] = False
        fp_state["error"] = f"Ошибка связи с FunPay: {e}"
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
            # Обновляем отметку только после положительного ответа FunPay.
            seen = cfg.get("seen_msgs", {})
            seen[str(node_id)] = f"me:{text}"
            cfg["seen_msgs"] = seen
            save_json(FP_CONFIG_FILE, cfg)
            return True, "Сообщение доставлено!"
        return False, f"FunPay не подтвердил отправку: {res_json}"
    except Exception as e:
        logging.exception("Ошибка отправки сообщения в FunPay, node=%s", node_id)
        return False, f"Ошибка отправки: {e}"

from order_parser import (detect_order_sets_and_quantity, is_funpay_completion_notification,
                          is_funpay_refund_notification, is_paid_order_notification)
from services.funpay_service import (compact_funpay_text, download_text_attachment, extract_order_number, extract_steam_trade_url, extract_text_attachment_href, filter_reserved_assets, find_open_order_for_chat, funpay_cold_start_blockers, funpay_input_signature, inventory_cache_freshness_error, open_orders_for_chat, parse_funpay_history_payload, payment_key, register_payment, message_signature, restore_reserved_assets, summarize_funpay_chat_diagnostics, voucher_redemption_block_reason, voucher_reset_block_reason)
from sales_analytics import summarize_sales
from inventory_stock_adapter import stock_from_inventory_cache
from playerok_orders import (
    load_orders as load_playerok_orders,
    mark_trade_url_received,
    save_orders as save_playerok_orders,
    summarize_orders,
    upsert_deal,
)
from playerok_monitor import PlayerokMonitor
from system_status import КомпонентСостояния, Состояние, собрать_снимок
from heartbeat import записать_heartbeat
from runtime.health_service import HeartbeatService
from runtime.update_service import build_update_available_message, parse_update_status
from ai_consultant import проанализировать
from supplier_http import HTTPПоставщикТолькоЧтение, безопасное_описание, настройки_из_окружения
from supplier_model import СостояниеКаталога
from notifications import отправить_телеграм
from product_model import Product
from product_catalog import load_catalog, remove_product, save_catalog, update_product, upsert_product
from profit_model import РасходыТовара
from stock_thresholds import (load_stock_threshold_config, remove_stock_thresholds, save_stock_threshold_config, set_stock_thresholds, stock_thresholds_from_config)
from replenishment_preview import build_replenishment_preview
from demand_preview import build_demand_preview
from watchdog_status import build_watchdog_status
from financial_preview import build_financial_preview, load_financial_records
from automation_pause import КонтекстПаузы
from automation_status import build_automation_status
from market_preview import build_market_preview
from plugin_preview import build_plugin_preview, load_plugin_manifests
from supplier_preview import build_supplier_comparison, load_supplier_candidates
from admin_help import build_admin_help_text
from purchase_preview_text import build_purchase_preview, load_purchase_candidates
from storefront_preview import (
    build_product_detail,
    build_storefront_preview,
    select_storefront_products,
)


def load_funpay_orders():
    """Load the FunPay order ledger fail-closed; never replace corruption with an empty ledger."""
    if not os.path.exists(FP_ORDERS_FILE):
        return {"orders": {}}

    try:
        with open(FP_ORDERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid FunPay order ledger; processing is blocked.") from exc

    if not isinstance(data, dict) or not isinstance(data.get("orders"), dict):
        raise ValueError("Invalid FunPay order ledger structure; processing is blocked.")

    if any(not isinstance(record, dict) for record in data["orders"].values()):
        raise ValueError("Invalid FunPay order record; processing is blocked.")

    if not isinstance(data.get("refunds", {}), dict):
        raise ValueError("Invalid FunPay refund index; processing is blocked.")

    if not isinstance(data.get("terminal_order_keys", {}), dict):
        raise ValueError("Invalid FunPay terminal order index; processing is blocked.")

    return data


def get_funpay_delivery_policy():
    """Use a Steam trade URL in chat text or one validated FunPay-hosted text attachment."""
    cfg = load_json(FP_CONFIG_FILE, {})
    return {
        "input_mode": "chat_only",
        "allow_chat_trade_url": cfg.get("allow_chat_trade_url", True) is True,
        "auto_delivery": cfg.get("auto_delivery_funpay", False) is True,
    }


def migrate_funpay_delivery_config():
    """Enable the custom chat-based workflow, without touching FunPay's own site toggle."""
    cfg = load_json(FP_CONFIG_FILE, {})
    changed = False
    if cfg.get("delivery_input_mode") != "chat_only":
        cfg["delivery_input_mode"] = "chat_only"
        changed = True
    # Set safe defaults only when the options have never been configured.
    # Never force an administrator's explicit OFF choice back to ON at startup.
    if "allow_chat_trade_url" not in cfg:
        cfg["allow_chat_trade_url"] = True
        changed = True
    # Safety release gate: pause custom delivery once on the first startup
    # with workflow v4, until a controlled end-to-end test has passed.
    # An administrator may explicitly re-enable it after that test.
    workflow_version = int(cfg.get("funpay_workflow_version", 0) or 0)
    if workflow_version < 4:
        cfg["auto_delivery_funpay"] = False
        cfg["funpay_workflow_version"] = 4
        changed = True
    if changed:
        save_json(FP_CONFIG_FILE, cfg)


def recover_interrupted_funpay_deliveries():
    """Quarantine interrupted Steam requests; never retry an ambiguous POST."""
    changed_keys = []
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
                log_funpay_audit(key, "recovery", "sending", "recover_interrupted_delivery", "delivery_uncertain")
        if changed_keys:
            save_json(FP_ORDERS_FILE, data)

    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    voucher_changes = False
    for code, voucher in db.get("vouchers", {}).items():
        if isinstance(voucher, dict) and voucher.get("delivery_state") == "sending":
            voucher["delivery_state"] = "uncertain"
            voucher["delivery_error"] = "Бот перезапустился во время запроса; проверь историю Steam вручную."
            voucher_changes = True
            changed_keys.append(f"код {code}")
    if voucher_changes:
        save_json(DB_FILE, db)

    if changed_keys and db.get("admin_id"):
        bot.send_message(
            db["admin_id"],
            "⚠️ После перезапуска обнаружены операции с неопределённым результатом Steam: "
            + ", ".join(changed_keys[:8])
            + ". Проверь историю предложений Steam вручную. Автоматический повтор заблокирован."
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
        record["reservation"] = {
            "asset_ids": asset_ids,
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
        log_funpay_audit(
            record.get("key") if isinstance(record, dict) else order_number,
            "payment",
            state_before,
            "register_payment",
            "created" if created else "existing",
        )
        # Persist even when the order already existed: a verified repeat alert may
        # safely move an unfulfilled order to the current FunPay chat node.
        save_json(FP_ORDERS_FILE, data)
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
        if record.get("funpay_refunded") or state_before in {"refunded", "refund_review"}:
            log_funpay_audit(order_key, "completion", state_before, "register_completion", "blocked", "refunded_order")
            return "blocked", record
        if state_before == "completed" and record.get("reservation") is None:
            return "duplicate", record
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
            save_json(FP_ORDERS_FILE, data)
            return "duplicate", record

        now = int(time.time())
        refunds[order_number] = {
            "node_id": str(node_id),
            "refunded_at": now,
        }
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
            "sending", "delivery_uncertain", "offer_sent",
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
        разрешение_оператора=bool(explicit_test_authorization),
    )
    if результат_риска.решение.value != "разрешить":
        with funpay_orders_lock:
            data = load_funpay_orders()
            record = data["orders"].get(order_key)
            if isinstance(record, dict):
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

    trade_kwargs = {"authorization": {"source": "funpay", "order_key": order_key, "asset_ids": asset_ids}}
    try:
        outcome, result_message, offer_id = send_trade_offer(
            normalized_url, asset_ids, f"FunPay-{order_label}", **trade_kwargs
        )
    except TypeError as exc:
        if "authorization" not in str(exc):
            raise
        outcome, result_message, offer_id = send_trade_offer(
            normalized_url, asset_ids, f"FunPay-{order_label}"
        )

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
                save_json(FP_ORDERS_FILE, data)
            return record, "refunded", "Результат Steam получен после возврата; нужна ручная сверка."

        record["updated_at"] = int(time.time())
        record["last_delivery_message"] = str(result_message)[:350]
        audit_error = {
            "failed": "steam_rejected",
            "unknown": "steam_result_uncertain",
            "created_unconfirmed": "asf_confirmation_pending",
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
        else:
            # A definite rejection did not return a tradeofferid. Keep stock reserved
            # and allow the buyer to send corrected data; do not save the URL.
            record["status"] = "retry_required"
            record.setdefault("notes", []).append("Steam вернул отказ без ID предложения; резерв сохранён, повтор возможен после нового входа.")
        save_json(FP_ORDERS_FILE, data)
        log_funpay_audit(
            order_key,
            "delivery",
            state_before_delivery,
            "send_trade_offer",
            record["status"],
            audit_error,
            source="funpay_steam",
        )
        return record, record["status"], result_message


MAX_FUNPAY_TEXT_ATTACHMENT_BYTES = 64 * 1024


def apply_reserved_assets_to_cache(cache_data, orders=None, vouchers=None):
    """Filter the current cache using persistent FunPay and voucher reservations."""
    if orders is None:
        orders = load_funpay_orders().get("orders", {})
    if vouchers is None:
        vouchers = load_json(DB_FILE, {"admin_id": None, "vouchers": {}}).get("vouchers", {})
    return filter_reserved_assets(cache_data, orders, vouchers)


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
    order_label = (
        (input_record.get("funpay_order_number") or input_record.get("key"))
        if input_record else f"чат #{node_id}"
    )
    if input_result == "offer_sent":
        bot.send_message(
            admin_id,
            f"✅ FunPay: Steam-предложение создано. Заказ: {order_label}. "
            f"Предложение Steam #{input_record.get('steam_trade_offer_id')}. "
            f"Источник: {input_kind}. Наборы: {input_record.get('sets_total')}."
        )
    elif input_result == "offer_pending_confirmation":
        bot.send_message(
            admin_id,
            f"⚠️ FunPay: предложение Steam #{input_record.get('steam_trade_offer_id')} создано "
            f"для заказа {order_label}, но ASF не подтвердил автоматическое подтверждение. "
            "Не отправляю повторно; проверь подтверждения ASF/Steam вручную."
        )
    elif input_result == "delivery_uncertain":
        bot.send_message(
            admin_id,
            f"🚨 FunPay: неопределённый результат Steam для заказа {order_label}. "
            "Повторная отправка заблокирована во избежание дубля. Проверь историю предложений Steam вручную."
        )
    elif input_result == "retry_required":
        bot.send_message(
            admin_id,
            f"⚠️ FunPay: Steam не создал предложение для заказа {order_label}. "
            f"Резерв сохранён. Причина: {detail} Пришли новую корректную ссылку после проверки."
        )
    elif input_result == "no_stock":
        bot.send_message(
            admin_id,
            f"🚨 FunPay: недостаточно доступных карточек для заказа {order_label}. "
            f"Автообмен не выполнялся. {detail}"
        )
    elif input_result == "ambiguous":
        bot.send_message(
            admin_id,
            f"⚠️ Для чата FunPay #{node_id} осталось несколько активных заказов. "
            "Без нового подтверждённого выбора отправка остановлена."
        )
    elif input_result == "unmatched":
        bot.send_message(
            admin_id,
            f"⚠️ В чате FunPay #{node_id} получена trade-ссылка, но не найден "
            "единственный оплаченный заказ. Автоматическая выдача остановлена; нужна ручная проверка."
        )
    elif input_result == "refunded":
        bot.send_message(admin_id, f"🚫 FunPay: {order_label}: {detail} Steam-отправка заблокирована.")
    elif input_result == "uncertain":
        bot.send_message(admin_id, f"🚨 FunPay: {order_label}: {detail}")
    elif input_result == "disabled":
        bot.send_message(admin_id, f"⚠️ FunPay: вход получен, но автовыдача отключена: {detail}")
    elif input_result == "invalid_url":
        bot.send_message(admin_id, f"⚠️ FunPay: ссылка не прошла проверку: {detail}")
    elif input_result in {"in_progress", "duplicate"}:
        return


def funpay_check_unread_chats():
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    if not admin_id:
        return

    s, cfg, err = get_fp_session()
    if err:
        return

    seen_msgs_value = cfg.get("seen_msgs", {})
    seen_msgs = seen_msgs_value if isinstance(seen_msgs_value, dict) else {}
    first_run = "seen_msgs" not in cfg or not isinstance(seen_msgs_value, dict)
    seen_inputs_value = cfg.get("seen_input_events", {})
    seen_input_events = seen_inputs_value if isinstance(seen_inputs_value, dict) else {}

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
                    bot.send_message(
                        admin_id,
                        f"💳 Оплачен заказ FunPay.\n"
                        f"Заказ: {order_no}\n"
                        f"Покупатель: {sender_name}\n"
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
                except (ValueError, requests.RequestException) as exc:
                    input_error = f"Не удалось безопасно прочитать текстовый файл: {str(exc)[:180]}"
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
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton("✍️ Ответить покупателю", callback_data=f"fpreply_{node_id}"))
                safe_text = re.sub(
                    r"https?://steamcommunity\.com/tradeoffer/new/\?[^\s<]+",
                    "[трейд-ссылка скрыта]", full_text, flags=re.IGNORECASE
                )
                safe_text = compact_funpay_text(safe_text, max_chars=900)
                bot.send_message(
                    admin_id,
                    f"💬 Новое сообщение на FunPay\n"
                    f"От: {sender_name} (чат #node{node_id})\n\n"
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
            cfg["seen_msgs"] = seen_msgs
            cfg["seen_input_events"] = seen_input_events
            save_json(FP_CONFIG_FILE, cfg)
    except Exception:
        logging.exception("Ошибка проверки непрочитанных чатов FunPay")
@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fporderselect:"))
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
    except Exception:
        logging.exception(
            "FunPay selected-order delivery failed: node=%s order=%s",
            node_id,
            selected_order_key,
        )
        bot.send_message(
            admin_id,
            f"🚨 Не удалось обработать выбранный заказ {selected_order_key}. "
            "Ссылка не записана в журнал; проверь статус сделки и историю Steam вручную."
        )


def funpay_background_worker():
    # The owner explicitly approved this custom chat-based fulfillment workflow.
    # It does not activate FunPay's built-in "Automatic delivery" field or send external links.
    try:
        migrate_funpay_delivery_config()
        recover_interrupted_funpay_deliveries()
    except Exception:
        logging.exception("Не удалось инициализировать безопасный процесс выдачи FunPay")
    last_ping_time = 0
    while True:
        try:
            cfg = load_json(FP_CONFIG_FILE, {"golden_key": ""})
            if cfg.get("golden_key"):
                if time.time() - last_ping_time >= 180:
                    funpay_ping_and_raise(force_raise=False)
                    last_ping_time = time.time()
                funpay_check_unread_chats()
        except Exception:
            logging.exception("Ошибка фонового цикла FunPay")
        time.sleep(15)

# --- МОДУЛЬ 3: STEAM & ASF ---

def _steam_session_cookie_is_valid(cookie_value):
    """Validate an old saved cookie against the authenticated Steam profile page."""
    if not isinstance(cookie_value, str) or not cookie_value:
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
        steamid = r2.get("steamid", STEAM_ID)
        if not client_id:
            print("[Steam] [ERR] Steam не создал сессию авторизации; проверь пароль, логин и возможные ограничения входа.", flush=True)
            return None, "Steam отклонил автологин."

        print("[Steam] [3/3] Запрос принят. Проверяю подтверждение Steam Guard через ASF...", flush=True)
        ok, asf_res = получить_код_2фа_asf(STEAM_LOGIN)
        if not ok:
            return None, f"Не удалось получить 2FA из ASF: {asf_res}"

        match = re.search(r":\s*([A-Z0-9]{5})\b", asf_res)
        if not match:
            return None, f"Не найден код 2FA в ответе ASF: {asf_res}"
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
    save_json(INVENTORY_COOLDOWN_FILE, {"until": time.time() + int(seconds)})


def update_inventory_cache():
    remaining = _inventory_cooldown_remaining()
    if remaining:
        return None, f"Steam ограничил частоту запросов; повтори через {remaining} сек."
    steam_login_secure, session_error = get_steam_session()
    if not steam_login_secure:
        return None, "Steam-сессия не подтверждена: " + str(session_error or "обнови авторизацию Steam.")
    session_id = "".join(random.choices("0123456789abcdef", k=24))
    cookies = {"sessionid": session_id, "Steam_Language": "russian"}
    if steam_login_secure:
        cookies["steamLoginSecure"] = steam_login_secure

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Referer": f"https://steamcommunity.com/profiles/{STEAM_ID}/inventory/"
    }
    url = f"https://steamcommunity.com/inventory/{STEAM_ID}/753/6"

    def fetch_inventory_page(start_assetid):
        params = {"l": "russian", "count": 750}
        if start_assetid is not None:
            # A short pause reduces pressure on Steam when the inventory spans pages.
            time.sleep(1)
            params["start_assetid"] = start_assetid
        response = requests.get(
            url,
            params=params,
            headers=headers,
            cookies=cookies,
            timeout=20,
        )
        if response.status_code == 429:
            retry_after = parse_retry_after_seconds(response.headers.get("Retry-After"))
            raise SteamInventoryRateLimitError(f"HTTP 429; retry after {retry_after}")
        response.raise_for_status()
        return response.json()

    try:
        assets, descriptions = collect_inventory_pages(fetch_inventory_page)
    except SteamInventoryRateLimitError as exc:
        retry_after = 120
        match = re.search(r"retry after (\d+)", str(exc))
        if match:
            retry_after = parse_retry_after_seconds(match.group(1))
        _set_inventory_cooldown(retry_after)
        return None, f"Steam вернул ограничение частоты. Повтори через {retry_after} сек."
    except SteamInventoryPaginationError as e:
        return None, str(e)
    except Exception as e:
        # Never replace the existing cache with a partial inventory snapshot.
        return None, f"Ошибка чтения инвентаря: {e}"

    games = {}
    total_cards = 0
    for asset in assets:
        key = f"{asset['classid']}_{asset['instanceid']}"
        desc = descriptions.get(key, {})
        tags = desc.get("tags", [])
        is_card = any(t.get("internal_name") == "item_class_2" for t in tags)
        is_normal = any(t.get("internal_name") == "cardborder_0" for t in tags)
        if not (is_card and is_normal):
            continue
        total_cards += 1
        game_name = "Неизвестная игра"
        for t in tags:
            if t.get("category") == "Game":
                game_name = t.get("localized_tag_name", "Неизвестная игра")
                break
        card_name = desc.get("market_hash_name", desc.get("name", "Card"))
        games.setdefault(game_name, {}).setdefault(card_name, []).append(str(asset["assetid"]))

    cache_data = {"updated_at": time.time(), "total_cards": total_cards, "games": games}
    # Steam keeps items in inventory while a trade offer is pending. Exclude every
    # asset held by a pending/uncertain offer so the next refresh cannot sell it twice.
    with funpay_orders_lock:
        order_data = load_funpay_orders()
        db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
        with delivery_lock:
            cache_data = apply_reserved_assets_to_cache(
                cache_data,
                orders=order_data.get("orders", {}),
                vouchers=db.get("vouchers", {}),
            )
            save_json(CACHE_FILE, cache_data)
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


def _strictly_reconcile_accepted_offers(statuses):
    """Complete accepted offers only after buyer and reserved asset-count checks."""
    changed = []
    review_changed = False
    with funpay_orders_lock:
        data = load_funpay_orders()
        terminal = data.setdefault("terminal_order_keys", {})
        by_offer = {
            str(order.get("steam_trade_offer_id")): (key, order)
            for key, order in data["orders"].items()
            if isinstance(order, dict) and order.get("steam_trade_offer_id")
        }
        for item in statuses or []:
            if item.get("status") != "accepted":
                continue
            match = by_offer.get(str(item.get("offer_id")))
            if not match:
                continue
            key, order = match
            if order.get("status") not in {"offer_sent", "offer_pending_confirmation"}:
                continue
            recipient_state = classify_recipient_match(
                order.get("steam_trade_partner_id"), item.get("partner_id")
            )
            if recipient_state == "wrong_recipient":
                state_before = order.get("status")
                order["status"] = "delivery_uncertain"
                order["steam_offer_status"] = "accepted"
                order["steam_offer_checked_at"] = int(time.time())
                order["manual_review_reason"] = "wrong_recipient"
                order["updated_at"] = int(time.time())
                order.setdefault("notes", []).append(
                    "Steam offer принят, но получатель не совпал с trade-ссылкой; "
                    "резерв сохранён, повторная отправка запрещена."
                )
                review_changed = True
                log_funpay_audit(
                    key, "completion", state_before,
                    "strict_steam_offer_reconcile", "manual_review", "wrong_recipient",
                    source="steam_readonly",
                )
        for key, before, offer_id in найти_строгие_подтверждения(data["orders"], statuses):
            order = data["orders"][key]
            reservation = order.get("reservation")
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
    return changed


def steam_offers_status_cmd(message):
    """Show a read-only summary of offers linked to open ledger orders."""
    try:
        statuses, error = get_sent_steam_offer_statuses()
    except (OSError, requests.RequestException) as exc:
        statuses, error = None, f"Ошибка чтения Steam: {type(exc).__name__}"
    if error:
        text = "⚠️ " + error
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
        for item in statuses or []:
            if item["offer_id"] not in known:
                continue
            order = known[item["offer_id"]]
            label = html.escape(str(order.get("funpay_order_number") or order.get("key")))
            state = {"accepted": "✅ принято", "closed": "⚠️ закрыто", "pending": "⏳ ожидает принятия"}[item["status"]]
            lines.append(f"• Заказ <b>{label}</b> · offer <code>{item['offer_id']}</code> · {state}")
        if len(lines) == 1:
            lines.append("Нет предложений, связанных с текущим журналом заказов.")
        if reconciled:
            lines.append(f"\n✅ Автоматически завершено после строгой сверки: {len(reconciled)}")
        text = "\n".join(lines)
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

def count_available_sets(cache_data):
    games = cache_data.get("games", {})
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

def pick_cards_for_sets(sets_needed):
    cache_data = load_json(CACHE_FILE, {})
    # Refresh the exclusion set on every selection. Items can remain in Steam's
    # inventory while a trade offer is pending and must not be offered twice.
    cache_data = apply_reserved_assets_to_cache(cache_data)
    games = cache_data.get("games", {})
    if not games:
        return None, None, "Кэш пуст! Нажми «🔄 Обновить кэш склада»."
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
    expected = {str(value) for value in asset_ids if str(value).isdigit()}
    authorized_assets = {str(value) for value in authorization.get("asset_ids", []) if str(value).isdigit()}
    if not expected or expected != authorized_assets:
        return False, "Steam-отправка заблокирована: состав карточек не совпадает с резервом."
    source = authorization.get("source")
    if source == "funpay":
        order_key = str(authorization.get("order_key") or "")
        data = load_funpay_orders(); record = data.get("orders", {}).get(order_key)
        if not isinstance(record, dict) or record.get("status") != "sending":
            return False, "Steam-отправка заблокирована: заказ FunPay не находится в состоянии sending."
        reserved = {str(value) for value in (record.get("reservation") or {}).get("asset_ids", []) if str(value).isdigit()}
    elif source == "voucher":
        code = str(authorization.get("code") or "")
        db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}}); voucher = db.get("vouchers", {}).get(code)
        if not isinstance(voucher, dict) or voucher.get("delivery_state") != "sending":
            return False, "Steam-отправка заблокирована: PIN не находится в состоянии sending."
        reserved = {str(value) for value in voucher.get("reserved_asset_ids", []) if str(value).isdigit()}
    else:
        return False, "Steam-отправка заблокирована: неизвестный источник резерва."
    if reserved != expected:
        return False, "Steam-отправка заблокирована: подтверждённый резерв не найден."
    return True, ""


def send_trade_offer(trade_url, asset_ids, code, *, authorization=None):
    """Create one Steam trade offer only for a live persistent reservation."""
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
    if not partner_id or not partner_id.isdigit() or not token:
        return "failed", "Неверная Steam trade-ссылка (отсутствует partner или token).", None

    asset_ids = list(dict.fromkeys(str(value) for value in asset_ids if str(value).isdigit()))
    if not asset_ids:
        return "failed", "Не выбраны карточки для обмена.", None

    partner_steamid64 = str(int(partner_id) + 76561197960265728)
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
        response = requests.post(
            "https://steamcommunity.com/tradeoffer/new/send",
            data=form_data, cookies=cookies, headers=headers, timeout=20
        )
    except requests.RequestException as exc:
        # A read timeout can happen after Steam has already created the offer.
        # Quarantine the items and do not automatically repeat the POST.
        return "unknown", f"Связь со Steam прервалась ({type(exc).__name__}); результат неясен.", None

    if response.status_code >= 500 or response.status_code == 429:
        if response.status_code == 429:
            return "unknown", "Steam вернул HTTP 429 (ограничение частоты); результат создания предложения неясен.", None
        return "unknown", f"Steam вернул HTTP {response.status_code}; результат создания предложения неясен.", None
    try:
        res_json = response.json()
    except (ValueError, requests.RequestException):
        if response.status_code >= 400:
            return "failed", f"Steam отклонил запрос (HTTP {response.status_code}).", None
        return "unknown", "Steam вернул непонятный ответ; результат создания предложения неясен.", None

    if response.status_code >= 400 or not isinstance(res_json, dict):
        return "failed", f"Steam отклонил запрос (HTTP {response.status_code}).", None
    if "tradeofferid" not in res_json:
        error_text = str(res_json.get("strError") or "").strip()[:240]
        if error_text:
            return "failed", f"Steam отклонил обмен: {error_text}", None
        # A successful HTTP response without an offer ID is not proof that the
        # offer was rejected. Keep the result quarantined and never retry automatically.
        return "unknown", "Steam не вернул ID предложения и не сообщил явный отказ; результат неясен.", None

    offer_id = str(res_json["tradeofferid"])
    time.sleep(2)
    confirmation_ok, confirmation_message = подтвердить_2фа_asf(STEAM_LOGIN)
    if confirmation_ok:
        return "sent", f"Предложение Steam #{offer_id} создано; ASF подтвердил запрос подтверждения.", offer_id
    return (
        "created_unconfirmed",
        f"Предложение Steam #{offer_id} уже создано, но ASF не подтвердил автоматическое подтверждение: {str(confirmation_message)[:180]}. Повторно не отправлять.",
        offer_id,
    )


def execute_delivery(chat_id, code, trade_url, db):
    # Serialize a delivery transaction and re-read the code under the lock.
    with delivery_lock:
        current_db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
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
    # Persist the exact assets before the network request so a timeout/restart
    # cannot make them appear available for another order.
    voucher["delivery_state"] = "sending"
    voucher["reserved_asset_ids"] = list(selected_assets)
    save_json(DB_FILE, db)

    trade_kwargs = {"authorization": {"source": "voucher", "code": code, "asset_ids": selected_assets}}
    try:
        outcome, result_msg, offer_id = send_trade_offer(
            trade_url, selected_assets, code, **trade_kwargs
        )
    except TypeError as exc:
        if "authorization" not in str(exc):
            raise
        outcome, result_msg, offer_id = send_trade_offer(trade_url, selected_assets, code)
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

    if outcome == "failed":
        voucher["delivery_state"] = "failed"
        voucher.pop("reserved_asset_ids", None)
        voucher["delivery_error"] = result_msg[:300]
        save_json(DB_FILE, db)
        bot.send_message(
            chat_id,
            f"⚠️ Steam не создал предложение (код не использован):\n{result_msg}\n\n"
            "Проверьте настройки приватности инвентаря Steam и отправьте корректную трейд-ссылку ещё раз."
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

    games_str = ", ".join(picked_games_info)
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
    total_sets, _ = count_available_sets(cache) if cache else (0, [])
    summary = summarize_sales(
        db.get("vouchers", {}),
        total_sets,
        cache.get("updated_at") if isinstance(cache, dict) else None,
    )

    lines = ["📈 **ПРОДАЖИ И СОСТОЯНИЕ СКЛАДА**"]
    lines.append(f"📦 Полных сетов в кэше: **{summary['stock_sets']}**")
    updated_at = cache.get("updated_at") if isinstance(cache, dict) else None
    if updated_at:
        lines.append(f"🕒 Кэш обновлён: {time.strftime('%d.%m.%Y %H:%M', time.localtime(float(updated_at)))}")
    else:
        lines.append("🕒 Время обновления кэша неизвестно.")

    if summary["cache_stale"]:
        if summary["cache_age_seconds"] is None:
            lines.append("⚠️ **Кэш не имеет времени обновления. Обнови склад перед выдачей.**")
        else:
            age_hours = summary["cache_age_seconds"] / 3600
            lines.append(f"⚠️ **Кэш старше 6 часов ({age_hours:.1f} ч). Обнови склад перед выдачей.**")
    else:
        age_minutes = int(summary["cache_age_seconds"] // 60)
        lines.append(f"✅ Возраст кэша: {age_minutes} мин.")

    if summary["stock_state"] == "critical":
        lines.append("🚨 **Критический остаток:** меньше 5 полных сетов.")
    elif summary["stock_state"] == "low":
        lines.append("⚠️ **Низкий остаток:** меньше 10 полных сетов.")

    titles = {"funpay": "🟢 FunPay", "playerok": "🔵 Playerok"}
    for platform in ("funpay", "playerok"):
        stats = summary["by_platform"][platform]
        lines.extend([
            "",
            f"**{titles[platform]}**",
            f"• Всего создано кодов: **{stats['generated_codes']}** (сегодня: **{stats['generated_today']}**)",
            f"• Неиспользованные коды: **{stats['unused_codes']}** — по 1 сету: **{stats['unused_1_set']}**, по 5 сетов: **{stats['unused_5_sets']}**",
            f"• Отправлено предложений Steam: **{stats['offers_sent']}**; сетов в предложениях: **{stats['sets_sent']}**",
            f"• Сегодня по новым временным отметкам: **{stats['offers_sent_today']}** предложений / **{stats['sets_sent_today']}** сетов",
        ])

    lines.extend([
        "",
        "ℹ️ «Отправлено предложений» означает, что Steam вернул ID предложения; это не подтверждает, что покупатель его принял.",
        "📊 Доход и прибыль не рассчитываются: цены, комиссии и возвраты пока не записываются.",
        "🗓 Дневная статистика точна только для кодов с временными отметками этой версии; старые коды остаются в общих итогах.",
    ])
    return "\n".join(lines)


def _get_playerok_monitor_status():
    if playerok_monitor is None:
        return {
            "state": "not_configured" if not os.getenv("PLAYEROK_TOKEN", "").strip() else "stopped",
            "username": None,
            "last_event_at": None,
            "last_error": None,
            "configured": bool(os.getenv("PLAYEROK_TOKEN", "").strip()),
            "one_set_mapping_ready": bool(os.getenv("PLAYEROK_ITEM_1_SET_ID", "").strip()),
            "five_set_mapping_ready": bool(os.getenv("PLAYEROK_ITEM_5_SET_ID", "").strip()),
            "mappings_distinct": bool(os.getenv("PLAYEROK_ITEM_1_SET_ID", "").strip() and os.getenv("PLAYEROK_ITEM_5_SET_ID", "").strip() and os.getenv("PLAYEROK_ITEM_1_SET_ID") != os.getenv("PLAYEROK_ITEM_5_SET_ID")),
            "auto_delivery": False,
        }
    return playerok_monitor.status()


def build_playerok_dashboard_text(show_orders=False):
    state = _get_playerok_monitor_status()
    try:
        with playerok_orders_lock:
            ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
            orders = ledger["orders"]
    except Exception as exc:
        logging.error("Playerok ledger could not be read (%s)", type(exc).__name__)
        orders = {}
        ledger_error = True
    else:
        ledger_error = False
    stats = summarize_orders(orders)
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
            + "</code>. Поток событий продолжает работать."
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
        config = загрузить_аккаунты(STEAM_ACCOUNTS_FILE)
        account = выбрать_аккаунт(config, name)
        save_json(STEAM_SELECTION_FILE, {"name": name, "steam_id": account["steam_id"], "selected_at": time.time()})
        bot.answer_callback_query(call.id, "Профиль выбран")
        bot.send_message(call.message.chat.id, f"✅ Выбран профиль ASF: <b>{html.escape(account['display_name'])}</b>.\nТорговая web-сессия не изменена; выдача при несовпадении Steam ID остаётся заблокированной.", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (ValueError, OSError, TypeError):
        bot.answer_callback_query(call.id, "Выбор заблокирован", show_alert=True)


def handle_playerok_event(event):
    """Persist a redacted Playerok event and notify only the configured admin."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    event_type = str(event.get("event_type") or "UNKNOWN")
    deal_id = event.get("deal_id")
    trade_link_result = None
    record = None
    created = False
    changed = False
    conflict_deal_id = None
    try:
        with playerok_orders_lock:
            ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
            orders = ledger["orders"]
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
            if created or changed:
                save_playerok_orders(ledger, PLAYEROK_ORDERS_FILE)
    except Exception as exc:
        logging.error("Playerok event processing failed (%s)", type(exc).__name__)
        if admin_id:
            bot.send_message(admin_id, "⚠️ Не удалось записать событие Playerok в журнал. Автоматических действий не выполнялось.")
        return False

    if not admin_id:
        return
    if conflict_deal_id:
        bot.send_message(
            admin_id,
            f"⚠️ Конфликт лота или количества в сделке Playerok <code>{html.escape(str(conflict_deal_id))}</code>. Требуется ручная проверка.",
            parse_mode="HTML",
        )
    if created and not event.get("is_initial_sync"):
        sets_text = str(record.get("sets")) if record and record.get("sets") in (1, 5) else "не определено"
        item_name = html.escape(str(record.get("item_name") or "лот не сопоставлен")) if record else "лот не сопоставлен"
        review = " Требуется ручная проверка ID лота." if not record or record.get("sets") not in (1, 5) else ""
        bot.send_message(
            admin_id,
            f"🛒 <b>Новая сделка Playerok</b>\nID: <code>{html.escape(str(deal_id))}</code>\nЛот: {item_name}\nКоличество: {sets_text} сет.\nСтатус: <code>{html.escape(str(record.get('platform_status', 'unknown')))}</code>.\nАвтовыдача выключена.{review}",
            parse_mode="HTML",
        )
    elif changed and record and record.get("platform_status") in {"sent", "confirmed", "rolled_back", "problem"}:
        bot.send_message(
            admin_id,
            f"🔔 <b>Изменение сделки Playerok</b>\nID: <code>{html.escape(str(record.get('deal_id')))}</code>\nСтатус: <code>{html.escape(str(record.get('platform_status')))}</code>\nАвтовыдача остаётся выключенной.",
            parse_mode="HTML",
        )
    if event.get("has_trade_url") and trade_link_result:
        if trade_link_result == "recorded":
            bot.send_message(
                admin_id,
                f"📥 В чате Playerok замечена трейд-ссылка.\nСделка: <code>{html.escape(str(record.get('deal_id') if record else 'не сопоставлена'))}</code>. Сама ссылка не сохранялась. Проверь сделку вручную; автовыдача выключена.",
                parse_mode="HTML",
            )
        elif trade_link_result == "ambiguous":
            bot.send_message(admin_id, "⚠️ Трейд-ссылка в Playerok получена в чате с несколькими открытыми сделками. Автоматическое сопоставление запрещено; нужна ручная проверка.")
        elif trade_link_result == "unmatched":
            bot.send_message(admin_id, "⚠️ В Playerok замечена трейд-ссылка, но подходящая открытая сделка не найдена. Нужна ручная проверка.")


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
        logging.exception("Could not notify admin about Playerok monitor status")


def start_playerok_monitor():
    global playerok_monitor
    playerok_monitor = PlayerokMonitor(
        token=os.getenv("PLAYEROK_TOKEN", ""),
        user_agent=os.getenv("PLAYEROK_USER_AGENT", ""),
        one_set_item_id=os.getenv("PLAYEROK_ITEM_1_SET_ID", ""),
        five_set_item_id=os.getenv("PLAYEROK_ITEM_5_SET_ID", ""),
        on_event=handle_playerok_event,
        on_status=handle_playerok_monitor_status,
        recovery_ledger=(PLAYEROK_ORDERS_FILE, playerok_orders_lock),
    )
    if os.getenv("PLAYEROK_TOKEN", "").strip():
        playerok_monitor.start()
    else:
        logging.info("Playerok monitor not configured; no Playerok account was accessed.")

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
        markup.add("💰 Предпросмотр цен", "📈 Анализ спроса")
        markup.add("📊 Рынок", "💼 Финансы")
        markup.add("🧩 Модули", "🧠 ИИ-консультант")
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
        callback_data = f"shop:{product.product_id}"
        if len(callback_data.encode("utf-8")) > 64:
            continue
        label = product.name.strip()[:40]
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
        bot.send_message(message.chat.id, f"✅ Товар <code>{html.escape(product.product_id)}</code> добавлен в локальный каталог.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (ValueError, ArithmeticError):
        bot.send_message(message.chat.id, "⚠️ Товар не добавлен: неверные данные или такой ID уже существует.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_update"])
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
        product = Product(parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[3].strip(), parts[4].strip(), Decimal(parts[5].strip()), Decimal(parts[6].strip()), parts[7].strip(), int(parts[8].strip()), parts[9].strip(), parts[10].strip())
        with catalog_lock:
            products = load_catalog(PRODUCTS_FILE)
            save_catalog(PRODUCTS_FILE, update_product(products, product))
        audit_ok = _append_catalog_audit("update", product.product_id, message.from_user.id)
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Товар <code>{html.escape(product.product_id)}</code> обновлён в локальном каталоге.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (ValueError, ArithmeticError):
        bot.send_message(message.chat.id, "⚠️ Товар не обновлён: неверные данные или ID отсутствует в каталоге.", reply_markup=build_admin_keyboard())

@bot.message_handler(commands=["catalog_quantity_set"])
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
            updated = Product(existing.product_id, existing.category, existing.name, existing.source,
                              existing.source_product_id, existing.purchase_price, existing.sale_price,
                              existing.currency, quantity, existing.delivery_method, existing.risk_level)
            save_catalog(PRODUCTS_FILE, update_product(products, updated))
        audit_ok = _append_catalog_audit("quantity_set", product_id, message.from_user.id, {"quantity": quantity})
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Локальное количество товара <code>{html.escape(product_id)}</code> установлено: {quantity}. Реальный склад и выдача не изменялись.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (OSError, ValueError, ArithmeticError, TypeError):
        bot.send_message(message.chat.id, "⚠️ Количество не изменено: проверь ID товара и неотрицательное целое число.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_remove"])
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
            save_catalog(PRODUCTS_FILE, remove_product(products, product_id))
        audit_ok = _append_catalog_audit("remove", product_id, message.from_user.id)
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        bot.send_message(message.chat.id, f"✅ Товар <code>{html.escape(product_id)}</code> удалён из локального каталога.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except (OSError, ValueError):
        bot.send_message(message.chat.id, "⚠️ Товар не удалён: каталог повреждён или ID не найден.", reply_markup=build_admin_keyboard())


@bot.message_handler(commands=["catalog_price_set"])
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
            updated = Product(existing.product_id, existing.category, existing.name, existing.source,
                              existing.source_product_id, purchase_price, sale_price,
                              existing.currency, existing.quantity, existing.delivery_method, existing.risk_level)
            save_catalog(PRODUCTS_FILE, update_product(products, updated))
        audit_ok = _append_catalog_audit("price_set", product_id, message.from_user.id, {"purchase_price": str(purchase_price), "sale_price": str(sale_price)})
        warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
        margin_warning = " ⚠️ Продажная цена ниже закупочной: проверь экономику." if sale_price < purchase_price else ""
        bot.send_message(message.chat.id, f"✅ Локальные цены <code>{html.escape(product_id)}</code>: закупка {purchase_price}, продажа {sale_price}. Цены на FunPay/Playerok не изменялись.{margin_warning}{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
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
        suffix = f" количество={details['quantity']}" if "quantity" in details else ""
        lines.append(f"• {html.escape(str(event['event']))}: <code>{html.escape(str(event['product_id']))}</code>{suffix}")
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
        lines = ["💰 <b>Предпросмотр цены и прибыли</b>"]
        for item in products[:20]:
            expenses = РасходыТовара(закупка=item.purchase_price)
            calculation = expenses.рассчитать(item.sale_price)
            margin = "—" if calculation.маржа is None else f"{calculation.маржа * 100:.2f}%"
            lines.append(f"• <b>{html.escape(item.name)}</b> <code>{html.escape(item.product_id)}</code>: себестоимость {expenses.себестоимость} {html.escape(item.currency)}, цена {item.sale_price}, прибыль {calculation.прибыль}, маржа {margin}")
        if len(lines) == 1:
            lines.append("Каталог пуст; расчёт не выполнен.")
        lines.append("ℹ️ Read-only/dry-run: цены и лоты не изменялись.")
    except (TypeError, ValueError, ArithmeticError):
        lines = ["⚠️ Расчёт заблокирован: каталог содержит неполные или некорректные данные."]
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["supplier_catalog"])
def supplier_catalog_cmd(message):
    """Явный read-only GET каталога поставщика; без покупки и импорта склада."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        settings = настройки_из_окружения()
        if settings is None:
            bot.send_message(message.chat.id, "Внешний поставщик не настроен через переменные окружения.", reply_markup=build_admin_keyboard())
            return
        result = HTTPПоставщикТолькоЧтение(settings).каталог_результат()
        if result.состояние != СостояниеКаталога.УСПЕХ:
            bot.send_message(message.chat.id, "⚠️ Каталог поставщика недоступен; закупки и импорт не выполнялись.", reply_markup=build_admin_keyboard())
            return
        text = build_supplier_catalog_preview(settings.имя, result.товары)
        bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")
    except Exception:
        bot.send_message(message.chat.id, "⚠️ Конфигурация поставщика некорректна; запрос не выполнен.", reply_markup=build_admin_keyboard())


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
        products = config.get("products", {})
        lines = ["📏 <b>Пороги склада</b>"]
        for product_id in products:
            thresholds = stock_thresholds_from_config(config, product_id)
            if thresholds is not None:
                lines.append(f"• <code>{html.escape(str(product_id))}</code>: min={thresholds.minimum_quantity}, target={thresholds.target_quantity}, max={thresholds.maximum_quantity}")
        if len(lines) == 1:
            lines.append("Явные пороги не настроены.")
        lines.append("Изменить: /stock_threshold_set id|min|target|max; удалить: /stock_threshold_remove id")
        lines.append("ℹ️ Read-only: пополнение и изменение склада не выполнялись.")
    except (TypeError, ValueError):
        lines = ["⚠️ Конфигурация порогов повреждена или неполна; автоматизация заблокирована."]
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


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
        with stock_thresholds_lock:
            config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
            save_stock_threshold_config(STOCK_THRESHOLDS_FILE, set_stock_thresholds(config, product_id, minimum, target, maximum))
        bot.send_message(message.chat.id, f"✅ Пороги <code>{html.escape(product_id)}</code> сохранены: min={minimum}, target={target}, max={maximum}.", reply_markup=build_admin_keyboard(), parse_mode="HTML")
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
        with stock_thresholds_lock:
            config = load_stock_threshold_config(STOCK_THRESHOLDS_FILE)
            save_stock_threshold_config(STOCK_THRESHOLDS_FILE, remove_stock_thresholds(config, product_id))
        bot.send_message(message.chat.id, f"✅ Пороги <code>{html.escape(product_id)}</code> удалены.", reply_markup=build_admin_keyboard(), parse_mode="HTML")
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
    try:
        cache = load_json(CACHE_FILE, {})
        available = None if not cache else count_available_sets(cache)[0]
        text = build_automation_status(КонтекстПаузы(available, None, None, False, False))
    except (TypeError, ValueError, ArithmeticError):
        text = "🛑 <b>Предохранитель автоматизации</b>\nСтатус: <code>пауза</code>\nПричина: <code>критическая_ошибка</code>"
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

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
    """Показать read-only статус манифестов модулей без их импорта."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_plugin_preview(load_plugin_manifests(PLUGINS_FILE))
    except (OSError, TypeError, ValueError):
        text = "⚠️ Реестр модулей заблокирован: файл манифестов повреждён или недоступен."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["market_preview"])
def market_preview_cmd(message):
    """Показать последний локальный снимок рынка без сетевого запроса."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_market_preview(load_catalog(PRODUCTS_FILE), MARKET_HISTORY_FILE)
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
        text = build_financial_preview(load_financial_records(FINANCIAL_RECORDS_FILE))
    except (OSError, TypeError, ValueError, ArithmeticError):
        text = "⚠️ Финансовый отчёт заблокирован: журнал отсутствует или повреждён."
    bot.send_message(message.chat.id, text, reply_markup=build_admin_keyboard(), parse_mode="HTML")

@bot.message_handler(commands=["watchdog_status"])
def watchdog_status_cmd(message):
    """Показать локальный read-only статус heartbeat и watchdog."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if not message.chat or message.chat.type != "private" or message.chat.id != db.get("admin_id") or not message.from_user or message.from_user.id != db.get("admin_id"):
        return
    try:
        text = build_watchdog_status(HEARTBEAT_FILE, WATCHDOG_HISTORY_FILE)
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
        lines.append(f"• <b>{html.escape(item.name)}</b> <code>{html.escape(item.product_id)}</code> [{html.escape(item.category)}] — {item.sale_price} {html.escape(item.currency)}, остаток {item.quantity}")
    if len(products) > 20:
        lines.append(f"… и ещё {len(products) - 20}")
    lines.append("Изменить локальное количество: /catalog_quantity_set id|quantity")
    lines.append("ℹ️ Read-only: реальный склад и цены не изменялись.")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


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
        text = безопасное_описание(настройки_из_окружения())
    except (TypeError, ValueError) as exc:
        text = f"Конфигурация поставщика заблокирована: {type(exc).__name__}"
    bot.send_message(message.chat.id, "📦 <b>Поставщик (read-only)</b>\n" + html.escape(text), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["ai"])
def ai_consultant_cmd(message):
    """Read-only рекомендации для администратора; торговых действий не выполняет."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    steam_session = load_json(SESSION_FILE, {})
    steam_ok = bool(steam_session.get("steamLoginSecure") and _steam_session_cookie_is_valid(steam_session.get("steamLoginSecure")))
    components = [
        КомпонентСостояния("FunPay", Состояние.ОК if fp_state.get("online") else Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("Steam", Состояние.ОК if steam_ok else Состояние.ПРЕДУПРЕЖДЕНИЕ),
        КомпонентСостояния("Telegram", Состояние.ОК),
        КомпонентСостояния("склад", Состояние.ОК if os.path.exists(CACHE_FILE) else Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("заказы", Состояние.ОК),
        КомпонентСостояния("внешние API", Состояние.ОК if os.getenv("PLAYEROK_TOKEN", "").strip() else Состояние.ПРЕДУПРЕЖДЕНИЕ),
    ]
    answer = проанализировать(собрать_снимок(components))
    lines = ["🧠 <b>Read-only рекомендации</b>", f"Общий статус: <code>{html.escape(собрать_снимок(components).состояние.value)}</code>"]
    lines.extend(f"• {html.escape(item.текст)}" for item in answer.рекомендации)
    lines.append("ℹ️ Изменения цен, закупки, выдача и финансовые операции не выполнялись.")
    bot.send_message(message.chat.id, "\n".join(lines), reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["status"])
def status_cmd(message):
    """Показать read-only диагностику основных компонентов магазина."""
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    cfg = load_json(FP_CONFIG_FILE, {})
    playerok_configured = bool(os.getenv("PLAYEROK_TOKEN", "").strip())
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
    status_snapshot = собрать_снимок([
        КомпонентСостояния("FunPay", Состояние.ОК if fp_state.get("online") else Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("Steam", Состояние.ОК if steam_session_valid else Состояние.ПРЕДУПРЕЖДЕНИЕ),
        КомпонентСостояния("Telegram", Состояние.ОК),
        КомпонентСостояния("склад", Состояние.ОК if os.path.exists(CACHE_FILE) else Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("заказы", Состояние.ОК),
        КомпонентСостояния("внешние API", Состояние.ОК if playerok_configured else Состояние.ПРЕДУПРЕЖДЕНИЕ),
    ])
    diagnostics = (
        "🔎 <b>Диагностика магазина</b>\n"
        f"Общий статус: <code>{html.escape(status_snapshot.состояние.value)}</code>\n"
        f"Версия программы: <code>{html.escape(revision_text)}</code>\n"
        f"Steam: {steam_status}; логин {'задан' if STEAM_LOGIN else 'не задан'}\n"
        f"Кэш склада: {cache_status}\n"
        f"FunPay: {'онлайн' if fp_state.get('online') else 'не подтверждён'}; ключ {'настроен' if str(cfg.get('golden_key', '')).strip() else 'не задан'}\n"
        f"Playerok: {'токен задан' if playerok_configured else 'не настроен'}\n"
        "ℹ️ Read-only: операции, изменения цен и выдача не выполнялись."
    )
    bot.send_message(message.chat.id, diagnostics, reply_markup=build_admin_keyboard(), parse_mode="HTML")


@bot.message_handler(commands=["start"])
def start_cmd(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if db["admin_id"] is None and message.chat and message.chat.type == "private" and message.from_user:
        db["admin_id"] = message.chat.id
        save_json(DB_FILE, db)

    if message.chat.id == db["admin_id"]:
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


@bot.message_handler(commands=["fpcoldstart"])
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
                "/fpofferresolve КЛЮЧ accepted|returned.\n"
                "После завершения всех заказов команда /fpcoldstart CONFIRM снова станет доступна."
            )
            return

        if not orders:
            bot.send_message(message.chat.id, "Журнал FunPay уже пуст. Склад и остальные данные не менялись.")
            return

        import shutil
        from datetime import datetime
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = f"{FP_ORDERS_FILE}.backup_{stamp}.json"
        shutil.copy2(FP_ORDERS_FILE, backup_path)
        terminal_keys = dict(data.get("terminal_order_keys", {}))
        terminal_keys.update({
            key: record["status"]
            for key, record in orders.items()
            if isinstance(record, dict)
            and record.get("status") in {"completed", "cancelled", "refunded"}
            and not record.get("reservation")
        })
        save_json(
            FP_ORDERS_FILE,
            {**data, "orders": {}, "terminal_order_keys": terminal_keys},
        )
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
        доступные_наборы, _ = count_available_sets(cache_data)
        risk_result, risk_preview = оценить_выдачу_в_пробном_режиме(
            open_orders[0],
            ссылка_проверена=bool(buyer_input.get("has_trade_url")),
            авторизован=True,
            доступные_наборы=доступные_наборы,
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
        effective_cache = apply_reserved_assets_to_cache(
            cache,
            orders=orders,
            vouchers=load_json(DB_FILE, {"admin_id": None, "vouchers": {}}).get("vouchers", {}),
        )
        available_sets, _details = count_available_sets(effective_cache)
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

    bot.send_message(message.chat.id, "\n".join(lines[:32]))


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
    lines = ["📋 **Последние заказы FunPay**"]
    markup = types.InlineKeyboardMarkup(row_width=1)
    for item in orders[:10]:
        number = item.get("funpay_order_number") or item.get("key")
        lines.append(
            f"• `{number}` — {item.get('sets_total')} сет., "
            f"{item.get('status')}, данные: {item.get('input_kind') or 'нет'}\n"
            f"  ключ: `{item.get('key')}`"
        )
        key = str(item.get("key") or "")
        if key and len(key) <= 48:
            markup.add(types.InlineKeyboardButton(f"🔎 Открыть {number}", callback_data=f"fporder:{key}"))
    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="Markdown", reply_markup=markup)


_funpay_order_card_text = карточка_заказа


def _funpay_order_card_markup(order_key):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("🔎 Проверить Steam", callback_data=f"fporder_steam:{order_key}"),
        types.InlineKeyboardButton("🔄 Обновить карточку", callback_data=f"fporder:{order_key}"),
    )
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
    if not call.message or call.message.chat.id != db.get("admin_id") or call.from_user.id != db.get("admin_id"):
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
    if not call.message or call.message.chat.id != db.get("admin_id") or call.from_user.id != db.get("admin_id"):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    bot.answer_callback_query(call.id, "Проверяю Steam в режиме только чтения.")
    steam_offers_status_cmd(call.message)


@bot.message_handler(commands=["fpofferresolve"])
def funpay_offer_resolve_cmd(message):
    """Manually reconcile an offer only after its real status was checked in Steam."""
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
    if len(parts) != 3 or parts[2].lower() not in {"accepted", "returned"}:
        bot.send_message(
            message.chat.id,
            "Использование: /fpofferresolve КЛЮЧ accepted|returned\n"
            "Команда допустима только после ручной проверки истории предложения в Steam."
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
            "offer_sent", "offer_pending_confirmation", "delivery_uncertain"
        }:
            bot.send_message(message.chat.id, "❌ У заказа нет предложения, которое нужно сверить.")
            return
        if resolution == "accepted":
            record["reservation"] = None
            record["status"] = "completed"
            record["resolved_at"] = int(time.time())
            record.setdefault("notes", []).append(
                "Администратор подтвердил принятие предложения в Steam."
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
        if record.get("status") in {"sending", "delivery_uncertain", "offer_sent", "offer_pending_confirmation", "completed"} or record.get("steam_trade_offer_id"):
            bot.send_message(
                message.chat.id,
                "❌ У заказа есть или могло быть создано предложение Steam. Используй /fpofferresolve КЛЮЧ accepted|returned после проверки истории Steam."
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
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return
    config = load_json(FP_CONFIG_FILE, {})
    key = str(config.get("golden_key", "")).strip()
    if key:
        masked = key[:4] + "…" + key[-4:] if len(key) > 10 else "••••••"
        status = f"🟢 Ключ FunPay сохранён: `{masked}`"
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
    if (
        not message.chat
        or message.chat.type != "private"
        or message.chat.id != db.get("admin_id")
        or not message.from_user
        or message.from_user.id != db.get("admin_id")
    ):
        return

    ok, check_message = funpay_ping_and_raise(raise_lots=False)
    cfg = load_json(FP_CONFIG_FILE, {})
    golden_key_configured = bool(str(cfg.get("golden_key", "")).strip())

    if ok:
        connection_detail = "Подключение FunPay подтверждено."
    elif not golden_key_configured:
        connection_detail = "Ключ FunPay не настроен. Задать его можно отдельной административной командой /fp_set_key."
    else:
        connection_detail = str(check_message or fp_state.get("error") or "Не удалось подтвердить подключение.")[:300]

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
    if len(parts) > 1 and parts[1].strip().lower() != "status":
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

    доступен, результат = проверить_доступность_asf()
    if доступен:
        текст = "🟢 ASF доступен через IPC.\\n\\n" + str(результат)[:1200]
    else:
        текст = "🔴 ASF недоступен через IPC.\\n\\n" + str(результат)[:1200]

    bot.send_message(
        message.chat.id,
        текст,
        reply_markup=build_admin_keyboard(),
    )


@bot.message_handler(commands=["fp_set_key"])
def set_fp_key(message):
    """Explicit admin-only Golden Key configuration; never raises lots."""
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
    if len(parts) < 2 or not parts[1].strip():
        bot.send_message(
            message.chat.id,
            "Использование: `/fp_set_key ТВОЙ_GOLDEN_KEY`. "
            "Команда изменяет только сохранённый Golden Key.",
            parse_mode="Markdown",
        )
        return

    key = parts[1].strip()
    config = load_json(FP_CONFIG_FILE, {})
    config["golden_key"] = key
    # The safety gate remains owned by startup migration; key configuration
    # must not reset raise throttling or trigger a lot-raise request.
    save_json(FP_CONFIG_FILE, config)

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
        bot.send_message(message.chat.id, f"⚠️ Golden Key сохранён, но подключение не подтверждено: {msg}")

def build_funpay_dashboard_text():
    """Build a read-only owner dashboard; never triggers delivery or lot raising."""
    policy = get_funpay_delivery_policy()
    with funpay_orders_lock:
        orders = list(load_funpay_orders()["orders"].values())

    counts = {}
    for order in orders:
        status = str(order.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1

    cache = load_json(CACHE_FILE, {})
    available_sets, _ = count_available_sets(cache) if cache else (0, [])
    reserved = sum(1 for order in orders if order.get("reservation"))
    pending = sum(1 for order in orders if order.get("status") in {"awaiting_input", "input_received", "reserved", "retry_required"})
    review = sum(counts.get(status, 0) for status in {"review", "delivery_uncertain"})
    offers_sent = counts.get("offer_sent", 0)
    offers_pending_confirmation = counts.get("offer_pending_confirmation", 0)
    completed = counts.get("completed", 0)
    cancelled = counts.get("cancelled", 0)
    mode = policy.get("input_mode", "both")
    mode_label = {"file": "📎 Текстовый файл", "chat": "💬 Чат", "both": "💬 Чат + 📎 текстовый файл", "chat_only": "💬 Чат + 📎 текстовый файл"}.get(mode, mode)

    return (
        "📊 <b>ПАНЕЛЬ FUNPAY</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📡 Подключение: <b>{'🟢 онлайн' if fp_state.get('online') else '🔴 не подключён'}</b>\n"
        f"🕒 Последний пинг: <code>{html.escape(str(fp_state.get('last_ping', 'Никогда')))}</code>\n"
        f"📦 Доступно полных сетов в кэше: <b>{available_sets}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🧾 Всего заказов в журнале: <b>{len(orders)}</b>\n"
        f"⏳ Ожидают данные: <b>{pending}</b>\n"
        f"📌 Зарезервировано заказов: <b>{reserved}</b>\n"
        f"🛡 Требуют проверки: <b>{review}</b>\n"
        f"📤 Steam-предложений создано: <b>{offers_sent}</b>\n"
        f"🕒 Ожидают подтверждения ASF: <b>{offers_pending_confirmation}</b>\n"
        f"✅ Сделки вручную подтверждены: <b>{completed}</b>\n"
        f"🚫 Отменены: <b>{cancelled}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📨 Приём ссылки: <b>{html.escape(mode_label)}</b>\n"
        f"🚦 Автовыдача по чату/текстовому файлу: <b>{'ВКЛЮЧЕНА' if policy.get('auto_delivery') else 'ВЫКЛЮЧЕНА'}</b>\n"
        "🔒 Проверка домена, формата файла, уникальности заказа и дублей: <b>АКТИВНА</b>\n"
        + (f"⚠️ Последняя ошибка: <code>{html.escape(str(fp_state.get('error'))[:250])}</code>\n" if fp_state.get("error") else "")
        + "\n<i>Это информационная панель. Открытие не запускает выдачу и не меняет настройки.</i>"
    )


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
    cfg = load_json(FP_CONFIG_FILE, {})
    cfg["auto_delivery_funpay"] = not (cfg.get("auto_delivery_funpay", False) is True)
    save_json(FP_CONFIG_FILE, cfg)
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
    cfg = load_json(FP_CONFIG_FILE, {})
    cfg["allow_chat_trade_url"] = not (cfg.get("allow_chat_trade_url", True) is True)
    save_json(FP_CONFIG_FILE, cfg)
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
            number = html.escape(str(item.get("funpay_order_number") or item.get("key") or "без номера"))
            status = html.escape(str(item.get("status", "unknown")))
            kind = html.escape(str(item.get("input_kind") or "данные не получены"))
            lines.append(
                f"• <b>{number}</b> — {int(item.get('sets_total', 0) or 0)} сет. — {status}\n"
                f"  Вход: {kind}"
            )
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
    status_icon = "🟢 ОНЛАЙН АКТИВЕН" if fp_state["online"] else "🔴 НЕ ПОДКЛЮЧЕН"
    auto_status = "ВКЛЮЧЕН 🟢" if is_autostart_enabled() else "ВЫКЛЮЧЕН 🔴"
    cfg = load_json(FP_CONFIG_FILE, {})
    golden_key_configured = bool(str(cfg.get("golden_key", "")).strip())
    if fp_state.get("error"):
        connection_detail = str(fp_state["error"])[:300]
    elif not golden_key_configured:
        connection_detail = "Ключ FunPay не настроен. Для подключения задай Golden Key отдельной командой /fp_set_key."
    elif not fp_state.get("online"):
        connection_detail = "Ключ сохранён, но соединение ещё не подтверждено. Проверь статус командой /fp_status или /fp status."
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
        or call.message.chat.id != db.get("admin_id")
        or not call.from_user
        or call.from_user.id != db.get("admin_id")
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    parts = call.data.split("_", 2)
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
        bot.send_message(message.chat.id, f"⚠️ {err}")
        return
    total_sets, details = count_available_sets(cache_data)
    lines = ["✅ **Кэш успешно обновлен!**", f"Всего карточек: **{cache_data['total_cards']} шт.**", f"Готовых полных сетов: **{total_sets} шт.**\n"]
    for g_name, u_cnt, s_cnt in details:
        lines.append(f"• **{g_name}** ({u_cnt} карт): `{s_cnt} сет.`")
    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="Markdown")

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
            catalog_lines.append(
                f"• Каталог <b>{html.escape(product.name)}</b> "
                f"<code>{html.escape(product.product_id)}</code>: "
                f"локальное количество {product.quantity}{threshold_text}"
            )
        if len(products) > 20:
            catalog_lines.append(f"… и ещё {len(products) - 20} товаров каталога")
    except (OSError, TypeError, ValueError):
        catalog_lines = ["⚠️ Универсальный каталог заблокирован: файл или пороги повреждены."]

    if not cache_data:
        lines = ["⚠️ Кэш Steam еще не создан.", "", "📚 <b>Универсальный каталог</b>"]
        lines.extend(catalog_lines or ["Каталог пуст."])
        bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML")
        return
    try:
        total_sets, details = count_available_sets(cache_data)
    except (AttributeError, TypeError, ValueError):
        lines = [
            "⚠️ <b>Кэш Steam заблокирован</b>: структура повреждена или неполна.",
            "Изменения склада, кодов и выдача не выполнялись.",
            "",
            "📚 <b>Универсальный каталог</b>",
        ]
        lines.extend(catalog_lines or ["Каталог пуст."])
        bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML")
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
        bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML")
        return
    fp_1 = sum(1 for v in vouchers.values() if v.get("platform", "funpay") == "funpay" and v.get("sets") == 1 and not v.get("used") and not v.get("sent_to_fp"))
    fp_5 = sum(1 for v in vouchers.values() if v.get("platform", "funpay") == "funpay" and v.get("sets") == 5 and not v.get("used") and not v.get("sent_to_fp"))
    pl_1 = sum(1 for v in vouchers.values() if v.get("platform") == "playerok" and v.get("sets") == 1 and not v.get("used"))
    pl_5 = sum(1 for v in vouchers.values() if v.get("platform") == "playerok" and v.get("sets") == 5 and not v.get("used"))

    lines = [
        "📊 <b>Сводка склада и пулов кодов</b>",
        f"📦 Полных сетов в кэше Steam: <b>{total_sets} шт.</b>",
        f"🟢 Свободных кодов <b>FunPay</b>: <code>{fp_1} шт.</code> (по 1 сету) | <code>{fp_5} шт.</code> (по 5 сетов)",
        f"🔵 Свободных кодов <b>Playerok</b>: <code>{pl_1} шт.</code> (по 1 сету) | <code>{pl_5} шт.</code> (по 5 сетов)"
    ]
    for g_name, u_cnt, s_cnt in details:
        lines.append(f"• <b>{html.escape(str(g_name))}</b> ({u_cnt} карт): <code>{s_cnt} сет.</code>")
    lines.extend(["", "📚 <b>Универсальный каталог</b>"])
    lines.extend(catalog_lines or ["Каталог пуст."])
    lines.append("ℹ️ Read-only: склад, коды, цены и пороги не изменялись.")
    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="HTML")


@bot.message_handler(commands=["stock_status"])
def stock_status_cmd(message):
    """Показать read-only сводку склада и пулов кодов из локальных данных."""
    handle_show_cache(message)


@bot.message_handler(func=lambda m: m.text in [
    "🟢 Коды FunPay (1 сет)", "🟢 Коды FunPay (5 сетов)",
    "🔵 Коды Playerok (1 сет)", "🔵 Коды Playerok (5 сетов)"
])
def gen_codes_formatted(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if message.chat.id != db["admin_id"]:
        return

    is_playerok = "Playerok" in message.text
    platform_tag = "playerok" if is_playerok else "funpay"
    sets_count = 1 if "1 сет" in message.text else 5
    count_to_gen = 5 if is_playerok else 10

    ready_lines = []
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
            ready_lines.append(
                f"Ваш пин-код ({sets_count} полн. сет): {code} | Для мгновенного получения карточек (24/7) введите этот код и вашу трейд-ссылку в нашем боте автовыдачи (поиск в TG: @{BOT_USERNAME}), либо просто напишите вашу трейд-ссылку сюда в чат заказа!"
            )
        else:
            ready_lines.append(f"{code}")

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

@bot.message_handler(func=lambda m: True)
def handle_all_messages(message):
    global restart_requested
    text = (message.text or "").strip()
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})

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
        try:
            prompt, product = draft.advance(text)
            if product is None:
                bot.send_message(message.chat.id, prompt)
            else:
                with catalog_lock:
                    products = load_catalog(PRODUCTS_FILE)
                    save_catalog(PRODUCTS_FILE, upsert_product(products, product))
                audit_ok = _append_catalog_audit("add", product.product_id, message.from_user.id, {"source": "wizard"})
                catalog_wizard_drafts.pop(message.chat.id, None)
                warning = "" if audit_ok else " ⚠️ Журнал каталога недоступен."
                bot.send_message(message.chat.id, f"✅ Товар <code>{html.escape(product.product_id)}</code> добавлен в локальный каталог. Покупка, импорт, оплата и выдача не выполнялись.{warning}", reply_markup=build_admin_keyboard(), parse_mode="HTML")
        except (ValueError, ArithmeticError):
            bot.send_message(message.chat.id, "⚠️ Значение не принято. Исправь его и отправь снова; этап не изменён.")
        return

    # Admin-only Steam login flow. Passwords are never intentionally persisted or logged.
    if message.chat.id == db.get("admin_id") and message.from_user and message.from_user.id == db.get("admin_id") and message.chat.type == "private":
        if message.chat.id in pending_steam_password_admin:
            if text == "/cancel":
                pending_steam_password_admin.discard(message.chat.id)
                bot.send_message(message.chat.id, "Авторизация отменена.", reply_markup=build_admin_keyboard())
                return
            pending_steam_password_admin.discard(message.chat.id)
            try:
                bot.delete_message(message.chat.id, message.message_id)
            except Exception:
                logging.info("Could not delete Steam password message from Telegram chat.")
            status_msg = bot.send_message(message.chat.id, "⏳ Проверяю пароль и подтверждение Steam Guard. Сообщение с паролем удалено, если Telegram разрешил удаление.")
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
            playerok_configured = bool(os.getenv("PLAYEROK_TOKEN", "").strip())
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
            status_snapshot = собрать_снимок([
                КомпонентСостояния("FunPay", Состояние.ОК if fp_state.get("online") else Состояние.НЕИЗВЕСТНО),
                КомпонентСостояния("Steam", Состояние.ОК if steam_session_valid else Состояние.ПРЕДУПРЕЖДЕНИЕ),
                КомпонентСостояния("Telegram", Состояние.ОК),
                КомпонентСостояния("склад", Состояние.ОК if os.path.exists(CACHE_FILE) else Состояние.НЕИЗВЕСТНО),
                КомпонентСостояния("заказы", Состояние.ОК),
                КомпонентСостояния("внешние API", Состояние.ОК if playerok_configured else Состояние.ПРЕДУПРЕЖДЕНИЕ),
            ])
            diagnostics = (
                "🔎 <b>Диагностика</b>\n"
                f"Общий статус: <code>{html.escape(status_snapshot.состояние.value)}</code>\n"
                f"Версия программы: <code>{html.escape(revision_text)}</code>\n"
                f"Steam: {steam_status}; "
                f"логин {'задан' if STEAM_LOGIN else 'не задан'}, ID {'задан' if STEAM_ID else 'не задан'}\n"
                f"Кэш склада: {cache_status}\n"
                f"FunPay: {'онлайн' if fp_state.get('online') else 'не подтверждён'}; "
                f"{'ключ настроен' if str(cfg.get('golden_key', '')).strip() else 'ключ не задан'}\n"
                f"Playerok: {'токен задан' if playerok_configured else 'не настроен'}\n"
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
                bot.send_message(message.chat.id, f"✅ Ответ отправлен на FunPay!\nВаше сообщение: {text}")
            else:
                bot.send_message(message.chat.id, f"❌ Не удалось отправить: {res_msg}\nРежим ответа оставлен включенным; можно повторить сообщение или отправить /cancel.")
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
    # This guard also covers direct "py bot.py" launches, outside start.bat.
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    create_mutex.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_bool
    ctypes.set_last_error(0)
    handle = create_mutex(None, True, "Local\\CardBotPythonTelegramPolling")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle


def run_bot():
    """Start the singleton polling process; importing bot.py remains side-effect free."""
    global _instance_mutex
    _instance_mutex = acquire_python_instance_mutex()
    if _instance_mutex is None:
        logging.error("Повторный запуск пропущен: уже работает другой экземпляр Telegram-бота.")
        raise SystemExit(23)
    try:
        validate_required_handlers(bot.message_handlers)
        HeartbeatService(
            HEARTBEAT_FILE,
            get_installed_revision,
            logger=logging.getLogger(__name__),
        ).start()
        threading.Thread(target=funpay_background_worker, daemon=True).start()
        start_playerok_monitor()
        bot.infinity_polling(timeout=45, skip_pending=False)
        if restart_requested:
            raise SystemExit(43 if update_restart_requested else 42)
    finally:
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool
        kernel32.CloseHandle(_instance_mutex)


if __name__ == "__main__":
    run_bot()
