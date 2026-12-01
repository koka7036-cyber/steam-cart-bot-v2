import os
import sys
import hashlib
import re
import html
import json
import logging
import time
import base64
import random
import string
import tempfile
import threading
import uuid
import urllib.parse
import requests
import rsa
import telebot
from telebot import types, apihelper
from runtime_paths import resolve_runtime_paths, runtime_instance_mutex_name
from steam_accounts import (
    LEGACY_ACCOUNT_ID,
    account_cache_name,
    account_session_path,
    bind_legacy_reservations,
    cache_binding_error,
    cookie_steam_id,
    is_account_cache_name,
    is_valid_account_id,
    mask_steam_id,
    normalize_accounts_state,
    normalize_steam_id,
    session_mismatch_error,
)
from steam_inventory import (
    SteamInventoryPaginationError,
    SteamInventoryRateLimitError,
    collect_inventory_pages,
    complete_inventory_catalog,
    game_catalog_verified,
    SteamCardCatalogError,
)
from steam_guard import SteamGuardMafileError, steam_guard_code_from_mafile
from delivery_lifecycle import (
    begin_delivery_attempt,
    complete_delivery_attempt,
    recover_interrupted_delivery,
)
from delivery_reconciliation import (
    DeliveryReconciliationError,
    requires_order_reconciliation,
    is_reconciliation_admin,
    list_unresolved_deliveries,
    reconcile_delivery,
)
from asset_release import (
    AssetReleaseError,
    build_asset_release_updates,
    preview_asset_release,
)
from asset_release_transactions import (
    AssetReleaseRecoveryAudit,
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from shared_storage_lock import InterProcessFileLock, SharedThreadLock
from operation_guard import OperationBlockedError, require_production_operation

# Redirected Windows consoles may use CP1251; diagnostic symbols must not
# interrupt authentication or delivery. Keep the selected encoding intact.
for _console_stream in (sys.stdout, sys.stderr):
    if hasattr(_console_stream, "reconfigure"):
        _console_stream.reconfigure(errors="backslashreplace")

# --- КОНФИГУРАЦИЯ ---
TG_TOKEN = os.getenv("TG_TOKEN", "")
TG_ADMIN_ID = os.getenv("TG_ADMIN_ID", "").strip()
STEAM_ID = os.getenv("STEAM_ID", "")
STEAM_LOGIN = os.getenv("STEAM_LOGIN", "")
STEAM_PASSWORD = os.getenv("STEAM_PASSWORD", "")
ASF_IPC_URL = "http://127.0.0.1:1242/Api/Command"
ASF_BOTS_URL = "http://127.0.0.1:1242/Api/Bot/ASF"

# Telegram polling and bot API calls are external network operations too.
require_production_operation("Telegram bot startup")

BASE_DIR, DATA_DIR = resolve_runtime_paths(__file__, os.getenv("CARDBOT_DATA_DIR") or None)
SHARED_DATA_LOCK = InterProcessFileLock(
    os.path.join(DATA_DIR, ".steam-cart-bot.lock"),
    timeout=15.0,
)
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
REG_RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_APP_NAME = "CardBotFarmAutostart"

DB_FILE = os.path.join(DATA_DIR, "vouchers.json")
CACHE_FILE = os.path.join(DATA_DIR, "inventory_cache.json")
SESSION_FILE = os.path.join(DATA_DIR, "steam_session.json")
STEAM_ACCOUNTS_FILE = os.path.join(DATA_DIR, "steam_accounts.json")
STEAM_SESSIONS_DIR = os.path.join(DATA_DIR, "steam_sessions")
FP_CONFIG_FILE = os.path.join(DATA_DIR, "funpay_config.json")
FP_ORDERS_FILE = os.path.join(DATA_DIR, "funpay_orders.json")
PLAYEROK_ORDERS_FILE = os.path.join(DATA_DIR, "playerok_orders.json")
ASSET_RELEASE_JOURNAL = AssetReleaseTransactionJournal(
    DATA_DIR,
    allowed_targets={
        os.path.basename(FP_ORDERS_FILE),
        os.path.basename(CACHE_FILE),
        os.path.basename(DB_FILE),
    },
    lock=SHARED_DATA_LOCK,
    allow_account_caches=True,
)
ASSET_RELEASE_RECOVERY_AUDIT = AssetReleaseRecoveryAudit(
    DATA_DIR,
    lock=SHARED_DATA_LOCK,
)

if not TG_TOKEN:
    raise RuntimeError("Установи переменную окружения TG_TOKEN перед запуском бота.")

# Refresh the requests session periodically; this prevents stale idle Telegram HTTP sessions.
apihelper.SESSION_TIME_TO_LIVE = 5 * 60

bot = telebot.TeleBot(TG_TOKEN)

def load_json(filename, default):
    with SHARED_DATA_LOCK:
        ASSET_RELEASE_JOURNAL.recover_pending()
        try:
            with open(filename, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            logging.error(
                "Could not load JSON file %s (%s).",
                os.path.basename(filename),
                type(exc).__name__,
            )
            raise

def save_json(filename, data):
    with SHARED_DATA_LOCK:
        ASSET_RELEASE_JOURNAL.recover_pending()
        target = os.path.abspath(filename)
        wal_targets = {
            os.path.normcase(os.path.abspath(FP_ORDERS_FILE)): os.path.basename(
                FP_ORDERS_FILE
            ),
            os.path.normcase(os.path.abspath(CACHE_FILE)): os.path.basename(CACHE_FILE),
            os.path.normcase(os.path.abspath(DB_FILE)): os.path.basename(DB_FILE),
        }
        wal_target = wal_targets.get(os.path.normcase(target))
        if (
            wal_target is None
            and os.path.normcase(os.path.dirname(target)) == os.path.normcase(os.path.abspath(DATA_DIR))
            and is_account_cache_name(os.path.basename(target))
        ):
            wal_target = os.path.basename(target)
        if wal_target is not None:
            ASSET_RELEASE_JOURNAL.commit(
                uuid.uuid4().hex,
                {wal_target: data},
            )
            return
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


def update_funpay_config(updates=None, mapping_updates=None):
    """Merge a small FunPay config update without overwriting concurrent fields."""
    with SHARED_DATA_LOCK:
        config = load_json(FP_CONFIG_FILE, {})
        for key, value in (updates or {}).items():
            config[key] = value
        for field, values in (mapping_updates or {}).items():
            existing = config.get(field)
            merged = dict(existing) if isinstance(existing, dict) else {}
            merged.update(values)
            config[field] = merged
        save_json(FP_CONFIG_FILE, config)
        return config


logging.basicConfig(
    filename=os.path.join(DATA_DIR, "bot_errors.log"),
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    encoding="utf-8"
)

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
        match = re.search(r"(CURRENT|UPDATE_AVAILABLE):([0-9a-f]{40})", output)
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

        if not match:
            bot.edit_message_text(
                "⚠️ GitHub ответил, но версия не распознана. Проверь update_bot.log.",
                chat_id,
                status_message_id,
            )
            return

        state, remote_sha = match.groups()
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
            "🆕 Доступно обновление бота.\n"
            "Новая версия main: " + remote_sha[:12] + "\n\n"
            "Перед установкой файлы будут проверены и сохранены в резервную копию. "
            "После обновления бот перезапустится. Продолжить?",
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
            pass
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
            pass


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
            pass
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
            pass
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
delivery_lock = SharedThreadLock(SHARED_DATA_LOCK)
funpay_orders_lock = SharedThreadLock(SHARED_DATA_LOCK)
pending_funpay_reconciliations = {}
pending_funpay_reconciliations_lock = threading.Lock()
pending_funpay_asset_releases = {}
pending_funpay_asset_releases_lock = threading.Lock()
pending_funpay_input_selections = {}
pending_funpay_input_selections_lock = threading.Lock()
delivery_transport_condition = threading.Condition()
delivery_transports_stopping = False
active_delivery_transports = 0
playerok_orders_lock = SharedThreadLock(SHARED_DATA_LOCK)
playerok_monitor = None

def get_fp_session():
    try:
        require_production_operation("FunPay API access")
    except OperationBlockedError as exc:
        return None, None, str(exc)

    cfg = load_json(FP_CONFIG_FILE, {"golden_key": ""})
    golden_key = cfg.get("golden_key", "").strip()
    if not golden_key:
        return None, None, "Не задан golden_key. Настрой его локально в funpay_config.json."

    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    })
    s.cookies.set("golden_key", golden_key, domain="funpay.com")
    if fp_state.get("phpsessid"):
        s.cookies.set("PHPSESSID", fp_state["phpsessid"], domain="funpay.com")
    return s, cfg, None


def begin_delivery_transport():
    global active_delivery_transports
    with delivery_transport_condition:
        if delivery_transports_stopping:
            return False
        active_delivery_transports += 1
        return True


def finish_delivery_transport():
    global active_delivery_transports
    with delivery_transport_condition:
        if active_delivery_transports <= 0:
            raise RuntimeError("Delivery transport activity counter is unbalanced.")
        active_delivery_transports -= 1
        if active_delivery_transports == 0:
            delivery_transport_condition.notify_all()


def stop_accepting_delivery_transports():
    global delivery_transports_stopping
    with delivery_transport_condition:
        delivery_transports_stopping = True


def wait_for_delivery_transports():
    with delivery_transport_condition:
        while active_delivery_transports:
            delivery_transport_condition.wait()


def funpay_ping_and_raise(force_raise=False):
    try:
        require_production_operation("FunPay API access")
    except OperationBlockedError as exc:
        fp_state["error"] = str(exc)
        return False, str(exc)

    try:
        s, cfg, err = get_fp_session()
    except Exception as exc:
        fp_state["online"] = False
        fp_state["error"] = f"Ошибка подготовки сессии FunPay: {type(exc).__name__}"
        return False, fp_state["error"]
    if err:
        fp_state["online"] = False
        fp_state["error"] = err
        return False, err

    connection_confirmed = False
    try:
        r = s.get("https://funpay.com/", timeout=15)
        match = re.search(r'data-app-data="([^"]+)"', r.text)
        if not match:
            fp_state["online"] = False
            fp_state["error"] = "Не удалось прочитать FunPay."
            return False, fp_state["error"]

        app_data = json.loads(html.unescape(match.group(1)))
        raw_user_id = app_data.get("userId") if isinstance(app_data, dict) else None
        user_id_text = str(raw_user_id)
        if not re.fullmatch(r"[0-9]{1,20}", user_id_text) or int(user_id_text) <= 0:
            fp_state["online"] = False
            fp_state["error"] = "Неверный или устаревший golden_key!"
            return False, fp_state["error"]

        user_id = int(user_id_text)
        csrf_token = app_data.get("csrf-token", "")
        if "PHPSESSID" in s.cookies:
            fp_state["phpsessid"] = s.cookies["PHPSESSID"]

        connection_confirmed = True
        fp_state["online"] = True
        fp_state["user_id"] = user_id
        fp_state["csrf_token"] = csrf_token
        fp_state["last_ping"] = time.strftime("%H:%M:%S")
        fp_state["error"] = None

        if cfg.get("auto_raise_funpay") is not True:
            fp_state["last_raise"] = "Автоподнятие выключено"
            return True, f"Онлайн активен (ID: {user_id})"

        # Throttle attempts separately from confirmed successful raises. A failed or
        # empty attempt must never be reported as a successful raise.
        last_raise_ts = float(cfg.get("last_raise_ts", 0) or 0)
        last_raise_attempt_ts = float(cfg.get("last_raise_attempt_ts", last_raise_ts) or 0)
        if force_raise or (time.time() - last_raise_attempt_ts >= 14400):
            # Record the attempt before network calls so outages cannot trigger a
            # raise request every 15 seconds from the background polling loop.
            attempt_time = time.time()
            cfg["last_raise_attempt_ts"] = attempt_time
            update_funpay_config({"last_raise_attempt_ts": attempt_time})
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
                update_funpay_config(
                    {
                        "last_raise_ts": cfg["last_raise_ts"]
                    } if "last_raise_ts" in cfg else {}
                )

        return True, f"Онлайн активен (ID: {user_id})"
    except Exception as e:
        fp_state["online"] = connection_confirmed
        fp_state["error"] = f"Ошибка связи с FunPay: {type(e).__name__}"
        return False, fp_state["error"]

def send_funpay_chat_message(node_id, text):
    try:
        require_production_operation("FunPay chat message")
    except OperationBlockedError as exc:
        return False, str(exc)

    # The account has received a moderation warning. This integration can only
    # send ordinary support text: it must never become a channel for directing
    # a buyer to an external site, messenger, or delivery flow.
    if re.search(r"(?:https?://|www\.|t\.me|telegram|discord|steamcommunity)", text or "", re.IGNORECASE):
        return False, "Отправка ссылок во внешний сервис через FunPay заблокирована защитой модерации."
    s, _, err = get_fp_session()
    if err:
        return False, err

    try:
        r = s.get(f"https://funpay.com/chat/?node={node_id}", timeout=15)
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
            update_funpay_config(
                mapping_updates={"seen_msgs": {str(node_id): f"me:{text}"}}
            )
            return True, "Сообщение доставлено!"
        return False, "FunPay не подтвердил отправку."
    except Exception as e:
        logging.warning("Ошибка отправки сообщения в FunPay (%s)", type(e).__name__)
        return False, "Не удалось подтвердить отправку сообщения в FunPay."

from order_parser import detect_order_sets_and_quantity, is_funpay_refund_notification, is_paid_order_notification
from funpay_orders import (FunPayOrderLedgerError, _validate_funpay_order_ledger, compact_funpay_text, decode_text_attachment, download_text_attachment, extract_order_number, extract_steam_trade_url, extract_text_attachment_href, filter_reserved_assets, find_open_order_for_chat, funpay_cold_start_blockers, funpay_input_signature, inventory_cache_freshness_error, load_funpay_order_ledger, load_voucher_database as load_persisted_voucher_database, mark_input_received, open_orders_for_chat, parse_funpay_history_payload, register_payment, message_signature, reserved_asset_owners, restore_reserved_assets, summarize_funpay_chat_diagnostics, voucher_redemption_block_reason, voucher_reset_block_reason)
from sales_analytics import summarize_sales
from littlefox_supplier import LittleFoxApiError, LittleFoxClient
from gengine_supplier import GEngineApiError, GEngineClient
from playerok_orders import (
    _safe_id as safe_playerok_id,
    active_orders_for_chat,
    load_orders as load_playerok_orders,
    mark_trade_url_received,
    remember_unmatched_trade_message,
    save_orders as save_playerok_orders,
    summarize_orders,
    upsert_deal,
)
from playerok_monitor import PlayerokMonitor


def load_funpay_orders():
    with SHARED_DATA_LOCK:
        try:
            ASSET_RELEASE_JOURNAL.recover_pending()
            return load_funpay_order_ledger(
                FP_ORDERS_FILE,
                legacy_state_paths=(
                    DB_FILE,
                    CACHE_FILE,
                    SESSION_FILE,
                    PLAYEROK_ORDERS_FILE,
                ),
                initialize=lambda initial: ASSET_RELEASE_JOURNAL.commit(
                    uuid.uuid4().hex,
                    {os.path.basename(FP_ORDERS_FILE): initial},
                ),
            )
        except FunPayOrderLedgerError as exc:
            logging.error(
                "FunPay order ledger is unavailable; operations requiring order history are blocked: %s",
                exc,
            )
            raise


def load_voucher_database():
    """Read the voucher database strictly so corruption cannot enable replay."""
    with SHARED_DATA_LOCK:
        try:
            ASSET_RELEASE_JOURNAL.recover_pending()
            return load_persisted_voucher_database(
                DB_FILE,
                legacy_state_paths=(
                    CACHE_FILE,
                    SESSION_FILE,
                    PLAYEROK_ORDERS_FILE,
                ),
                initialize=lambda initial: ASSET_RELEASE_JOURNAL.commit(
                    uuid.uuid4().hex,
                    {os.path.basename(DB_FILE): initial},
                ),
            )
        except FunPayOrderLedgerError as exc:
            logging.error(
                "Voucher database is unavailable; delivery operations are blocked: %s",
                exc,
            )
            raise


def load_voucher_reservations():
    """Read voucher reservations strictly so a damaged database cannot free stock."""
    return load_voucher_database().get("vouchers", {})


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
    with SHARED_DATA_LOCK:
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
            if recover_interrupted_delivery(
                record, state_field="status", uncertain_state="delivery_uncertain"
            ):
                changed_keys.append(key)
        if changed_keys:
            save_json(FP_ORDERS_FILE, data)

    with delivery_lock:
        db = load_voucher_database()
        voucher_changes = False
        for code, voucher in db.get("vouchers", {}).items():
            if recover_interrupted_delivery(
                voucher, state_field="delivery_state", uncertain_state="uncertain"
            ):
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


def restore_reservation_to_cache(reservation, ledger_data, owner_key):
    with SHARED_DATA_LOCK:
        return _restore_reservation_to_cache_locked(reservation, ledger_data, owner_key)


def _restore_reservation_to_cache_locked(reservation, ledger_data, owner_key):
    """Validate a complete reservation and return its staged cache, without writing."""
    try:
        current_ledger = load_funpay_orders()
    except FunPayOrderLedgerError as exc:
        logging.error("Refusing to restore reservation without a verified current ledger: %s", exc)
        return None
    current_orders = current_ledger.get("orders")
    supplied_orders = ledger_data.get("orders") if isinstance(ledger_data, dict) else None
    supplied_record = supplied_orders.get(owner_key) if isinstance(supplied_orders, dict) else None
    current_record = current_orders.get(owner_key) if isinstance(current_orders, dict) else None
    if (
        not isinstance(supplied_record, dict)
        or not isinstance(current_record, dict)
        or supplied_record.get("reservation") != current_record.get("reservation")
    ):
        logging.error("Refusing to restore a stale or changed FunPay reservation.")
        return None
    orders = current_orders
    if not isinstance(orders, dict) or owner_key not in orders:
        logging.error("Refusing to restore a reservation without its verified FunPay ledger.")
        return None
    reservation_ids = reservation.get("asset_ids") if isinstance(reservation, dict) else None
    if not isinstance(reservation_ids, list):
        return None
    try:
        other_owners = reserved_asset_owners(
            {key: record for key, record in orders.items() if key != owner_key},
            load_voucher_reservations(),
        )
    except FunPayOrderLedgerError as exc:
        logging.error("Refusing to restore reservation while asset ownership is unclear: %s", exc)
        return None
    if {str(asset_id) for asset_id in reservation_ids} & set(other_owners):
        logging.error("Refusing to restore a Steam asset held by another active reservation.")
        return None

    with delivery_lock:
        cache, _cache_path, cache_error = load_verified_inventory_cache()
        if cache_error or not reservation_matches_cache(reservation, cache):
            logging.error("Refusing to restore a reservation to an unverified or unrelated cache.")
            return None
        restored_cache = restore_reserved_assets(cache, reservation)
        if restored_cache is None:
            logging.error(
                "Refusing to restore malformed/incomplete FunPay reservation; cache unchanged."
            )
            return None
    return restored_cache


def reserve_funpay_order(record, ledger_data):
    """Atomically reserve exact asset IDs in the ledger and the inventory cache."""
    orders = ledger_data.get("orders") if isinstance(ledger_data, dict) else None
    if not isinstance(orders, dict) or not any(
        existing_record is record for existing_record in orders.values()
    ):
        raise FunPayOrderLedgerError(
            "Нельзя создать резерв без записи в проверенном журнале FunPay."
        )
    with delivery_lock:
        _validate_funpay_order_ledger(ledger_data)
        if load_funpay_orders() != ledger_data:
            raise FunPayOrderLedgerError(
                "Журнал FunPay изменился до создания резерва; операция остановлена."
            )
        if record.get("reservation"):
            return True, "Резерв уже существует."
        if (
            record.get("status") not in {"awaiting_input", "input_received", "review"}
            or record.get("delivery_attempt_id")
            or record.get("steam_trade_offer_id")
            or record.get("funpay_refunded")
            or record.get("buyer_identity_conflict")
        ):
            return False, "Состояние заказа не позволяет безопасно создать резерв."
        asset_ids, cache_bundle, err = pick_cards_for_sets(
            record["sets_total"],
            orders=orders,
            vouchers=load_voucher_reservations(),
        )
        if err:
            record["status"] = "review"
            record.setdefault("notes", []).append(f"Резерв не создан: {err}")
            record["updated_at"] = int(time.time())
            return False, err
        updated_cache, picked_games_info, asset_locations = cache_bundle
        record["reservation"] = {
            "asset_ids": asset_ids,
            "asset_locations": asset_locations,
            "picked_games": picked_games_info,
            "created_at": int(time.time()),
            **updated_cache["steam_account"],
        }
        record["status"] = "reserved"
        record["updated_at"] = int(time.time())
        ASSET_RELEASE_JOURNAL.commit(
            uuid.uuid4().hex,
            {
                os.path.basename(FP_ORDERS_FILE): ledger_data,
                os.path.basename(inventory_cache_path(updated_cache["steam_account"])): updated_cache,
            },
        )
        return True, "Карточки зарезервированы."


def _funpay_payment_admin_text(record, order_no, buyer, sets, quantity):
    """Admin text for a new paid order; never promise delivery when no stock was reserved."""
    head = (
        f"💳 Оплачен заказ FunPay.\n"
        f"Заказ: {order_no}\n"
        f"Покупатель: {buyer}\n"
        f"Лот: {sets} сет. × {quantity} шт.\n"
    )
    if record.get("status") == "reserved" and record.get("reservation"):
        return (
            head + f"Резерв: {record.get('status')}.\n"
            "Ожидается trade-ссылка или текстовый файл с одной Steam trade-ссылкой."
        )
    return (
        head + f"🚨 Резерв НЕ создан (статус: {record.get('status')}). "
        "Карточки не отправлялись: пополни склад и разберись с заказом вручную "
        "(выдача или возврат на FunPay)."
    )


def register_funpay_payment(
    node_id, buyer, text, sets_per_item, quantity, buyer_id=None, payment_message_id=None
):
    """Create an idempotent paid order unless FunPay has already refunded it."""
    order_number = extract_order_number(text)
    if not order_number:
        raise FunPayOrderLedgerError(
            "Номер заказа FunPay не распознан; автоматическое создание заказа запрещено."
        )
    with funpay_orders_lock:
        data = load_funpay_orders()
        refunds = data.get("refunds")
        if not isinstance(refunds, dict):
            refunds = {}
            data["refunds"] = refunds
        if order_number and str(order_number).upper() in refunds:
            refund = refunds[str(order_number).upper()]
            refund_node = refund.get("node_id") if isinstance(refund, dict) else None
            if refund_node is not None and str(refund_node) != str(node_id):
                logging.warning(
                    "FunPay payment and prior refund refer to different chats; "
                    "order creation remains blocked for manual review."
                )
            else:
                logging.info("Ignoring replayed paid event for already-refunded FunPay order.")
            return None, False

        record, created = register_payment(
            data["orders"], node_id=str(node_id), buyer=buyer, text=text,
            sets_per_item=sets_per_item, quantity=quantity,
            buyer_id=buyer_id,
        )
        if (
            not record.get("buyer_identity_conflict")
            and str(record.get("node_id")) == str(node_id)
            and (created or record.get("payment_message_id") is None
                 or record.get("payment_chat_id") not in (None, str(node_id)))
            and type(payment_message_id) is int
            and payment_message_id > 0
            and (record.get("payment_message_id") is None
                 or record.get("payment_message_id") == payment_message_id)
        ):
            record["payment_chat_id"] = str(node_id)
            record["payment_message_id"] = payment_message_id
        if record.get("buyer_identity_conflict"):
            save_json(FP_ORDERS_FILE, data)
            return record, False
        # Persist even when the order already existed: a verified repeat alert may
        # safely move an unfulfilled order to the current FunPay chat node.
        save_json(FP_ORDERS_FILE, data)
        # A crash may occur after the initial ledger write but before reservation.
        # Repeated payment notifications can safely resume only this untouched state.
        if record.get("status") == "awaiting_input" and not record.get("reservation"):
            reserve_funpay_order(record, data)
            save_json(FP_ORDERS_FILE, data)
        return record, created


def register_funpay_refund(node_id, text):
    """Apply a verified FunPay refund by exact order ID and safely restore unused stock."""
    order_number = extract_order_number(text)
    if not order_number:
        return "unmatched", None

    order_number = str(order_number).upper()
    with funpay_orders_lock:
        data = load_funpay_orders()
        refund_key = f"fp-order-{order_number}"
        record = data["orders"].get(refund_key)
        if isinstance(record, dict) and record.get("node_id") is not None:
            if str(record["node_id"]) != str(node_id):
                return "chat_mismatch", record

        refunds = data.get("refunds")
        if not isinstance(refunds, dict):
            refunds = {}
            data["refunds"] = refunds

        if order_number in refunds:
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
            return "unmatched", None

        record["funpay_refunded"] = True
        record["refund_notification_at"] = now
        record["updated_at"] = now

        # Once a Steam offer exists, or a request was interrupted/uncertain, the
        # cards may already have left the account. Keep the reservation and require
        # manual reconciliation instead of restoring potentially delivered assets.
        unsafe_statuses = {
            "sending", "uncertain", "delivery_uncertain", "created_unconfirmed", "offer_sent",
            "offer_pending_confirmation", "completed", "delivery_failed_review",
            "delivery_failed_assets_released", "identity_review", "refund_review",
        }
        attempted_without_pre_send_proof = (
            (record.get("delivery_attempt_id") or record.get("status") == "retry_required")
            and (
                record.get("delivery_outcome") != "failed"
                or not record.get("delivery_attempt_id")
                or record.get("delivery_pre_send_failure_attempt_id") != record.get("delivery_attempt_id")
                or not record.get("delivery_attempt_finished_at")
            )
        )
        if (
            record.get("steam_trade_offer_id")
            or record.get("trade_offer_id")
            or record.get("admin_verified_offer_id")
            or record.get("delivery_outcome") in {"unknown", "created_unconfirmed", "sent"}
            or record.get("buyer_identity_conflict")
            or attempted_without_pre_send_proof
            or record.get("status") in unsafe_statuses
        ):
            record["status"] = "refund_review"
            record.setdefault("notes", []).append(
                "FunPay сообщил о возврате, но безопасность освобождения активов не подтверждена. "
                "Резерв сохранён; требуется ручная сверка Steam и FunPay."
            )
            save_json(FP_ORDERS_FILE, data)
            return "manual_review", record

        reservation = record.get("reservation")
        restored_cache = None
        if isinstance(reservation, dict):
            restored_cache = restore_reservation_to_cache(reservation, data, refund_key)
            if restored_cache is None:
                record["status"] = "refund_review"
                record.setdefault("notes", []).append(
                    "FunPay сообщил о возврате, но резерв не удалось безопасно вернуть в кэш. "
                    "Резерв сохранён для ручной проверки."
                )
                save_json(FP_ORDERS_FILE, data)
                return "manual_review", record
            record["reservation"] = None

        record["status"] = "refunded"
        record.setdefault("notes", []).append(
            "Получено системное уведомление FunPay о возврате; резерв безопасно снят."
        )
        if restored_cache is None:
            save_json(FP_ORDERS_FILE, data)
        else:
            ASSET_RELEASE_JOURNAL.commit(
                uuid.uuid4().hex,
                {
                    os.path.basename(FP_ORDERS_FILE): data,
                    os.path.basename(inventory_cache_path(restored_cache["steam_account"])): restored_cache,
                },
            )
        return "refunded", record


def record_funpay_buyer_input(
    node_id,
    trade_url,
    input_kind,
    selected_order_key=None,
    buyer_name=None,
    buyer_id=None,
    *,
    offer_transport,
    report_pre_send_failure=False,
    message_id=None,
    deferred_recovery=False,
):
    """Safely bind a validated Steam URL to exactly one paid FunPay order and send once."""
    if offer_transport is globals().get("send_trade_offer"):
        return None, "disabled", "Реальная выдача FunPay приостановлена до проверки безопасного способа передачи."

    normalized_url = extract_steam_trade_url(trade_url)
    if not normalized_url:
        return None, "invalid_url", "Не удалось выделить ровно одну корректную Steam trade-ссылку."
    partner_match = re.search(r"(?:\?|&)partner=(\d+)(?:&|$)", normalized_url)
    if not partner_match or not str(buyer_id or "").strip().isdigit():
        return None, "invalid_identity", "Не удалось проверить покупателя или Steam ID из trade-ссылки."
    steam_partner_id = partner_match.group(1)
    normalized_buyer = " ".join(str(buyer_name or "").casefold().split())
    if not normalized_buyer:
        return None, "invalid_identity", "Не удалось подтвердить отправителя trade-ссылки."

    with funpay_orders_lock:
        policy = get_funpay_delivery_policy()
        if not policy["allow_chat_trade_url"] or not policy["auto_delivery"]:
            return None, "disabled", "Автовыдача отключена настройкой FunPay; заказ оставлен без изменений."

        data = load_funpay_orders()
        input_id = None
        if isinstance(message_id, int) and not isinstance(message_id, bool) and message_id > 0:
            input_id = f"{node_id}:{message_id}"
            matched_orders = [
                order for order in data["orders"].values()
                if isinstance(order, dict)
                and isinstance(order.get("delivery_input_ids"), list)
                and input_id in order["delivery_input_ids"]
            ]
            for order in matched_orders:
                if order.get("status") == "delivery_uncertain":
                    return order, "uncertain", "Результат предыдущей попытки неизвестен; повторная отправка заблокирована."
            for order in matched_orders:
                if order.get("status") == "sending":
                    return order, "in_progress", "Заказ уже обрабатывается; повторная отправка не выполняется."
            if matched_orders:
                return None, "duplicate", "Это сообщение уже использовалось для попытки выдачи."
        if deferred_recovery and any(
            isinstance(order, dict)
            and str(order.get("node_id")) == str(node_id)
            and (order.get("delivery_attempt_id") or order.get("status") == "retry_required")
            and (
                order.get("delivery_input_history_incomplete")
                or not isinstance(order.get("delivery_input_ids"), list)
                or not order["delivery_input_ids"]
            )
            for order in data["orders"].values()
        ):
            return None, "review", "История входов прежней попытки неполная; нужна ручная проверка."
        if selected_order_key is not None:
            record = data["orders"].get(str(selected_order_key))
            if not isinstance(record, dict) or str(record.get("node_id")) != str(node_id):
                return None, "unmatched", "Выбранный заказ больше не привязан к этому чату."
            if record.get("status") not in {
                "awaiting_input", "input_received", "reserved", "review",
                "retry_required", "sending", "delivery_uncertain", "refund_review",
                "identity_review",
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
        if record.get("buyer_identity_conflict") or record.get("status") == "identity_review":
            return record, "identity_review", "Покупатель заказа не совпал с подтверждённым событием оплаты."
        payment_chat_id = record.get("payment_chat_id")
        if payment_chat_id is not None and str(payment_chat_id) != str(node_id):
            return record, "review", "Событие оплаты относится к другому чату; нужна ручная сверка."

        expected_buyer = " ".join(str(record.get("buyer") or "").casefold().split())
        if expected_buyer != normalized_buyer:
            return record, "buyer_mismatch", "Отправитель trade-ссылки не совпадает с покупателем оплаченного заказа."
        stored_buyer_id = record.get("buyer_id")
        if stored_buyer_id is not None and str(stored_buyer_id) != str(buyer_id):
            return record, "buyer_mismatch", "ID отправителя trade-ссылки не совпадает с покупателем заказа."
        if stored_buyer_id is None:
            record["buyer_id"] = str(buyer_id)

        if record.get("steam_trade_offer_id") or record.get("status") in {
            "offer_sent", "offer_pending_confirmation", "completed", "cancelled"
        }:
            return record, "duplicate", "У заказа уже есть Steam-предложение или он закрыт."

        if record.get("status") == "sending":
            return record, "in_progress", "Заказ уже обрабатывается; повторная отправка не выполняется."
        if record.get("status") == "delivery_uncertain":
            return record, "uncertain", "Результат предыдущей попытки неизвестен; повторная отправка заблокирована."

        if record.get("status") == "retry_required" and (
            record.get("delivery_outcome") != "failed"
            or not record.get("delivery_attempt_id")
            or record.get("delivery_pre_send_failure_attempt_id") != record.get("delivery_attempt_id")
            or not record.get("delivery_attempt_finished_at")
            or not record.get("reservation")
        ):
            return record, "review", "Причина прежнего отказа не подтверждает отсутствие Steam-предложения; нужна ручная проверка."

        # A "review" order without any reservation or attempt only lacked stock; a new
        # input may safely retry the reservation. Anything else stays fail-closed.
        retry_after_no_stock = (
            record.get("status") == "review"
            and not record.get("reservation")
            and not record.get("delivery_attempt_id")
        )
        if not retry_after_no_stock and record.get("status") not in {
            "awaiting_input", "input_received", "reserved", "retry_required"
        }:
            return record, "review", "Статус заказа требует ручной проверки; отправка заблокирована."

        payment_message_id = record.get("payment_message_id")
        if (
            selected_order_key is None
            and isinstance(payment_message_id, int)
            and isinstance(message_id, int)
            and message_id <= payment_message_id
        ):
            return (
                record,
                "stale_input",
                "Ссылка отправлена раньше оплаты этого заказа; без явной связи она не применяется.",
            )

        if not record.get("reservation"):
            reserved, reserve_message = reserve_funpay_order(record, data)
            if not reserved or not record.get("reservation"):
                record["status"] = "review"
                record["updated_at"] = int(time.time())
                save_json(FP_ORDERS_FILE, data)
                return record, "no_stock", reserve_message

        reservation = record.get("reservation") or {}
        reservation_cache, _cache_path, cache_error = load_verified_inventory_cache()
        if cache_error or not reservation_matches_cache(reservation, reservation_cache):
            return record, "review", "Аккаунт резерва не подтверждён; отправка заблокирована."
        asset_ids = [str(value) for value in reservation.get("asset_ids", []) if str(value)]
        if not asset_ids:
            record["status"] = "review"
            record["updated_at"] = int(time.time())
            record.setdefault("notes", []).append("Резерв пуст: Steam-предложение не создавалось.")
            save_json(FP_ORDERS_FILE, data)
            return record, "no_stock", "В резерве не оказалось карточек."

        order_key = str(record.get("key") or "")
        order_label = str(record.get("funpay_order_number") or order_key)
        try:
            owners = reserved_asset_owners(data["orders"], load_voucher_reservations())
        except FunPayOrderLedgerError as exc:
            return record, "review", f"Не удалось безопасно проверить резерв ({type(exc).__name__})."
        if any(owners.get(asset_id) != f"FunPay {order_key}" for asset_id in asset_ids):
            record["status"] = "review"
            record.setdefault("notes", []).append(
                "Резерв Steam отсутствует или конфликтует с другой операцией; автоматическая отправка остановлена."
            )
            save_json(FP_ORDERS_FILE, data)
            return record, "review", "Нельзя подтвердить уникальное владение резервом."

        existing_partner = record.get("steam_partner_id")
        if existing_partner is not None and str(existing_partner) != steam_partner_id:
            # A paid order is bound to its first Steam recipient. A different one is
            # never used automatically, but the admin must be told it is waiting.
            return (
                record,
                "recipient_mismatch",
                "Новая trade-ссылка принадлежит другому Steam-аккаунту, чем предыдущая попытка.",
            )

        previous_attempt = record.get("delivery_attempt_id")
        previous_inputs = record.get("delivery_input_ids")
        if previous_inputs is not None and not isinstance(previous_inputs, list):
            return record, "review", "История входов заказа повреждена; нужна ручная проверка."
        attempt_id = begin_delivery_attempt(
            record,
            state_field="status",
            allowed_states={"reserved", "retry_required", "input_received", "awaiting_input"},
            recipient_field="steam_partner_id",
            recipient_id=steam_partner_id,
            asset_ids_field="reservation.asset_ids",
            buyer_field="delivery_buyer_name",
            buyer_id=normalized_buyer,
        )
        if attempt_id is None:
            # Every cause of a refusal here is a changed buyer/recipient binding; the
            # in-flight and terminal states were already returned above. Never silent.
            return record, "review", "Покупатель или Steam-получатель отличается от привязанных к заказу при первой попытке."
        record["buyer_id"] = str(buyer_id)
        record["input_kind"] = input_kind
        record["input_received_at"] = int(time.time())
        if input_id is None or (previous_attempt and not previous_inputs):
            record["delivery_input_history_incomplete"] = True
        if input_id is not None:
            input_ids = record.setdefault("delivery_input_ids", [])
            input_ids.append(input_id)
        record.setdefault("notes", []).append(
            f"Начата отправка Steam-предложения по входу {input_kind}; ссылка не сохраняется в журнале."
        )
        save_json(FP_ORDERS_FILE, data)

    if not begin_delivery_transport():
        outcome, result_message, offer_id = (
            "unknown",
            "Процесс завершает работу; новая отправка не начиналась.",
            None,
        )
    else:
        try:
            outcome, result_message, offer_id = offer_transport(
                normalized_url, asset_ids, f"FunPay-{order_label}",
                **({"report_pre_send_failure": True} if report_pre_send_failure else {}),
            )
        except Exception as exc:
            logging.error(
                "FunPay Steam delivery raised after attempt start (order=%s, error=%s).",
                order_key,
                type(exc).__name__,
            )
            outcome, result_message, offer_id = (
                "unknown",
                f"Отправка завершилась исключением {type(exc).__name__}; результат неизвестен.",
                None,
            )
        finally:
            finish_delivery_transport()

    with funpay_orders_lock:
        data = load_funpay_orders()
        record = data["orders"].get(order_key)
        if not isinstance(record, dict) or record.get("delivery_attempt_id") != attempt_id:
            logging.error("FunPay order %s disappeared while Steam offer was being sent.", order_key)
            return None, "uncertain", "Запись заказа не найдена после отправки; проверь Steam вручную."

        pre_send_failure = outcome == "failed_before_send" and offer_id is None
        if outcome == "failed_before_send":
            outcome = "failed" if pre_send_failure else "unknown"
        elif outcome == "failed":
            outcome = "unknown"
        next_status = complete_delivery_attempt(
            record,
            state_field="status",
            attempt_id=attempt_id,
            outcome=outcome,
            offer_id=offer_id,
            sent_state="offer_sent",
            uncertain_state="delivery_uncertain",
            failed_state="retry_required",
            created_unconfirmed_state="offer_pending_confirmation",
            asset_ids_field="reservation.asset_ids",
            preserve_state_if=lambda current: bool(current.get("funpay_refunded"))
            or current.get("status") == "identity_review",
        )
        if next_status == "stale":
            return None, "uncertain", "Состояние попытки изменилось; проверь Steam вручную."
        if pre_send_failure and record.get("status") == "retry_required":
            record["delivery_pre_send_failure_attempt_id"] = attempt_id
        else:
            record.pop("delivery_pre_send_failure_attempt_id", None)
        record["last_delivery_message"] = str(result_message)[:350]
        if outcome == "sent" and offer_id:
            record["steam_offer_confirmed"] = True
            record["trade_offer_created_at"] = int(time.time())
        elif outcome == "created_unconfirmed" and offer_id:
            # The offer exists: never retry its creation. ASF confirmation may still be pending.
            record["steam_offer_confirmed"] = False
            record["trade_offer_created_at"] = int(time.time())
            record.setdefault("notes", []).append("Steam создал предложение, но ASF не подтвердил автоматическое подтверждение.")
        elif record.get("status") == "delivery_uncertain":
            record.setdefault("notes", []).append(
                "Ответ Steam не позволил определить результат. Повторная отправка автоматически запрещена во избежание дублирования."
            )
        elif record.get("status") == "retry_required":
            record.setdefault("notes", []).append(
                "Попытка завершилась до запроса Steam; резерв сохранён, повтор возможен после нового входа."
            )
        save_json(FP_ORDERS_FILE, data)
        return record, record["status"], result_message


MAX_FUNPAY_TEXT_ATTACHMENT_BYTES = 64 * 1024


def apply_reserved_assets_to_cache(cache_data, orders=None, vouchers=None):
    """Filter the current cache using persistent FunPay and voucher reservations."""
    if orders is None:
        orders = load_funpay_orders().get("orders", {})
    if vouchers is None:
        vouchers = load_voucher_reservations()
    return filter_reserved_assets(cache_data, orders, vouchers)


def _queue_funpay_order_selection(
    admin_id, node_id, sender_name, buyer_id, trade_url, input_kind, candidates
):
    """Keep a trade URL in memory only while an admin explicitly selects its order."""
    now = time.time()
    with pending_funpay_input_selections_lock:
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
        if order.get("status") in {"sending", "delivery_uncertain", "refund_review", "identity_review"}
        or order.get("funpay_refunded")
        or order.get("buyer_identity_conflict")
    ]
    if blocking:
        reason = (
            "конфликт личности покупателя"
            if any(
                order.get("status") == "identity_review"
                or order.get("buyer_identity_conflict")
                for order in blocking
            )
            else "отправка с неопределённым результатом или возврат"
        )
        bot.send_message(
            admin_id,
            f"⚠️ В чате FunPay #{node_id} есть {reason}. "
            "Автоматический выбор заказа запрещён; сначала проверь Steam/FunPay."
        )
        return

    token = uuid.uuid4().hex[:12]
    with pending_funpay_input_selections_lock:
        pending_funpay_input_selections[token] = {
            "admin_id": int(admin_id),
            "node_id": str(node_id),
            "sender_name": str(sender_name),
            "buyer_id": str(buyer_id),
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
    elif input_result in {"review", "buyer_mismatch", "identity_review", "invalid_identity", "recipient_mismatch"}:
        # Fail-closed outcomes must never be silent: the buyer has paid and waits.
        bot.send_message(
            admin_id,
            f"🚨 FunPay: {order_label}: отправка остановлена ({input_result}). {detail} "
            "Карточки автоматически не отправлялись; нужна ручная проверка заказа и резерва."
        )
    elif input_result == "refund_review":
        # A refund arrived while the Steam send was in flight; the offer may exist.
        offer_note = (
            f" Steam-предложение #{input_record.get('steam_trade_offer_id')} уже создано."
            if input_record and input_record.get("steam_trade_offer_id") else ""
        )
        bot.send_message(
            admin_id,
            f"🚨 FunPay: заказ {order_label} возвращён во время отправки Steam.{offer_note} "
            "Резерв сохранён, повторных отправок не будет; сверь Steam и FunPay вручную "
            "(/fpuncertain)."
        )
    elif input_result == "stale_input":
        bot.send_message(
            admin_id,
            f"⚠️ FunPay: {order_label}: в чате #{node_id} есть trade-ссылка, отправленная до оплаты "
            "этого заказа. Автоматически она не применена; попроси покупателя прислать ссылку "
            "заново или выбери заказ вручную. Карточки не отправлялись."
        )
    elif input_result in {"in_progress", "duplicate"}:
        return


def _alert_unrecognized_funpay_payment(admin_id, node_id, buyer, payment_text, cfg):
    """Tell the admin once about a paid-order event that could not become an order."""
    order_no = extract_order_number(payment_text) or ""
    alert_key = order_no or "text:" + hashlib.sha256(
        str(payment_text).encode("utf-8", "replace")
    ).hexdigest()[:16]
    alerted = cfg.get("unrecognized_payment_alerts")
    if isinstance(alerted, dict) and alert_key in alerted:
        return False
    reason = (
        "номер заказа не распознан"
        if not order_no
        else "не распознана как заказ на 1 или 5 сетов"
    )
    bot.send_message(
        admin_id,
        f"🚨 FunPay: оплата заказа {order_no or '(номер не найден)'} в чате #{node_id} "
        f"({buyer}) {reason}, выдача не создана. "
        f"Текст: {' '.join(str(payment_text).split())[:200]}\n"
        "Проверь заказ вручную в FunPay."
    )
    update_funpay_config(
        mapping_updates={"unrecognized_payment_alerts": {alert_key: int(time.time())}}
    )
    return True


def _alert_failed_funpay_payment(admin_id, node_id, buyer, payment_text, cfg):
    """Tell the admin once that a paid event crashed while being registered/reserved."""
    order_no = extract_order_number(payment_text) or ""
    alert_key = order_no or "text:" + hashlib.sha256(
        str(payment_text).encode("utf-8", "replace")
    ).hexdigest()[:16]
    alerted = cfg.get("failed_payment_alerts")
    if isinstance(alerted, dict) and alert_key in alerted:
        return False
    bot.send_message(
        admin_id,
        f"🚨 FunPay: оплата заказа {order_no or '(номер не найден)'} в чате #{node_id} "
        f"({buyer}) получена, но журнал/резерв не удалось сохранить. Карточки не отправлялись; "
        "повтор будет автоматически на следующем опросе. Если ошибка не уходит, проверь заказ "
        "вручную в FunPay и /fp_status."
    )
    update_funpay_config(
        mapping_updates={"failed_payment_alerts": {alert_key: int(time.time())}}
    )
    return True


def _open_funpay_order_labels(node_id):
    """Order numbers waiting in a chat, for admin messages; never raises."""
    try:
        orders = load_funpay_orders().get("orders", {})
        labels = [
            str(item.get("funpay_order_number") or item.get("key"))
            for item in open_orders_for_chat(orders, node_id)
        ]
    except Exception:
        logging.exception("Не удалось получить открытые заказы чата FunPay %s", node_id)
        return ""
    return ", ".join(labels[:5])


def _notify_disabled_funpay_input_once(admin_id, node_id, input_signature, detail, cfg, recoverable=True):
    """Warn the admin once per message that a buyer's input is waiting for enabled delivery."""
    notified = cfg.get("disabled_input_notified")
    if isinstance(notified, dict) and notified.get(str(node_id)) == input_signature:
        return False
    recovery_message = (
        "После включения выдачи повторная обработка возможна, если сообщение останется "
        "доступным в истории FunPay и пройдёт проверки."
        if recoverable else
        "Не удалось сохранить идентификатор сообщения для повтора; потребуется новая ссылка."
    )
    bot.send_message(
        admin_id,
        f"⚠️ FunPay: ссылка покупателя в чате #{node_id} получена, но автовыдача отключена: {detail} "
        f"{recovery_message}"
    )
    update_funpay_config(
        mapping_updates={"disabled_input_notified": {str(node_id): input_signature}}
    )
    return True


def _notify_unmatched_funpay_input_once(admin_id, node_id, input_signature, detail, cfg):
    """Warn once per message that a trade URL has no single paid order yet."""
    notified = cfg.get("unmatched_input_notified")
    if isinstance(notified, dict) and notified.get(str(node_id)) == input_signature:
        return False
    bot.send_message(
        admin_id,
        f"⚠️ В чате FunPay #{node_id} получена trade-ссылка, но {detail} "
        "Выдача не выполнялась. Сообщение не помечено обработанным: если оплата заказа "
        "появится позже, ссылка будет обработана один раз без повторной отправки покупателем."
    )
    update_funpay_config(
        mapping_updates={"unmatched_input_notified": {str(node_id): input_signature}}
    )
    return True


def _notify_failed_funpay_input_once(admin_id, node_id, input_signature, cfg):
    """Tell the admin once per message that processing crashed before a decision."""
    notified = cfg.get("failed_input_notified")
    if isinstance(notified, dict) and notified.get(str(node_id)) == input_signature:
        return False
    bot.send_message(
        admin_id,
        f"🚨 Ошибка обработки trade-ссылки в чате FunPay #{node_id}. Карточки не отправлялись "
        "автоматически в этом проходе. Проверь /fp_status, /fpuncertain и историю Steam вручную; "
        "сообщение не помечено обработанным и будет повторено без второй отправки Offer."
    )
    update_funpay_config(
        mapping_updates={"failed_input_notified": {str(node_id): input_signature}}
    )
    return True


def _persist_funpay_input_handled(node_id, input_signature):
    """Persist the one-way input fingerprint as soon as a delivery decision exists.

    A later Telegram/notification error must not make the next poll treat the same
    buyer message as new input, which would retry a definitely rejected Steam send.
    """
    update_funpay_config(
        mapping_updates={"seen_input_events": {str(node_id): input_signature}}
    )


def _disabled_funpay_input_fingerprint(node_id, message, trade_url):
    payload = [str(node_id), message["id"], message["author_id"], message["html"], trade_url]
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _update_disabled_funpay_input(
    node_id, message_id, fingerprint, *, remove=False, rotate=False, handled_signature=None
):
    """Merge a single pending message while holding the shared config lock."""
    node_id, message_id = str(node_id), str(message_id)
    with SHARED_DATA_LOCK:
        config = load_json(FP_CONFIG_FILE, {})
        events = config.get("disabled_input_events", {})
        if not isinstance(events, dict):
            raise ValueError("Invalid disabled FunPay input queue")
        existing = events.get(node_id, {})
        if not isinstance(existing, dict):
            raise ValueError("Invalid disabled FunPay input queue for chat")
        pending = dict(existing)
        if remove or rotate:
            if pending.get(message_id) != fingerprint:
                raise ValueError("Disabled FunPay input changed before update")
            del pending[message_id]
            if rotate:
                pending[message_id] = fingerprint
        else:
            if message_id in pending and pending[message_id] != fingerprint:
                raise ValueError("Disabled FunPay input fingerprint changed")
            pending[message_id] = fingerprint
        mappings = {"disabled_input_events": {node_id: pending}}
        seen = config.get("seen_input_events", {})
        if remove and handled_signature and isinstance(seen, dict) and not seen.get(node_id):
            mappings["seen_input_events"] = {node_id: handled_signature}
        update_funpay_config(mapping_updates=mappings)
        return pending


def funpay_check_unread_chats():
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    if not admin_id:
        return None

    s, cfg, err = get_fp_session()
    if err:
        if globals().get("fp_state", {}).get("poll_trace_chat_id"):
            logging.info("FunPay poll trace branch=session_unavailable")
        return False

    seen_msgs_value = cfg.get("seen_msgs", {})
    seen_msgs = seen_msgs_value if isinstance(seen_msgs_value, dict) else {}
    initial_seen_msgs = dict(seen_msgs)
    first_run = "seen_msgs" not in cfg or not isinstance(seen_msgs_value, dict)
    seen_inputs_value = cfg.get("seen_input_events", {})
    seen_input_events = seen_inputs_value if isinstance(seen_inputs_value, dict) else {}
    initial_seen_input_events = dict(seen_input_events)
    deferred_value = cfg.get("deferred_input_events", {})
    deferred_input_events = deferred_value if isinstance(deferred_value, dict) else {}
    initial_deferred_input_events = dict(deferred_input_events)
    disabled_value = cfg.get("disabled_input_events", {})
    if not isinstance(disabled_value, dict):
        logging.error("Invalid disabled FunPay input queue; polling stopped.")
        return False
    disabled_input_events = dict(disabled_value)
    trace_node = fp_state.get("poll_trace_chat_id")

    try:
        r = s.get("https://funpay.com/chat/", timeout=15)
        r.raise_for_status()
        app_data_match = re.search(r'data-app-data="([^"]+)"', r.text)
        if not app_data_match:
            logging.warning("FunPay chat polling: authenticated account ID unavailable.")
            return False
        app_data = json.loads(html.unescape(app_data_match.group(1)))
        seller_account_id = app_data.get("userId") if isinstance(app_data, dict) else None
        if not str(seller_account_id or "").isascii() or not str(seller_account_id or "").isdigit() or int(seller_account_id) <= 0:
            logging.warning("FunPay chat polling: authenticated account ID invalid.")
            return False
        if "PHPSESSID" in s.cookies:
            fp_state["phpsessid"] = s.cookies["PHPSESSID"]

        blocks = r.text.split('<a href="https://funpay.com/chat/?node=')[1:]
        changed = False
        history_failed = False
        if trace_node and not any(
            re.match(r'(\d+)"\s+class="([^"]*)"', block)
            and re.match(r'(\d+)"\s+class="([^"]*)"', block).group(1) == trace_node
            for block in blocks[:15]
        ):
            logging.info("FunPay poll trace branch=chat_not_in_first_15")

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
            trace = bool(trace_node and node_id == trace_node)
            disabled_pending = disabled_input_events.get(node_id, {})
            if not isinstance(disabled_pending, dict):
                logging.error("Invalid disabled FunPay input queue for chat %s.", node_id)
                continue
            policy = get_funpay_delivery_policy() if disabled_pending else None
            recover_disabled = bool(
                disabled_pending and policy["allow_chat_trade_url"] and policy["auto_delivery"]
            )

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
            if first_run and "unread" not in classes and not recover_disabled:
                if trace:
                    logging.info("FunPay poll trace branch=first_run_read_baseline")
                seen_msgs[node_id] = sig
                changed = True
                continue

            previous_sig = seen_msgs.get(node_id)
            # Upgrade old signatures without replaying historical read chats.
            # Unread chats remain eligible during migration so new payments aren't skipped.
            if not str(previous_sig or "").startswith("sha256:v2:") and "unread" not in classes and not recover_disabled:
                if trace:
                    logging.info("FunPay poll trace branch=legacy_read_baseline")
                seen_msgs[node_id] = sig
                changed = True
                continue

            if previous_sig == sig and not recover_disabled:
                if trace:
                    logging.info("FunPay poll trace branch=unchanged_chat_preview")
                continue

            # Process a changed message even if the user opened the chat and it is
            # no longer marked unread by FunPay.
            if node_id not in seen_msgs and "unread" not in classes and not recover_disabled:
                if trace:
                    logging.info("FunPay poll trace branch=untracked_read_baseline")
                seen_msgs[node_id] = sig
                changed = True
                continue

            # Request FunPay's structured history endpoint. Its JSON author field is
            # authoritative: author=0 is a system event; the private-chat peer ID
            # comes from chat.node.name. HTML/CSS alone is not used to guess authors.
            full_text = ""
            last_message_html = ""
            latest_buyer_message = None
            backlog_remaining = 0
            retrying_deferred = False
            retrying_disabled = False
            disabled_fingerprint = None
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
                    seller_id=seller_account_id,
                )
                if timeline["buyer_id"] is None:
                    history_failed = True
                    logging.warning("FunPay chat polling: ambiguous participant IDs for chat %s.", node_id)
                    continue
                detail_loaded = True
                latest_buyer_message = timeline["latest_buyer_message"]
                # Handle unseen buyer messages one per poll, oldest first, so a trade URL
                # followed by ordinary text is not lost. seen_input_events stays the guard.
                buyer_run = timeline.get("trailing_buyer_messages") or []
                if latest_buyer_message and len(buyer_run) > 1:
                    run_signatures = [
                        funpay_input_signature(
                            node_id, sender_name, item["html"], item["text"],
                            message_id=item.get("id"),
                        )
                        for item in buyer_run
                    ]
                    last_seen_signature = seen_input_events.get(node_id)
                    first_unseen = (
                        run_signatures.index(last_seen_signature) + 1
                        if last_seen_signature in run_signatures else 0
                    )
                    unseen_messages = buyer_run[first_unseen:][-5:]
                    if unseen_messages:
                        latest_buyer_message = unseen_messages[0]
                        backlog_remaining = len(unseen_messages) - 1
                    elif deferred_input_events.get(node_id) in run_signatures:
                        # Nothing newer is waiting: retry the trade URL that was deferred
                        # (no matching order / delivery disabled). The cursor stays untouched.
                        retry_index = run_signatures.index(deferred_input_events[node_id])
                        latest_buyer_message = buyer_run[retry_index]
                        retrying_deferred = True
                new_buyer_waiting = bool(
                    recover_disabled
                    and latest_buyer_message
                    and str(latest_buyer_message.get("id")) not in disabled_pending
                    and funpay_input_signature(
                        node_id, sender_name, latest_buyer_message["html"],
                        latest_buyer_message["text"], message_id=latest_buyer_message.get("id"),
                    ) != seen_input_events.get(node_id)
                )
                if recover_disabled and not new_buyer_waiting:
                    for pending_id, fingerprint in disabled_pending.items():
                        matches = [
                            item for item in timeline["messages"]
                            if str(item.get("id")) == pending_id
                        ]
                        if (
                            len(matches) != 1
                            or not matches[0]["is_buyer"]
                            or matches[0]["author_id"] != timeline["buyer_id"]
                        ):
                            logging.warning(
                                "FunPay deferred input unavailable or identity mismatch: chat=%s message=%s",
                                node_id, pending_id,
                            )
                            continue
                        latest_buyer_message = matches[0]
                        disabled_fingerprint = fingerprint
                        retrying_disabled = True
                        retrying_deferred = False
                        backlog_remaining = 0
                        if len(disabled_pending) > 1:
                            disabled_input_events[node_id] = _update_disabled_funpay_input(
                                node_id, pending_id, fingerprint, rotate=True
                            )
                        break
                if (
                    not retrying_disabled and latest_buyer_message
                    and str(latest_buyer_message.get("id")) in disabled_pending
                ):
                    latest_buyer_message = None
                if latest_buyer_message:
                    last_message_html = latest_buyer_message["html"]
                    full_text = latest_buyer_message["text"]
                elif timeline["buyer_id"] is None:
                    logging.warning(
                        "FunPay buyer author ID could not be resolved for chat %s; delivery input ignored.",
                        node_id,
                    )
                if trace:
                    try:
                        node_parts = timeline["node_name"].split("-")
                        masked_node = "-".join(
                            "<number>" if part.isdigit() else "<text>" if part else "<empty>"
                            for part in node_parts
                        )
                        trailing = timeline["trailing_buyer_messages"]
                        trailing_positions = {id(item): index for index, item in enumerate(trailing)}
                        last_seen = seen_input_events.get(node_id)
                        deferred = deferred_input_events.get(node_id)
                        signatures = [
                            funpay_input_signature(node_id, sender_name, item["html"], item["text"], message_id=item.get("id"))
                            for item in trailing
                        ]
                        cursor = signatures.index(last_seen) + 1 if last_seen in signatures else 0
                        kept_start = max(cursor, len(trailing) - 5)
                        seller_value = str(fp_state.get("user_id") or "")
                        seller_id = int(seller_value) if seller_value.isdigit() else None
                        seller_id_available = seller_id is not None and seller_id > 0
                        seller_id_ambiguous = (
                            not seller_id_available
                            or fp_state.get("online") is not True
                            or timeline["buyer_id"] is None
                            or seller_id == timeline["buyer_id"]
                        )
                        raw_messages_by_id = {}
                        for raw_item in history_json["chat"]["messages"]:
                            if not isinstance(raw_item, dict):
                                continue
                            raw_id = str(raw_item.get("id") or "")
                            if raw_id.isdigit():
                                raw_messages_by_id.setdefault(int(raw_id), []).append(raw_item)
                        trace_ids = {}

                        def trace_id(value):
                            if isinstance(value, bool) or not str(value).isascii() or not str(value).isdigit():
                                return None
                            number = int(value)
                            if number == 0:
                                return "system"
                            if number not in trace_ids:
                                trace_ids[number] = f"id_{len(trace_ids) + 1}"
                            return trace_ids[number]

                        def trace_fields(value):
                            fields = {}
                            for key, field_value in value.items():
                                if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,31}", key):
                                    fields["<other_fields>"] = "redacted"
                                    continue
                                field_type = type(field_value).__name__
                                if key in {"id", "author"} or key.endswith("_id"):
                                    fields[key] = {"type": field_type, "id": trace_id(field_value)}
                                else:
                                    fields[key] = {"type": field_type}
                            return fields

                        raw_node = history_json["chat"]["node"]
                        node_structure = trace_fields(raw_node)
                        node_name_structure = [
                            trace_id(part) if part.isascii() and part.isdigit() else "<text>" if part else "<empty>"
                            for part in node_parts
                        ]
                        seller_label = trace_id(seller_id)
                        for item in timeline["messages"]:
                            position = trailing_positions.get(id(item))
                            signature = funpay_input_signature(
                                node_id, sender_name, item["html"], item["text"], message_id=item.get("id")
                            )
                            if item.get("is_system"):
                                role = "system"
                            elif item.get("is_buyer"):
                                role = "buyer"
                            elif item.get("author_id") is None:
                                role = "unknown"
                            else:
                                role = "other"
                            if position is None:
                                branch = "not_trailing"
                            elif item is latest_buyer_message:
                                branch = "selected_deferred" if retrying_deferred else "selected"
                            elif position < cursor:
                                branch = "before_seen_cursor"
                            elif position < kept_start:
                                branch = "outside_last_five"
                            else:
                                branch = "waiting"
                            raw_matches = raw_messages_by_id.get(item["id"], [])
                            raw_item = raw_matches[0] if len(raw_matches) == 1 else None
                            author_field_present = "author" in raw_item if raw_item is not None else None
                            author_value = raw_item.get("author") if raw_item is not None else None
                            author_is_empty = (
                                author_value is None or (
                                    isinstance(author_value, str) and not author_value.strip()
                                )
                            ) if author_field_present else None
                            author_id = None
                            if author_field_present:
                                try:
                                    author_id = int(author_value)
                                except (TypeError, ValueError):
                                    pass
                            author_is_numeric = author_id is not None if author_field_present is not None else None
                            author_matches_buyer_id = (
                                author_id == timeline["buyer_id"]
                                if author_id is not None and timeline["buyer_id"] is not None else None
                            )
                            author_matches_seller_id = (
                                author_id == seller_id
                                if author_id is not None and not seller_id_ambiguous else None
                            )
                            field_checks = {}
                            for field in ("author_id", "sender_id", "user_id"):
                                value = raw_item.get(field) if raw_item is not None else None
                                numeric = str(value).isdigit() if value is not None else False
                                field_id = int(str(value)) if numeric else None
                                field_checks[field] = (
                                    field in raw_item if raw_item is not None else None,
                                    field_id == timeline["buyer_id"] if field_id is not None and timeline["buyer_id"] is not None else None,
                                    field_id == seller_id if field_id is not None and seller_id is not None else None,
                                )
                            logging.info(
                                "FunPay poll trace message_id=%s role=%s node_name=%s buyer_id_numeric=%s "
                                "text_len=%d html_len=%d steam_host=%s trade_url=%s trailing=%s "
                                "seen_match=%s deferred_match=%s branch=%s author_is_seller=%s "
                                "raw_message_unique=%s author_fields_present_buyer_seller=%s "
                                "author_field_present=%s author_is_empty=%s author_is_numeric=%s "
                                "author_matches_buyer_id=%s author_matches_seller_id=%s "
                                "seller_id_available=%s seller_id_ambiguous=%s",
                                item.get("id"), role, masked_node, timeline["buyer_id"] is not None,
                                len(item["text"]), len(item["html"]),
                                "steamcommunity.com" in item["html"].lower(),
                                bool(extract_steam_trade_url(item["text"]) or extract_steam_trade_url(item["html"])),
                                position is not None, signature == last_seen, signature == deferred, branch,
                                item["author_id"] == seller_id if item["author_id"] is not None and seller_id is not None else None,
                                len(raw_matches) == 1, field_checks,
                                author_field_present, author_is_empty, author_is_numeric,
                                author_matches_buyer_id, author_matches_seller_id,
                                seller_id_available, seller_id_ambiguous,
                            )
                            has_trade_url = bool(
                                extract_steam_trade_url(item["text"]) or extract_steam_trade_url(item["html"])
                            )
                            if has_trade_url:
                                logging.info(
                                    "FunPay poll trace structure node_fields=%s node_name_parts=%s "
                                    "seller_id_candidate=%s message_fields=%s",
                                    node_structure, node_name_structure, seller_label,
                                    trace_fields(raw_item) if raw_item is not None else None,
                                )
                    except Exception as trace_error:
                        logging.warning("FunPay poll trace branch=diagnostic_error error_type=%s", type(trace_error).__name__)
            except Exception as exc:
                history_failed = True
                if trace:
                    logging.info("FunPay poll trace branch=history_error error_type=%s", type(exc).__name__)
                logging.warning(
                    "Не удалось прочитать структурированную историю FunPay #node%s: %s",
                    node_id,
                    type(exc).__name__,
                )
                continue

            if not detail_loaded:
                continue

            # A pending marker keeps the chat eligible for the next poll until every
            # unseen buyer message has been handled.
            seen_sig = (
                "sha256:v2:pending:" + sig
                if backlog_remaining or deferred_input_events.get(node_id) else sig
            )

            # Only author=0 notifications are trusted as paid/refund system events.
            # Buyer-written lookalike text never becomes payment evidence.
            for system_event in timeline["system_events"]:
                payment_text = system_event["text"]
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
                    elif refund_state == "chat_mismatch":
                        bot.send_message(
                            admin_id,
                            f"⚠️ Событие возврата заказа #{refund_order} пришло из другого чата. "
                            "Заказ и резерв не изменены. Сверьте возврат в FunPay.",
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
                if (
                    not extract_order_number(payment_text)
                    or event_sets not in (1, 5)
                    or not event_mentions_product
                ):
                    _alert_unrecognized_funpay_payment(
                        admin_id, node_id, sender_name, payment_text, cfg
                    )
                    continue
                try:
                    record, created = register_funpay_payment(
                        node_id,
                        sender_name,
                        payment_text,
                        event_sets,
                        event_quantity,
                        buyer_id=timeline["buyer_id"],
                        payment_message_id=system_event.get("id"),
                    )
                except Exception:
                    # The ledger may already hold the order while the reservation failed;
                    # a replay would then report created=False, so tell the admin now.
                    logging.exception("FunPay payment registration failed: node=%s", node_id)
                    _alert_failed_funpay_payment(admin_id, node_id, sender_name, payment_text, cfg)
                    continue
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
                        _funpay_payment_admin_text(record, order_no, sender_name, event_sets, event_quantity),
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

            # A trade URL can be present in an anchor href with no visible text.
            trade_url = (
                extract_steam_trade_url(full_text) or extract_steam_trade_url(last_message_html)
            ) if latest_buyer_message else None
            if not trade_url:
                if not latest_buyer_message or (not full_text.strip() and not attachment_href and not has_file):
                    if trace:
                        logging.info("FunPay poll trace branch=no_buyer_or_empty message_id=%s", latest_buyer_message.get("id") if latest_buyer_message else None)
                    # A latest system alert is not buyer input. Cancel any stale in-memory
                    # order-selection prompt for this chat; an older URL must not survive a refund.
                    with pending_funpay_input_selections_lock:
                        for token, pending in list(pending_funpay_input_selections.items()):
                            if str(pending.get("node_id")) == str(node_id):
                                pending_funpay_input_selections.pop(token, None)
                    if latest_buyer_message:
                        # Content-free message: mark it handled so it cannot block later ones.
                        seen_input_events[node_id] = funpay_input_signature(
                            node_id, sender_name, last_message_html, full_text,
                            message_id=latest_buyer_message.get("id"),
                        )
                    seen_msgs[node_id] = seen_sig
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
            if not retrying_disabled and seen_input_events.get(node_id) == input_signature:
                if trace:
                    logging.info("FunPay poll trace branch=already_handled message_id=%s", latest_buyer_message.get("id"))
                seen_msgs[node_id] = seen_sig
                changed = True
                first_run = False
                continue

            lower_txt = full_text.lower()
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

            if retrying_disabled and (
                not trade_url
                or _disabled_funpay_input_fingerprint(node_id, latest_buyer_message, trade_url)
                != disabled_fingerprint
            ):
                logging.warning(
                    "FunPay deferred input content mismatch or unavailable: chat=%s message=%s",
                    node_id, latest_buyer_message.get("id"),
                )
                continue

            if trade_url:
                if trace:
                    logging.info("FunPay poll trace branch=record_buyer_input message_id=%s", latest_buyer_message.get("id"))
                try:
                    input_record, input_result, detail = record_funpay_buyer_input(
                        node_id,
                        trade_url,
                        input_kind,
                        buyer_name=sender_name,
                        buyer_id=latest_buyer_message.get("author_id"),
                        offer_transport=send_trade_offer,
                        report_pre_send_failure=True,
                        message_id=latest_buyer_message.get("id"),
                        **({"deferred_recovery": True} if retrying_disabled else {}),
                    )
                except Exception:
                    if trace:
                        logging.info("FunPay poll trace branch=record_buyer_input_error message_id=%s", latest_buyer_message.get("id"))
                    # One failing chat must not stall the others; the message stays
                    # unhandled and the order state guards against a second send.
                    logging.exception("FunPay input processing failed: node=%s", node_id)
                    _notify_failed_funpay_input_once(admin_id, node_id, input_signature, cfg)
                    continue
                if trace:
                    safe_result = input_result if input_result in {"disabled", "unmatched", "ambiguous", "duplicate", "invalid_url", "invalid_identity", "sent", "unknown", "failed"} else "other"
                    logging.info("FunPay poll trace branch=record_result message_id=%s result=%s", latest_buyer_message.get("id"), safe_result)
                if retrying_disabled and input_result not in {"disabled", "unmatched", "ambiguous", "review"}:
                    disabled_input_events[node_id] = _update_disabled_funpay_input(
                        node_id, latest_buyer_message["id"], disabled_fingerprint,
                        remove=True, handled_signature=input_signature,
                    )
                    if deferred_input_events.get(node_id) == input_signature:
                        deferred_input_events[node_id] = ""
                        update_funpay_config(
                            mapping_updates={"deferred_input_events": {str(node_id): ""}}
                        )
                elif retrying_deferred and input_result not in {"disabled", "unmatched"}:
                    # Resolved (or handed to the admin) now; the queue cursor is already past it.
                    deferred_input_events[node_id] = ""
                    update_funpay_config(
                        mapping_updates={"deferred_input_events": {str(node_id): ""}}
                    )
                elif not retrying_disabled and input_result not in {"ambiguous", "disabled", "unmatched"}:
                    _persist_funpay_input_handled(node_id, input_signature)
                if input_result == "unmatched":
                    # The URL may arrive before the payment event is registered. It is never
                    # marked handled; it stays retryable until exactly one paid order exists.
                    _notify_unmatched_funpay_input_once(
                        admin_id, node_id, input_signature, detail, cfg
                    )
                    if backlog_remaining and not retrying_disabled:
                        # Let newer buyer messages through, but remember this one for retry.
                        deferred_input_events[node_id] = input_signature
                        seen_input_events[node_id] = input_signature
                        seen_msgs[node_id] = seen_sig
                        changed = True
                    continue
                if input_result == "disabled":
                    message_id = latest_buyer_message.get("id")
                    recoverable = isinstance(message_id, int) and not isinstance(message_id, bool) and message_id > 0
                    if recoverable and not retrying_disabled:
                        disabled_input_events[node_id] = _update_disabled_funpay_input(
                            node_id, message_id,
                            _disabled_funpay_input_fingerprint(node_id, latest_buyer_message, trade_url),
                        )
                    _notify_disabled_funpay_input_once(
                        admin_id, node_id, input_signature, detail, cfg, recoverable=recoverable
                    )
                    if recoverable and not retrying_disabled:
                        seen_input_events[node_id] = input_signature
                        seen_msgs[node_id] = seen_sig
                        changed = True
                    continue
                if input_result == "ambiguous":
                    if retrying_disabled:
                        logging.warning(
                            "FunPay deferred input has multiple matching orders; manual review required: chat=%s message=%s",
                            node_id, latest_buyer_message["id"],
                        )
                        continue
                    candidates = open_orders_for_chat(load_funpay_orders().get("orders", {}), node_id)
                    _queue_funpay_order_selection(
                        admin_id,
                        node_id,
                        sender_name,
                        latest_buyer_message.get("author_id"),
                        trade_url,
                        input_kind,
                        candidates,
                    )
                else:
                    _report_funpay_input_result(
                        admin_id, node_id, input_record, input_result, detail, input_kind
                    )
            elif input_error:
                if trace:
                    logging.info("FunPay poll trace branch=input_error message_id=%s", latest_buyer_message.get("id"))
                waiting_orders = _open_funpay_order_labels(node_id)
                order_hint = f" Ждёт ссылку заказ: {waiting_orders}." if waiting_orders else ""
                bot.send_message(
                    admin_id,
                    f"⚠️ Не удалось обработать вход FunPay в чате #{node_id}: {input_error}"
                    f"{order_hint} Карточки автоматически не отправлялись."
                )
            else:
                if trace:
                    logging.info("FunPay poll trace branch=plain_message message_id=%s", latest_buyer_message.get("id"))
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
            if not retrying_deferred and not retrying_disabled:
                seen_input_events[node_id] = input_signature
            seen_msgs[node_id] = "sha256:v2:pending:" + sig if retrying_disabled else seen_sig
            changed = True
            first_run = False

            # Signature is persisted only after successful processing/notification.
            seen_msgs[node_id] = "sha256:v2:pending:" + sig if retrying_disabled else seen_sig
            changed = True
            first_run = False

        if changed or first_run:
            update_funpay_config(
                mapping_updates={
                    "seen_msgs": {
                        key: value for key, value in seen_msgs.items()
                        if initial_seen_msgs.get(key) != value
                    },
                    "seen_input_events": {
                        key: value for key, value in seen_input_events.items()
                        if initial_seen_input_events.get(key) != value
                    },
                    "deferred_input_events": {
                        key: value for key, value in deferred_input_events.items()
                        if initial_deferred_input_events.get(key) != value
                    },
                }
            )
        return not history_failed
    except Exception as exc:
        logging.warning("Ошибка проверки непрочитанных чатов FunPay (%s)", type(exc).__name__)
        return False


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

    selection_error = None
    with pending_funpay_input_selections_lock:
        pending = pending_funpay_input_selections.get(token)
        if not isinstance(pending, dict):
            selection_error = "Выбор истёк. Попроси покупателя отправить ссылку ещё раз."
        elif (
            int(pending.get("admin_id", 0) or 0) != int(admin_id)
            or time.time() - float(pending.get("created_at", 0) or 0) > 600
        ):
            pending_funpay_input_selections.pop(token, None)
            selection_error = "Выбор истёк."
        else:
            order_keys = pending.get("order_keys", [])
            if not isinstance(order_keys, list) or index < 0 or index >= len(order_keys):
                selection_error = "Заказ не найден."
            else:
                # Claim the one-shot selection atomically before any delivery work.
                pending = pending_funpay_input_selections.pop(token)
    if selection_error:
        bot.answer_callback_query(call.id, selection_error)
        return

    order_keys = pending.get("order_keys", [])
    selected_order_key = str(order_keys[index])
    node_id = str(pending.get("node_id"))
    trade_url = pending.get("trade_url")
    input_kind = str(pending.get("input_kind") or "chat_trade_url")
    buyer_name = pending.get("sender_name")
    buyer_id = pending.get("buyer_id")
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
            buyer_name=buyer_name,
            buyer_id=buyer_id,
            offer_transport=send_trade_offer,
            report_pre_send_failure=True,
        )
        _report_funpay_input_result(
            admin_id, node_id, input_record, input_result, detail, input_kind
        )
        if input_result in {"in_progress", "duplicate"}:
            # A poll replay may stay silent, but an explicit admin click needs an answer.
            bot.send_message(
                admin_id,
                f"ℹ️ FunPay: заказ {selected_order_key}: {detail} Повторная отправка не выполнялась."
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
    fp_state["poll_status"] = "Подготовка журнала"
    try:
        migrate_funpay_delivery_config()
        recover_interrupted_funpay_deliveries()
    except Exception:
        fp_state["poll_status"] = "Остановлен: журнал заказов не готов"
        logging.error("Не удалось инициализировать безопасный процесс выдачи FunPay")
        return
    last_ping_time = 0
    poll_delay = 15
    while not funpay_stop_event.is_set():
        poll_failed = False
        poll_status = "Ожидает настройки ключа"
        try:
            cfg = load_json(FP_CONFIG_FILE, {"golden_key": ""})
            if cfg.get("golden_key"):
                if time.time() - last_ping_time >= 180:
                    funpay_ping_and_raise(force_raise=False)
                    last_ping_time = time.time()
                result = funpay_check_unread_chats()
                poll_failed = result is False
                poll_status = "Последний опрос успешен" if result is True else "Ожидает настройки администратора"
        except Exception as exc:
            logging.warning("Ошибка фонового цикла FunPay (%s)", type(exc).__name__)
            poll_failed = True
        poll_delay = min(poll_delay * 2, 180) if poll_failed else 15
        fp_state["poll_status"] = (
            f"Ошибка чтения, повтор через {poll_delay} с" if poll_failed else poll_status
        )
        funpay_stop_event.wait(poll_delay)
    fp_state["poll_status"] = "Остановлен"

# --- МОДУЛЬ 3: STEAM & ASF ---
def asf_command(cmd):
    try:
        require_production_operation("ASF command")
    except OperationBlockedError as exc:
        return False, str(exc)
    try:
        r = requests.post(ASF_IPC_URL, json={"Command": cmd}, timeout=15)
        data = r.json()
        if not isinstance(data, dict):
            return False, "ASF вернул непонятный ответ."
        if data.get("Success", False):
            return True, data.get("Result", "")
        # Raw ASF failure text may contain account data, so it is never returned.
        return False, "ASF отклонил команду."
    except Exception as e:
        logging.warning("ASF request failed (%s)", type(e).__name__)
        return False, f"Нет связи с ASF: {type(e).__name__}"

def get_steam_session(force_new=False, password_override=None, account=None, allow_login=True):
    """Return (steamLoginSecure, error) for the given account (default: legacy single account).

    With an account, the session file is that account's own file and the SteamID inside the
    cookie must equal the account's SteamID; a foreign session is never returned.
    """
    try:
        require_production_operation("Steam authentication")
    except OperationBlockedError as exc:
        return None, str(exc)

    login = account["asf_bot"] if account else STEAM_LOGIN
    session_file = account["session_file"] if account else SESSION_FILE
    expected_id = str(account.get("steam_id") or "") if account else str(STEAM_ID or "")

    sess = load_json(session_file, {})
    if not force_new and sess.get("steamLoginSecure") and time.time() - sess.get("timestamp", 0) < 43200:
        if expected_id and cookie_steam_id(sess["steamLoginSecure"]) != expected_id:
            return None, "Сохранённая сессия принадлежит другому Steam-аккаунту; она не используется. Авторизуй выбранный аккаунт заново."
        print("[Steam] [✓] Используем сохранённую сессию Steam.", flush=True)
        return sess["steamLoginSecure"], None
    if not allow_login:
        return None, "Нет действующей сохранённой сессии выбранного аккаунта. Нажми «🔑 Авторизовать»."

    password = password_override if password_override is not None else (STEAM_PASSWORD if login == STEAM_LOGIN else "")
    if not login or not password:
        return None, "Не задан логин Steam или пароль. Открой в Telegram «🔐 Авторизация Steam» и выбери «Войти в Steam»."
    try:
        print("[Steam] [1/3] Запрашиваю ключ шифрования Steam...", flush=True)
        r1 = requests.get(
            "https://api.steampowered.com/IAuthenticationService/GetPasswordRSAPublicKey/v1/",
            params={"input_json": json.dumps({"account_name": login})},
            timeout=10
        ).json().get("response", {})

        mod = int(r1["publickey_mod"], 16)
        exp = int(r1["publickey_exp"], 16)
        rsa_timestamp = r1["timestamp"]

        pub_key = rsa.PublicKey(mod, exp)
        enc_password = base64.b64encode(rsa.encrypt(password.encode("utf-8"), pub_key)).decode("utf-8")

        print("[Steam] [2/3] Ключ получен. Отправляю запрос авторизации Steam...", flush=True)
        begin_payload = {
            "account_name": login,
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
        steamid = r2.get("steamid", expected_id or STEAM_ID)
        if not client_id:
            print("[Steam] [✗] Steam не создал сессию авторизации; проверь пароль, логин и возможные ограничения входа.", flush=True)
            return None, "Steam отклонил автологин."
        if expected_id and str(steamid) != expected_id:
            return None, "Steam вошёл под другим аккаунтом, чем выбранный. Сессия не сохранена."

        print("[Steam] [3/3] Запрос принят. Проверяю подтверждение Steam Guard через ASF...", flush=True)
        twofa_code = None
        ok, asf_res = asf_command(f"2fa {login}")
        if ok:
            match = re.search(r":\s*([A-Z0-9]{5})\b", asf_res)
            if match:
                twofa_code = match.group(1)
            else:
                logging.warning("ASF returned no parseable Steam Guard code.")
        else:
            logging.info("ASF did not provide a Steam Guard code; checking local maFile fallback.")

        mafile_path = os.getenv("STEAM_MAFILE_PATH", "").strip()
        if not twofa_code and mafile_path:
            try:
                twofa_code = steam_guard_code_from_mafile(
                    mafile_path,
                    expected_steam_id=str(steamid),
                    expected_login=login,
                )
            except SteamGuardMafileError as exc:
                logging.warning("Steam Guard maFile fallback unavailable (%s).", type(exc).__name__)
        if not twofa_code:
            return None, "Не удалось получить код Steam Guard из ASF или проверенного локального maFile."

        update_payload = {"client_id": client_id, "steamid": steamid, "code": twofa_code, "code_type": 3}
        guard_response = requests.post(
            "https://api.steampowered.com/IAuthenticationService/UpdateAuthSessionWithSteamGuardCode/v1/",
            data={"input_json": json.dumps(update_payload)},
            timeout=10
        )
        guard_response.raise_for_status()

        poll_payload = {"client_id": client_id, "request_id": request_id}
        r4 = {}
        poll_deadline = time.monotonic() + 60
        for _attempt in range(30):
            remaining = poll_deadline - time.monotonic()
            if remaining <= 0:
                break
            poll_response = requests.post(
                "https://api.steampowered.com/IAuthenticationService/PollAuthSessionStatus/v1/",
                data={"input_json": json.dumps(poll_payload)},
                timeout=min(10, remaining)
            )
            poll_response.raise_for_status()
            r4 = poll_response.json().get("response", {})
            if r4.get("access_token"):
                break
            remaining = poll_deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(2, remaining))

        access_token = r4.get("access_token")
        refresh_token = r4.get("refresh_token")
        if not access_token or not refresh_token:
            print("[Steam] [!] Steam не подтвердил вход за отведённое время.", flush=True)
            return None, "Steam не подтвердил вход за 60 секунд. Проверь уведомления Steam Guard/мобильного приложения и повтори авторизацию."

        cookie_val, web_error = _finalize_steam_web_session(steamid, refresh_token)
        if web_error or not cookie_val:
            logging.warning("Steam API auth succeeded but web session was not finalized")
            return None, web_error or "Steam web-сессия недоступна."
        os.makedirs(os.path.dirname(session_file), exist_ok=True)
        save_json(session_file, {"steamLoginSecure": cookie_val, "timestamp": time.time()})
        print("[Steam] [✓] Авторизация подтверждена Steam; сессия сохранена.", flush=True)
        return cookie_val, None
    except Exception as e:
        logging.warning("Steam authentication failed (%s)", type(e).__name__)
        return None, f"Ошибка авторизации Steam: {type(e).__name__}. Проверь интернет, логин и пароль."

def _finalize_steam_web_session(steam_id, refresh_token):
    """Exchange an API refresh token for a Community web cookie without persisting secrets."""
    if not isinstance(refresh_token, str) or not refresh_token:
        return None, "Steam не вернул refresh token для web-сессии."
    web = requests.Session()
    web.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36"})
    try:
        response = web.post(
            "https://login.steampowered.com/jwt/finalizelogin",
            data={
                "nonce": refresh_token,
                "sessionid": "".join(random.choices("0123456789abcdef", k=24)),
                "redir": "https://steamcommunity.com/login/home/?goto=",
                "steamID": str(steam_id),
            },
            timeout=15,
        )
        response.raise_for_status()
        payload = response.json()
        transfers = payload.get("transfer_info")
        if not isinstance(transfers, list):
            return None, "Steam не подтвердил web-сессию (нет transfer_info)."
        for transfer in transfers:
            if not isinstance(transfer, dict) or not isinstance(transfer.get("url"), str):
                continue
            params = transfer.get("params")
            if not isinstance(params, dict):
                continue
            web.get(transfer["url"], params=params, timeout=15, allow_redirects=True).raise_for_status()
        cookie = next((c.value for c in web.cookies if c.name == "steamLoginSecure"), None)
        if not cookie or cookie_steam_id(cookie) != str(steam_id):
            return None, "Steam web-сессия не создала проверенный steamLoginSecure cookie."
        return cookie, None
    except (requests.RequestException, ValueError, TypeError):
        logging.warning("Steam web session finalization failed")
        return None, "Не удалось финализировать Steam web-сессию."

INVENTORY_REFRESH_DIAGNOSTICS = {}

def _build_steam_account(account_id, entry):
    return {
        "account_id": account_id,
        "asf_bot": entry["asf_bot"],
        "display_name": entry["display_name"],
        "steam_id": entry["steam_id"],
        "session_file": account_session_path(STEAM_SESSIONS_DIR, account_id),
    }

def load_steam_accounts_state():
    return normalize_accounts_state(load_json(STEAM_ACCOUNTS_FILE, {}))

def get_active_steam_account():
    """The one account every Steam operation uses; None means nothing may touch Steam."""
    state = load_steam_accounts_state()
    if state["active"]:
        return _build_steam_account(state["active"], state["accounts"][state["active"]])
    if state["accounts"]:
        return None
    if STEAM_LOGIN:
        # Single-account mode kept for migration; the SteamID check still applies.
        return {
            "account_id": LEGACY_ACCOUNT_ID,
            "asf_bot": STEAM_LOGIN,
            "display_name": STEAM_LOGIN,
            "steam_id": normalize_steam_id(STEAM_ID),
            "session_file": SESSION_FILE,
        }
    return None

def asf_inventory_summary(bot_name, app_id=753, context_id=6):
    """Return ASF's read-only inventory summary; it is not an asset catalog."""
    if not isinstance(bot_name, str) or not bot_name.strip():
        return None, "Не выбран ASF-аккаунт."
    try:
        require_production_operation("ASF inventory summary")
        ok, result = asf_command(f"inventory {bot_name.strip()}")
    except OperationBlockedError as exc:
        return None, str(exc)
    if not ok or not isinstance(result, str):
        return None, "ASF не вернул сводку инвентаря."
    marker = f"{int(app_id)}" if isinstance(app_id, int) and not isinstance(app_id, bool) else str(app_id)
    context_marker = f"{int(context_id)}" if isinstance(context_id, int) and not isinstance(context_id, bool) else str(context_id)
    matching = [line for line in result.splitlines() if marker in line and context_marker in line]
    return ("\n".join(matching) if matching else result), None

def asf_bots_info():
    """ASF bot name -> {steam_id, online}; (None, reason) when ASF cannot answer."""
    try:
        require_production_operation("ASF bot list")
    except OperationBlockedError as exc:
        return None, str(exc)
    try:
        data = requests.get(ASF_BOTS_URL, timeout=10).json()
    except Exception as exc:
        logging.warning("ASF bot list request failed (%s)", type(exc).__name__)
        return None, f"Нет связи с ASF: {type(exc).__name__}"
    result = data.get("Result") if isinstance(data, dict) and data.get("Success") else None
    if not isinstance(result, dict):
        return None, "ASF не вернул список ботов."
    bots = {}
    for name, info in result.items():
        if isinstance(info, dict):
            bots[str(name)] = {
                "steam_id": normalize_steam_id(info.get("SteamID")),
                "online": bool(info.get("IsConnectedAndLoggedOn", info.get("IsConnectedAndLoggedIn"))),
            }
    return bots, None

def _remember_steam_account_id(account_id, steam_id):
    with SHARED_DATA_LOCK:
        state = load_steam_accounts_state()
        entry = state["accounts"].get(account_id)
        if entry and not entry["steam_id"]:
            entry["steam_id"] = steam_id
            save_json(STEAM_ACCOUNTS_FILE, state)

def resolve_steam_account_id(account):
    """SteamID64 of the account from settings and/or ASF; they must agree when both exist."""
    bots, _bots_error = asf_bots_info()
    asf_id = ((bots or {}).get(account["asf_bot"]) or {}).get("steam_id", "")
    configured = normalize_steam_id(account.get("steam_id"))
    if configured and asf_id and configured != asf_id:
        return "", "SteamID аккаунта в настройках не совпадает с SteamID из ASF. Операции заблокированы."
    steam_id = configured or asf_id
    if not steam_id:
        return "", (
            "SteamID выбранного аккаунта не подтверждён: его нет в настройках, и ASF его не вернул. "
            "Запусти этот аккаунт в ASF и повтори."
        )
    if asf_id and not configured and account["account_id"] != LEGACY_ACCOUNT_ID:
        _remember_steam_account_id(account["account_id"], asf_id)
    return steam_id, None

def get_verified_steam_session(allow_login=True):
    """Active ASF account -> SteamID64 -> its own session; every link must be the same account."""
    account = get_active_steam_account()
    if not account:
        return None, "Активный Steam-аккаунт не выбран. Открой «🔐 Steam аккаунты»."
    steam_id, id_error = resolve_steam_account_id(account)
    if id_error:
        return None, id_error
    account = dict(account, steam_id=steam_id)
    cookie, session_error = get_steam_session(account=account, allow_login=allow_login)
    if session_error or not cookie:
        return None, session_error or "Steam-сессия недоступна."
    mismatch = session_mismatch_error(steam_id, cookie)
    if mismatch:
        return None, mismatch
    return {
        "account_id": account["account_id"],
        "asf_bot": account["asf_bot"],
        "display_name": account["display_name"],
        "steam_id": steam_id,
        "cookie": cookie,
    }, None

def inventory_cache_account_error(cache_data):
    """Block a stock cache that was built for a different Steam account."""
    configured_mode = bool(load_steam_accounts_state()["accounts"])
    return cache_binding_error(cache_data, get_active_steam_account(), configured_mode)

def inventory_cache_path(account):
    if not isinstance(account, dict):
        raise ValueError("Активный Steam-аккаунт не подтверждён.")
    return os.path.join(DATA_DIR, account_cache_name(account["account_id"], account["steam_id"]))

def load_verified_inventory_cache():
    with SHARED_DATA_LOCK:
        return _load_verified_inventory_cache_locked()

def _load_verified_inventory_cache_locked():
    account, error = get_verified_steam_session(allow_login=False)
    if error or not account:
        return None, None, error or "Steam-аккаунт не подтверждён."
    current = get_active_steam_account()
    if not current or current["account_id"] != account["account_id"] or (
        normalize_steam_id(current.get("steam_id")) != account["steam_id"]
    ):
        return None, None, "Steam-аккаунт изменился; склад недоступен."
    path = inventory_cache_path(account)
    cache = load_json(path, {})
    if not cache:
        return None, path, "Кэш склада отсутствует. Обнови склад выбранного аккаунта."
    error = cache_binding_error(cache, account, True)
    if error:
        return None, path, error
    return cache, path, None

def reservation_matches_cache(reservation, cache):
    if not isinstance(reservation, dict) or not isinstance(cache, dict):
        return False
    binding = cache.get("steam_account")
    if not isinstance(binding, dict):
        return False
    if reservation.get("steam_id") != binding.get("steam_id"):
        return False
    account_id = reservation.get("account_id")
    if account_id == binding.get("account_id"):
        return True
    active = get_active_steam_account()
    return bool(
        account_id == "cisternamnesty"
        and binding.get("account_id") == LEGACY_ACCOUNT_ID
        and active and active.get("asf_bot") == "cisternamnesty"
    )

def migrate_legacy_steam_reservations(bots):
    """Bind old reservations using only a SteamID reported by the named ASF bot."""
    ledger = load_funpay_orders()
    database = load_voucher_database()
    reservations = [
        record.get("reservation") for record in ledger["orders"].values()
        if isinstance(record, dict) and record.get("reservation") is not None
    ]
    vouchers = database.get("vouchers", {})
    unbound = any(
        isinstance(reservation, dict)
        and "account_id" not in reservation and "steam_id" not in reservation
        for reservation in reservations
    ) or any(
        isinstance(voucher, dict) and voucher.get("reserved_asset_ids")
        and voucher.get("steam_account") is None
        for voucher in vouchers.values()
    )
    if not unbound:
        return
    steam_id = normalize_steam_id((bots.get("cisternamnesty") or {}).get("steam_id"))
    if not steam_id:
        raise ValueError("ASF не подтвердил SteamID аккаунта cisternamnesty; миграция резервов остановлена.")
    state = load_steam_accounts_state()
    known = state["accounts"].get("cisternamnesty")
    if known and (known["asf_bot"] != "cisternamnesty" or (
        known["steam_id"] and known["steam_id"] != steam_id
    )):
        raise ValueError("SteamID cisternamnesty расходится с настройками; миграция остановлена.")
    ledger, database, changed = bind_legacy_reservations(
        ledger, database,
        {"account_id": "cisternamnesty", "asf_bot": "cisternamnesty", "steam_id": steam_id},
    )
    if changed:
        ASSET_RELEASE_JOURNAL.commit(
            uuid.uuid4().hex,
            {os.path.basename(FP_ORDERS_FILE): ledger, os.path.basename(DB_FILE): database},
        )

def list_steam_accounts():
    state = load_steam_accounts_state()
    bots, bots_error = asf_bots_info()
    bots = bots or {}
    rows = []
    for account_id, entry in state["accounts"].items():
        info = bots.get(entry["asf_bot"], {})
        rows.append({
            "account_id": account_id,
            "display_name": entry["display_name"],
            "steam_id": entry["steam_id"] or info.get("steam_id", ""),
            "online": info.get("online"),
            "active": account_id == state["active"],
        })
    for name, info in bots.items():
        if name not in state["accounts"] and is_valid_account_id(name):
            rows.append({
                "account_id": name,
                "display_name": name,
                "steam_id": info.get("steam_id", ""),
                "online": info.get("online"),
                "active": False,
            })
    legacy = None if state["accounts"] else get_active_steam_account()
    if legacy:
        rows.insert(0, {
            "account_id": LEGACY_ACCOUNT_ID,
            "display_name": legacy["display_name"] + " (одиночный режим)",
            "steam_id": legacy["steam_id"],
            "online": bots.get(legacy["asf_bot"], {}).get("online"),
            "active": True,
        })
    return rows, bots_error

def _steam_account_switch_blocker(target_id, target_steam_id):
    """Reserved cards belong to the account they were picked from; do not switch under them."""
    try:
        with funpay_orders_lock:
            orders = load_funpay_orders().get("orders", {})
            vouchers = load_voucher_reservations()
            owners = reserved_asset_owners(orders, vouchers)
            target = {"account_id": target_id, "steam_id": target_steam_id}
            bindings = []
            in_flight = False
            for record in orders.values():
                in_flight = in_flight or record.get("status") == "sending"
                if record.get("status") == "cancelled" or not record.get("reservation"):
                    continue
                bindings.append(record["reservation"])
            for voucher in vouchers.values():
                in_flight = in_flight or voucher.get("delivery_state") == "sending"
                if not voucher.get("reserved_asset_ids"):
                    continue
                bindings.append(voucher.get("steam_account"))
            with delivery_transport_condition:
                in_flight = in_flight or active_delivery_transports > 0
            if in_flight:
                return "Steam-выдача выполняется; переключение аккаунта заблокировано."
            if owners and not in_flight and normalize_steam_id(target_steam_id) and all(
                isinstance(binding, dict)
                and binding.get("account_id") == target["account_id"]
                and binding.get("steam_id") == target["steam_id"]
                for binding in bindings
            ):
                return None
    except Exception as exc:
        logging.warning("Steam account switch check failed (%s)", type(exc).__name__)
        return "Не удалось проверить резервы карточек; переключение аккаунта заблокировано."
    if owners:
        return (
            f"Есть незавершённые резервы карточек ({len(owners)} шт.). Сначала заверши или сверь "
            "заказы и коды, затем переключай Steam-аккаунт."
        )
    return None

def select_steam_account(account_id):
    """Make account_id the only account for Steam operations. Returns (ok, message)."""
    if not is_valid_account_id(account_id) or account_id == LEGACY_ACCOUNT_ID:
        return False, "Некорректный Steam-аккаунт."
    rows, _error = list_steam_accounts()
    row = next((item for item in rows if item["account_id"] == account_id), None)
    if not row:
        return False, "Аккаунт не найден среди настроенных и ASF-ботов."
    bots, bots_error = asf_bots_info()
    with SHARED_DATA_LOCK:
        try:
            migrate_legacy_steam_reservations(bots or {})
        except (ValueError, FunPayOrderLedgerError, AssetReleaseTransactionError) as exc:
            return False, str(exc)
        state = load_steam_accounts_state()
        if state["active"] == account_id:
            return True, "Этот аккаунт уже активен."
        blocker = _steam_account_switch_blocker(account_id, row["steam_id"])
        if blocker:
            return False, blocker
        entry = state["accounts"].setdefault(
            account_id,
            {"asf_bot": account_id, "display_name": account_id, "steam_id": ""},
        )
        if not entry["steam_id"] and row["steam_id"]:
            entry["steam_id"] = row["steam_id"]
        state["active"] = account_id
        save_json(STEAM_ACCOUNTS_FILE, state)
    return True, "Активный Steam-аккаунт изменён. Склад прежнего аккаунта больше не используется."

def check_active_steam_account():
    """Verify ASF account, SteamID and the saved session without logging in. Returns (ok, text)."""
    ctx, error = get_verified_steam_session(allow_login=False)
    if error:
        return False, "❌ " + error
    return True, (
        "✅ Steam-аккаунт подтверждён\n\n"
        f"Аккаунт: {ctx['display_name']}\nSteamID: {ctx['steam_id']}"
    )

def update_inventory_cache():
    try:
        require_production_operation("Steam inventory request")
    except OperationBlockedError as exc:
        return None, str(exc)

    account_ctx, session_error = get_verified_steam_session()
    if session_error or not account_ctx:
        # Without a verified session Steam may answer another/empty inventory; never cache that.
        return None, f"Не удалось получить Steam-сессию: {session_error or 'сессия пуста'} Кэш склада не изменён."
    steam_id = account_ctx["steam_id"]
    session_id = "".join(random.choices("0123456789abcdef", k=24))
    cookies = {"sessionid": session_id, "Steam_Language": "russian", "steamLoginSecure": account_ctx["cookie"]}

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Referer": f"https://steamcommunity.com/profiles/{steam_id}/inventory/"
    }
    url = f"https://steamcommunity.com/inventory/{steam_id}/753/6"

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
            raise SteamInventoryRateLimitError("HTTP 429")
        response.raise_for_status()
        return response.json()

    try:
        assets, descriptions = collect_inventory_pages(fetch_inventory_page)
    except SteamInventoryRateLimitError:
        return None, "Steam вернул ошибку 429. Подожди 2 минуты."
    except SteamInventoryPaginationError as e:
        return None, str(e)
    except Exception as e:
        # Never replace the existing cache with a partial inventory snapshot.
        return None, f"Ошибка чтения инвентаря: {type(e).__name__}. Кэш склада не изменён."

    games = {}
    total_cards = 0
    card_candidates_count = 0
    normal_cards_count = 0
    for asset in assets:
        key = f"{asset['classid']}_{asset['instanceid']}"
        desc = descriptions.get(key, {})
        tags = desc.get("tags", [])
        is_card = any(t.get("internal_name") == "item_class_2" for t in tags)
        is_normal = any(t.get("internal_name") == "cardborder_0" for t in tags)
        if is_card:
            card_candidates_count += 1
        if not (is_card and is_normal):
            continue
        normal_cards_count += 1
        game_name = "Неизвестная игра"
        for t in tags:
            if t.get("category") == "Game":
                game_name = t.get("localized_tag_name", "Неизвестная игра")
                break
        card_name = desc.get("market_hash_name", desc.get("name", "Card"))
        available_assets = games.setdefault(game_name, {}).setdefault(card_name, [])
        # Keep the known card type even when none of its assets can be traded:
        # dropping it would let the remaining types look like a complete set.
        if type(desc.get("tradable")) is not int or desc["tradable"] != 1:
            continue
        total_cards += 1
        available_assets.append(str(asset["assetid"]))

    def fetch_badge_page(app_id):
        try:
            response = requests.get(
                f"https://steamcommunity.com/profiles/{steam_id}/gamecards/{app_id}/",
                params={"l": "english"}, headers=headers, cookies=cookies, timeout=10,
            )
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            raise SteamCardCatalogError("Каталог Steam недоступен.") from exc

    games, card_catalog = complete_inventory_catalog(games, fetch_badge_page)
    cache_data = {
        "updated_at": time.time(),
        "total_cards": total_cards,
        "games": games,
        "card_catalog_version": 1,
        "card_catalog": card_catalog,
        "steam_account": {"account_id": account_ctx["account_id"], "steam_id": steam_id},
    }
    # Steam keeps items in inventory while a trade offer is pending. Exclude every
    # asset held by a pending/uncertain offer so the next refresh cannot sell it twice.
    with funpay_orders_lock:
        order_data = load_funpay_orders()
        vouchers = load_voucher_reservations()
        with delivery_lock:
            current = get_active_steam_account()
            if (
                not current
                or current.get("account_id") != account_ctx["account_id"]
                or normalize_steam_id(current.get("steam_id")) != steam_id
            ):
                return None, "Steam-аккаунт изменился во время обновления. Кэш склада не изменён."
            cache_path = inventory_cache_path(account_ctx)
            existing = load_json(cache_path, {})
            if existing and cache_binding_error(existing, account_ctx, True):
                return None, "Существующий кэш принадлежит другому аккаунту; кэш не изменён."
            cache_data = apply_reserved_assets_to_cache(
                cache_data,
                orders=order_data.get("orders", {}),
                vouchers=vouchers,
            )
            save_json(cache_path, cache_data)
    # Aggregated counters only: no Steam objects, cookies or tokens.
    INVENTORY_REFRESH_DIAGNOSTICS.clear()
    INVENTORY_REFRESH_DIAGNOSTICS.update(
        items_count=len(assets),
        descriptions_count=len(descriptions),
        card_candidates_count=card_candidates_count,
        normal_cards_count=normal_cards_count,
        total_cards=cache_data.get("total_cards", 0),
    )
    logging.info("Inventory refresh counters: %s", dict(INVENTORY_REFRESH_DIAGNOSTICS))
    return cache_data, None

def count_available_sets(cache_data):
    games = cache_data.get("games", {})
    total_sets = 0
    details = []
    for game_name, cards_dict in sorted(games.items(), key=lambda x: len(x[1])):
        if not game_catalog_verified(cache_data, game_name, cards_dict):
            continue
        unique_count = len(cards_dict)
        if unique_count >= 5:
            sets_in_game = min(len(aids) for aids in cards_dict.values())
            if sets_in_game > 0:
                total_sets += sets_in_game
                details.append((game_name, unique_count, sets_in_game))
    return total_sets, details

def pick_cards_for_sets(sets_needed, orders=None, vouchers=None):
    cache_data, _cache_path, account_error = load_verified_inventory_cache()
    if account_error:
        return None, None, account_error
    # Refresh the exclusion set on every selection. Items can remain in Steam's
    # inventory while a trade offer is pending and must not be offered twice.
    cache_data = apply_reserved_assets_to_cache(
        cache_data, orders=orders, vouchers=vouchers
    )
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
        if not game_catalog_verified(cache_data, game_name, cards_dict):
            continue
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
    cache_data["total_cards"] = sum(
        len(asset_ids) for cards in games.values() for asset_ids in cards.values()
    )
    return selected_assets, (cache_data, picked_games_info, asset_locations), None

def send_trade_offer(trade_url, asset_ids, code, *, report_pre_send_failure=False):
    """Create one Steam trade offer and distinguish definite failure from uncertain outcome."""
    if str(code).startswith("FunPay-"):
        outcome = "failed_before_send" if report_pre_send_failure else "failed"
        return outcome, "Реальная выдача FunPay приостановлена.", None

    try:
        require_production_operation("Steam trade offer")
    except OperationBlockedError as exc:
        return "unknown", str(exc), None

    normalized_url = extract_steam_trade_url(trade_url)
    if not normalized_url:
        return ("failed_before_send" if report_pre_send_failure else "failed"), "Неверная Steam trade-ссылка (требуются partner и token).", None
    parsed = urllib.parse.urlparse(normalized_url)
    params = urllib.parse.parse_qs(parsed.query)
    partner_id = params.get("partner", [None])[0]
    token = params.get("token", [None])[0]
    if not partner_id or not partner_id.isdigit() or not token:
        return ("failed_before_send" if report_pre_send_failure else "failed"), "Неверная Steam trade-ссылка (отсутствует partner или token).", None

    if (
        not isinstance(asset_ids, (list, tuple)) or not asset_ids
        or any(
            type(value) not in (str, int)
            or not re.fullmatch(r"[1-9][0-9]*", str(value))
            for value in asset_ids
        )
        or len({str(value) for value in asset_ids}) != len(asset_ids)
    ):
        return ("failed_before_send" if report_pre_send_failure else "failed"), "Список карточек пуст, повреждён или содержит повторы; обмен не отправлен.", None
    asset_ids = [str(value) for value in asset_ids]

    partner_steamid64 = str(int(partner_id) + 76561197960265728)
    account_ctx, err = get_verified_steam_session()
    if err or not account_ctx:
        return ("failed_before_send" if report_pre_send_failure else "failed"), err or "Steam-сессия недоступна.", None

    session_id = "".join(random.choices("0123456789abcdef", k=24))
    cookies = {"sessionid": session_id, "steamLoginSecure": account_ctx["cookie"]}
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
            data=form_data, cookies=cookies, headers=headers, timeout=20,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        # A read timeout can happen after Steam has already created the offer.
        # Quarantine the items and do not automatically repeat the POST.
        return "unknown", f"Связь со Steam прервалась ({type(exc).__name__}); результат неясен.", None

    if 300 <= response.status_code < 400:
        return "unknown", "Steam перенаправил запрос; требуется сверка истории обменов.", None
    if response.status_code >= 500:
        return "unknown", f"Steam вернул HTTP {response.status_code}; результат создания предложения неясен.", None
    try:
        res_json = response.json()
    except (ValueError, requests.RequestException):
        if response.status_code >= 400:
            return "failed", f"Steam отклонил запрос (HTTP {response.status_code}).", None
        return "unknown", "Steam вернул непонятный ответ; результат создания предложения неясен.", None

    if response.status_code >= 400:
        return "failed", f"Steam отклонил запрос (HTTP {response.status_code}).", None
    if not isinstance(res_json, dict):
        return "unknown", "Steam вернул непонятный ответ; проверь историю обменов перед повтором.", None
    if "tradeofferid" not in res_json:
        if isinstance(res_json.get("strError"), str) and res_json["strError"].strip():
            return "failed", "Steam отклонил создание trade offer.", None
        return "unknown", "Steam не вернул ID предложения; проверь историю обменов перед повтором.", None

    if type(res_json["tradeofferid"]) not in (str, int) or not re.fullmatch(
        r"[1-9][0-9]{0,19}", str(res_json["tradeofferid"])
    ):
        return "unknown", "Steam вернул некорректный ID предложения; требуется сверка истории обменов.", None
    offer_id = str(res_json["tradeofferid"])
    time.sleep(2)
    confirmation_ok, _confirmation_message = asf_command(f"2faok {account_ctx['asf_bot']}")
    if confirmation_ok:
        return "sent", f"Предложение Steam #{offer_id} создано; ASF подтвердил запрос подтверждения.", offer_id
    return (
        "created_unconfirmed",
        f"Предложение Steam #{offer_id} уже создано, но ASF не подтвердил автоматическое подтверждение. Повторно не отправлять.",
        offer_id,
    )


def execute_delivery(
    chat_id, code, trade_url, db=None, *, offer_transport, report_pre_send_failure=False
):
    """Reserve and send one code-backed delivery without holding the stock lock on I/O."""
    normalized_url = extract_steam_trade_url(trade_url)
    if not normalized_url:
        bot.send_message(chat_id, "❌ Неверная или неоднозначная Steam trade-ссылка.")
        return False
    partner_match = re.search(r"(?:\?|&)partner=(\d+)(?:&|$)", normalized_url)
    if not partner_match:
        bot.send_message(chat_id, "❌ В Steam trade-ссылке не удалось проверить ID получателя.")
        return False
    steam_partner_id = partner_match.group(1)

    with delivery_lock:
        current_db = load_voucher_database()
        voucher = current_db.get("vouchers", {}).get(code)
        if not isinstance(voucher, dict) or voucher.get("used"):
            bot.send_message(chat_id, "❌ Этот пин-код не найден или уже был активирован ранее!")
            return False
        if (
            voucher.get("platform", "funpay") == "funpay"
            and offer_transport is globals().get("send_trade_offer")
        ):
            bot.send_message(chat_id, "⚠️ Реальная выдача FunPay приостановлена. Обратись к оператору.")
            return False
        redemption_block = voucher_redemption_block_reason(voucher)
        if redemption_block:
            bot.send_message(chat_id, f"⚠️ Выдача кода заблокирована: {redemption_block}")
            return False
        if (
            voucher.get("delivery_chat_id") is not None
            and str(voucher["delivery_chat_id"]) != str(chat_id)
        ):
            bot.send_message(
                chat_id,
                "⛔ Этот код уже привязан к другому Telegram-покупателю; выдача остановлена.",
            )
            return False
        if (
            voucher.get("steam_partner_id") is not None
            and str(voucher["steam_partner_id"]) != steam_partner_id
        ):
            bot.send_message(
                chat_id,
                "⛔ Для этого кода уже зафиксирован другой Steam-получатель; выдача остановлена.",
            )
            return False
        if voucher.get("sets") not in {1, 5}:
            bot.send_message(chat_id, "⛔ В коде некорректное количество сетов; нужна ручная проверка.")
            return False

        is_funpay_retry = (
            voucher.get("platform", "funpay") == "funpay"
            and voucher.get("delivery_state") == "failed"
        )
        if is_funpay_retry:
            selected_assets = voucher.get("reserved_asset_ids")
            updated_cache, _cache_path, cache_error = load_verified_inventory_cache()
            if (
                not isinstance(selected_assets, list)
                or not selected_assets
                or any(
                    not isinstance(asset, (str, int))
                    or isinstance(asset, bool)
                    or not str(asset).isdigit()
                    for asset in selected_assets
                )
                or len({str(asset) for asset in selected_assets}) != len(selected_assets)
                or not voucher.get("delivery_chat_id")
                or not voucher.get("steam_partner_id")
                or not isinstance(voucher.get("steam_account"), dict)
                or not voucher["steam_account"].get("account_id")
                or not voucher["steam_account"].get("steam_id")
                or cache_error
                or not reservation_matches_cache(voucher.get("steam_account"), updated_cache)
                or inventory_cache_freshness_error(updated_cache)
            ):
                bot.send_message(chat_id, "⛔ Резерв повторной выдачи не подтверждён; нужна ручная проверка.")
                return False
            try:
                owners = reserved_asset_owners(
                    load_funpay_orders().get("orders", {}),
                    current_db.get("vouchers", {}),
                )
            except FunPayOrderLedgerError:
                logging.exception("Cannot verify ownership of voucher retry reservation.")
                bot.send_message(chat_id, "⛔ Владельца резерва не удалось проверить; нужна ручная проверка.")
                return False
            reserved_ids = {str(asset) for asset in selected_assets}
            games = updated_cache.get("games")
            if any(owners.get(asset) != f"код {code}" for asset in reserved_ids) or not isinstance(games, dict):
                bot.send_message(chat_id, "⛔ Резерв повторной выдачи не подтверждён; нужна ручная проверка.")
                return False
            found = []
            picked_games_info = []
            total_sets = 0
            for game, cards in games.items():
                if not isinstance(cards, dict):
                    continue
                counts = []
                for assets in cards.values():
                    if not isinstance(assets, list):
                        counts.append(0)
                        continue
                    matches = [str(asset) for asset in assets if str(asset) in reserved_ids]
                    found.extend(matches)
                    counts.append(len(matches))
                if any(counts):
                    if len(counts) < 5 or not counts[0] or len(set(counts)) != 1:
                        bot.send_message(chat_id, "⛔ Состав резерва не подтверждён; нужна ручная проверка.")
                        return False
                    total_sets += counts[0]
                    picked_games_info.append(f"{game} ({counts[0]} сет. по {len(counts)} карт)")
            if len(found) != len(reserved_ids) or set(found) != reserved_ids or total_sets != voucher["sets"]:
                bot.send_message(chat_id, "⛔ Состав резерва не подтверждён; нужна ручная проверка.")
                return False
            selected_assets = list(selected_assets)
        else:
            selected_assets, cache_bundle, err = pick_cards_for_sets(
                voucher["sets"],
                orders=load_funpay_orders().get("orders", {}),
                vouchers=current_db.get("vouchers", {}),
            )
            if err:
                bot.send_message(chat_id, f"❌ {err}")
                return False

            updated_cache, picked_games_info, _asset_locations = cache_bundle
            voucher["reserved_asset_ids"] = list(selected_assets)
            voucher["steam_account"] = dict(updated_cache["steam_account"])
        attempt_id = begin_delivery_attempt(
            voucher,
            state_field="delivery_state",
            allowed_states={None, "failed"},
            recipient_field="steam_partner_id",
            recipient_id=steam_partner_id,
            asset_ids_field="reserved_asset_ids",
            buyer_field="delivery_chat_id",
            buyer_id=str(chat_id),
        )
        if attempt_id is None:
            if not is_funpay_retry:
                voucher.pop("reserved_asset_ids", None)
            bot.send_message(
                chat_id,
                "⛔ Не удалось атомарно закрепить покупателя, получателя и резерв. Повтори обращение к продавцу.",
            )
            return False
        platform_tag = str(voucher.get("platform", "funpay")).upper()
        save_json(DB_FILE, current_db)

    bot.send_message(
        chat_id,
        f"Код {code} проверен! Резерв сохранён, отправляю предложение для подтверждённого Steam-получателя...",
    )
    filtered_cache = updated_cache
    if not begin_delivery_transport():
        outcome, result_msg, offer_id = (
            "unknown",
            "Процесс завершает работу; новая отправка не начиналась.",
            None,
        )
    else:
        try:
            outcome, result_msg, offer_id = offer_transport(
                normalized_url, selected_assets, code,
                **({"report_pre_send_failure": True} if report_pre_send_failure else {}),
            )
        except Exception as exc:
            logging.error(
                "Code-backed Steam delivery raised after attempt start (code=%s, error=%s).",
                code,
                type(exc).__name__,
            )
            outcome, result_msg, offer_id = (
                "unknown",
                f"Отправка завершилась исключением {type(exc).__name__}; результат неизвестен.",
                None,
            )
        finally:
            finish_delivery_transport()

    with delivery_lock:
        current_db = load_voucher_database()
        voucher = current_db["vouchers"].get(code)
        if (
            not isinstance(voucher, dict)
            or voucher.get("delivery_attempt_id") != attempt_id
        ):
            logging.error("Voucher %s changed during Steam delivery; manual reconciliation required.", code)
            return False
        is_funpay_voucher = voucher.get("platform", "funpay") == "funpay"
        pre_send_failure = is_funpay_voucher and outcome == "failed_before_send" and offer_id is None
        if is_funpay_voucher:
            if outcome == "failed_before_send":
                outcome = "failed" if pre_send_failure else "unknown"
            elif outcome == "failed":
                outcome = "unknown"
        result_state = complete_delivery_attempt(
            voucher,
            state_field="delivery_state",
            attempt_id=attempt_id,
            outcome=outcome,
            offer_id=offer_id,
            sent_state="sent",
            uncertain_state="uncertain",
            failed_state="failed",
            created_unconfirmed_state="created_unconfirmed",
            asset_ids_field="reserved_asset_ids",
            release_assets_on_failure=not is_funpay_voucher,
        )
        if result_state == "stale":
            return False
        if is_funpay_voucher:
            if pre_send_failure and result_state == "failed":
                voucher["delivery_pre_send_failure_attempt_id"] = attempt_id
            else:
                voucher.pop("delivery_pre_send_failure_attempt_id", None)
        outcome = voucher.get("delivery_outcome")
        voucher["delivery_error"] = str(result_msg)[:300] if outcome != "sent" else None
        if outcome in {"sent", "created_unconfirmed"}:
            voucher["used"] = True
            voucher["used_at"] = int(time.time())
            voucher.pop("delivery_error", None)
        save_json(DB_FILE, current_db)

    if outcome == "unknown":
        bot.send_message(
            chat_id,
            "⚠️ Результат отправки Steam неизвестен. Код и карточки заблокированы; не отправляй код повторно. Нужна ручная сверка Steam.",
        )
        pending_customer_codes.pop(chat_id, None)
        return False
    if outcome == "failed":
        failure_summary = (
            "Отправка не выполнена:"
            if is_funpay_voucher else "Steam явно отклонил запрос; предложение не создано:"
        )
        bot.send_message(
            chat_id,
            f"⚠️ {failure_summary}\n{result_msg}\n\n"
            "Код можно повторить только для того же Telegram-покупателя и Steam-аккаунта.",
        )
        pending_customer_codes[chat_id] = code
        return False
    if outcome not in {"sent", "created_unconfirmed"} or not offer_id:
        return False

    try:
        with delivery_lock:
            latest_cache, cache_path, cache_error = load_verified_inventory_cache()
            if cache_error or latest_cache.get("steam_account") != updated_cache.get("steam_account"):
                raise ValueError("Аккаунт склада изменился после начала выдачи.")
            latest_vouchers = load_voucher_reservations()
            filtered_cache = apply_reserved_assets_to_cache(
                latest_cache,
                vouchers=latest_vouchers,
            )
            save_json(cache_path, filtered_cache)
    except Exception as exc:
        logging.error(
            "Could not persist filtered inventory cache after offer creation (%s).",
            type(exc).__name__,
        )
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

    if current_db.get("admin_id"):
        rem_sets, _ = count_available_sets(filtered_cache)
        stock_warning = ""
        if rem_sets < 5:
            stock_warning = "\n🚨 Критический остаток: меньше 5 полных сетов. Обнови склад и проверь запас."
        elif rem_sets < 10:
            stock_warning = "\n⚠️ Низкий остаток: меньше 10 полных сетов. Проверь запас."
        label = "создано" if outcome == "sent" else "создано, подтверждение требует проверки"
        bot.send_message(
            current_db["admin_id"],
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
    cache, _cache_path, cache_error = load_verified_inventory_cache()
    if cache_error:
        return "⚠️ Склад недоступен: " + cache_error
    try:
        effective_cache = apply_reserved_assets_to_cache(cache) if cache else cache
        total_sets, _ = count_available_sets(effective_cache) if effective_cache else (0, [])
    except (FunPayOrderLedgerError, AssetReleaseTransactionError):
        return "⚠️ Склад недоступен: не удалось подтвердить резервы заказов."
    summary = summarize_sales(
        db.get("vouchers", {}),
        total_sets,
        cache.get("updated_at") if isinstance(cache, dict) else None,
    )

    lines = ["📈 **ПРОДАЖИ И СОСТОЯНИЕ СКЛАДА**"]
    lines.append(f"📦 Доступных полных сетов: **{summary['stock_sets']}**")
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


def build_supplier_dashboard_text():
    """Read configured supplier balances/catalogs only in production mode."""
    lines = ["<b>🏪 ПОСТАВЩИКИ</b>", ""]
    littlefox_key = os.getenv("LITTLEFOX_API_KEY", "").strip()
    gengine_key = os.getenv("GENGINE_API_KEY", "").strip()
    if not littlefox_key:
        lines.extend(["• LittleFox API: ⚪ ключ не настроен.", ""])
    else:
        try:
            require_production_operation("LittleFox supplier read")
            client = LittleFoxClient(littlefox_key)
            account = client.get_account(currency="RUB")
            catalog = client.list_products(limit=10, lang="ru", currency="RUB")
            access = "доступен" if account.api_access == "enabled" else "ограничен"
            rpm = (f"{account.requests_per_minute} запросов/мин"
                   if account.requests_per_minute is not None else "лимит неизвестен")
            lines.extend([
                f"• LittleFox API: 🟢 {access}",
                f"• Баланс: <b>{html.escape(account.balance)} {html.escape(account.currency)}</b>",
                f"• В резерве у поставщика: {html.escape(account.held)} {html.escape(account.currency)}",
                f"• Лимит API: {html.escape(rpm)}",
                f"• В каталоге: {catalog.total} товаров",
                "<b>LittleFox · доступные товары</b>",
            ])
            for product in catalog.items:
                stock = "∞" if product.stock_unlimited else str(product.stock or 0)
                category = f" · {html.escape(product.category)}" if product.category else ""
                lines.append(
                    f"• {html.escape(product.name)}{category} — "
                    f"{html.escape(product.price)} {html.escape(product.currency)}; остаток: {stock}"
                )
            if not catalog.items:
                lines.append("Доступных товаров LittleFox пока нет.")
            if catalog.has_more:
                lines.append("Показана первая страница каталога LittleFox.")
            lines.append("")
        except OperationBlockedError:
            lines.extend(["• LittleFox API: 🟡 ключ задан; внешний запрос заблокирован безопасным режимом.", ""])
        except LittleFoxApiError as exc:
            logging.warning("LittleFox supplier dashboard read failed (%s)", type(exc).__name__)
            lines.extend(["• LittleFox API: ⚠️ " + html.escape(str(exc)), ""])

    if not gengine_key:
        lines.extend(["• G-Engine API: ⚪ ключ не настроен.", ""])
    else:
        try:
            require_production_operation("G-Engine supplier read")
            client = GEngineClient(gengine_key)
            balance, currency = client.get_balance()
            catalog = client.list_products(limit=10)
            lines.extend([
                "• G-Engine API: 🟢 подключён (доступ только на чтение)",
                f"• Баланс: <b>{html.escape(balance)} {html.escape(currency)}</b>",
                f"• В каталоге ключей: {catalog.total} товаров",
                "<b>G-Engine · каталог ключей</b>",
            ])
            for product in catalog.items:
                price = f" — {html.escape(product.price)}" if product.price is not None else ""
                lines.append(f"• {html.escape(product.name)}{price} · ID {product.product_id}")
            if not catalog.items:
                lines.append("Товаров в каталоге G-Engine пока нет.")
            if catalog.has_more:
                lines.append("Показана первая страница каталога G-Engine.")
            lines.append("")
        except OperationBlockedError:
            lines.extend(["• G-Engine API: 🟡 ключ задан; внешний запрос заблокирован безопасным режимом.", ""])
        except GEngineApiError as exc:
            logging.warning("G-Engine supplier dashboard read failed (%s)", type(exc).__name__)
            lines.extend(["• G-Engine API: ⚠️ " + html.escape(str(exc)), ""])

    lines.append("Экран только читает балансы и каталоги. Покупки и списания отключены; создание заказов не реализовано.")
    return "\n".join(lines)


def _get_playerok_monitor_status():
    if playerok_monitor is None:
        one_set_id = safe_playerok_id(os.getenv("PLAYEROK_ITEM_1_SET_ID", ""))
        five_set_id = safe_playerok_id(os.getenv("PLAYEROK_ITEM_5_SET_ID", ""))
        return {
            "state": "not_configured" if not os.getenv("PLAYEROK_TOKEN", "").strip() else "stopped",
            "username": None,
            "last_event_at": None,
            "last_error": None,
            "configured": bool(os.getenv("PLAYEROK_TOKEN", "").strip()),
            "one_set_mapping_ready": bool(one_set_id),
            "five_set_mapping_ready": bool(five_set_id),
            "mappings_distinct": bool(one_set_id and five_set_id and one_set_id != five_set_id),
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
        "reconnecting": "Повторное подключение",
        "authentication_error": "Ошибка авторизации",
        "missing_dependency": "Не установлена дополнительная библиотека",
        "error": "Ошибка подключения",
    }
    lines = ["<b>🔵 PLAYEROK — ПАНЕЛЬ ПРОДАВЦА</b>"]
    lines.append(f"Подключение: <b>{html.escape(state_labels.get(state.get('state'), str(state.get('state', 'неизвестно'))))}</b>")
    if state.get("username"):
        lines.append(f"Аккаунт: <code>{html.escape(str(state['username']))}</code>")
    if state.get("last_error"):
        lines.append(f"Последняя ошибка: <code>{html.escape(str(state['last_error']))}</code>")
    if state.get("state") == "reconnecting" and state.get("retry_in_seconds") is not None:
        retry_in = max(0, int(state["retry_in_seconds"]))
        lines.append(f"Следующая попытка подключения: примерно через <b>{retry_in}</b> сек.")
    if state.get("last_event_error"):
        lines.append(
            "⚠️ Ошибка обработки события: <code>"
            + html.escape(str(state["last_event_error"]))
            + "</code>. Проверьте пропущенные события вручную."
        )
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
            "⚠️ Ошибка сверки: <code>"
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
    status_changed = False
    conflict_deal_id = None
    try:
        with playerok_orders_lock:
            ledger = load_playerok_orders(PLAYEROK_ORDERS_FILE)
            orders = ledger["orders"]
            if deal_id:
                previous = orders.get(str(deal_id))
                previous_status = previous.get("platform_status") if isinstance(previous, dict) else None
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
                status_changed = not created and record.get("platform_status") != previous_status
                if record.get("mapping_conflict") and record["deal_id"] not in previous_conflicts:
                    conflict_deal_id = record["deal_id"]
            if event.get("has_trade_url") and event.get("chat_id"):
                matched, trade_link_result = mark_trade_url_received(
                    orders, chat_id=event["chat_id"], deal_id=deal_id, message_id=event.get("message_id"),
                    unmatched_messages=ledger.get("unmatched_trade_messages"),
                )
                if matched is not None:
                    record = matched
                    changed = changed or trade_link_result in {"recorded", "recorded_repeat"}
                elif trade_link_result in {"unmatched", "ambiguous"} and event.get("message_id"):
                    remember_unmatched_trade_message(ledger, chat_id=event["chat_id"], message_id=event["message_id"])
                    changed = True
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
            f"⚠️ Конфликт лота, количества или чата в сделке Playerok <code>{html.escape(str(conflict_deal_id))}</code>. Требуется ручная проверка.",
            parse_mode="HTML",
        )
    needs_review = record and record.get("fulfillment_status") in {"needs_review", "manual_review", "problem"}
    if created and (not event.get("is_initial_sync") or needs_review):
        sets_text = str(record.get("sets")) if record and record.get("sets") in (1, 5) else "не определено"
        item_name = html.escape(str(record.get("item_name") or "лот не сопоставлен")) if record else "лот не сопоставлен"
        review = " Требуется ручная проверка сделки." if needs_review or not record else ""
        bot.send_message(
            admin_id,
            f"🛒 <b>Новая сделка Playerok</b>\nID: <code>{html.escape(str(deal_id))}</code>\nЛот: {item_name}\nКоличество: {sets_text} сет.\nСтатус: <code>{html.escape(str(record.get('platform_status', 'unknown')))}</code>.\nАвтовыдача выключена.{review}",
            parse_mode="HTML",
        )
    elif status_changed and record and record.get("platform_status") in {"sent", "confirmed", "rolled_back", "problem", "problem_resolved"}:
        review = " Требуется ручная проверка." if record.get("platform_status") == "problem_resolved" else ""
        bot.send_message(
            admin_id,
            f"🔔 <b>Изменение сделки Playerok</b>\nID: <code>{html.escape(str(record.get('deal_id')))}</code>\nСтатус: <code>{html.escape(str(record.get('platform_status')))}</code>\nАвтовыдача остаётся выключенной.{review}",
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
    if state not in {
        "listening", "reconnecting", "authentication_error",
        "missing_dependency", "error", "blocked_by_policy",
    }:
        return
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    if not admin_id:
        return
    messages = {
        "listening": (
            ("⚠️ " if status.get("last_sync_error") or status.get("last_event_error") else "🟢 ")
            + "Playerok: аккаунт авторизован, слушатель событий запущен. "
            f"Последняя сверка: просмотрено открытых сделок: {int(status.get('last_sync_count') or 0)}. "
            + (f"Сверка не завершилась: {status.get('last_sync_error')}. " if status.get("last_sync_error") else "")
            + ("Ошибка обработки события: требуется ручная проверка пропущенных событий. " if status.get("last_event_error") else "")
            + "Сделки только наблюдаются; автовыдача выключена."
        ),
        "reconnecting": (
            "⚠️ Playerok: соединение потеряно ("
            + html.escape(str(status.get("last_error") or "ошибка подключения"))
            + "); повторное подключение через "
            + str(max(0, int(status.get("retry_in_seconds") or 0)))
            + " сек. Монитор только читает данные; автовыдача выключена."
        ),
        "authentication_error": (
            "🔒 Playerok: авторизация отклонена. Проверьте токен в локальной конфигурации "
            "и перезапустите бота. Бот не менял токен; автовыдача выключена."
        ),
        "missing_dependency": "⚠️ Playerok: не установлена дополнительная библиотека. Запусти configure_playerok.bat только после прочтения предупреждения о неофициальном API.",
        "error": f"⚠️ Playerok: подключение остановилось ({html.escape(str(status.get('last_error') or 'неизвестная ошибка'))}). Проверь статус вручную; автоматических действий не выполнялось.",
        "blocked_by_policy": "🔒 Playerok: внешнее подключение запрещено безопасным режимом.",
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
    )
    if os.getenv("PLAYEROK_TOKEN", "").strip():
        try:
            with playerok_orders_lock:
                load_playerok_orders(PLAYEROK_ORDERS_FILE)
        except Exception as exc:
            logging.error("Playerok ledger could not be read before monitor start (%s)", type(exc).__name__)
            playerok_monitor._set_status("error", error="LedgerUnavailable")
            return
        playerok_monitor.start()
    else:
        logging.info("Playerok monitor not configured; no Playerok account was accessed.")

ADMIN_MAIN_MENU = "🏠 Главное меню"
ADMIN_BACK_MENU = "⬅️ Назад"
admin_menu_state = {}
pending_steam_password_admin = set()
restart_requested = False
update_restart_requested = False

def build_admin_keyboard():
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    section = admin_menu_state.get(admin_id, "main")
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)

    if section == "stock":
        markup.add("🔄 Обновить кэш склада", "📊 Остатки в кэше")
        markup.add("📋 Панель FunPay — сводка", "📋 Последние заказы FunPay")
        markup.add("⚠️ Сверка Steam")
        markup.add("🔵 Playerok — панель", "📋 Последние сделки Playerok")
        markup.add(ADMIN_BACK_MENU)
    elif section == "funpay":
        fp_cfg = load_json(FP_CONFIG_FILE, {})
        fp_key = str(fp_cfg.get("golden_key", "")).strip()
        fp_key_label = "🔑 Ключ FunPay: задан 🟢" if fp_key else "🔑 Ключ FunPay: НЕ задан 🔴"
        markup.add(fp_key_label)
        input_on = fp_cfg.get("allow_chat_trade_url", True) is True
        markup.add("🚦 Автовыдача: ПРИОСТАНОВЛЕНА")
        markup.add("📨 Приём ссылок: ВКЛ 🟢" if input_on else "📨 Приём ссылок: ВЫКЛ 🔴")
        markup.add("📋 Панель FunPay — сводка", "📋 Последние заказы FunPay")
        markup.add("⚠️ Сверка Steam")
        markup.add("🔄 Проверить соединение FunPay", ADMIN_BACK_MENU)
    elif section == "playerok":
        markup.add("🔵 Playerok — панель", "📋 Последние сделки Playerok")
        markup.add(ADMIN_BACK_MENU)
    elif section == "sales":
        markup.add("📈 Продажи и склад", "📊 Остатки в кэше")
        markup.add("🔄 Обновить кэш склада", ADMIN_BACK_MENU)
    elif section == "settings":
        auto_label = "⚙️ Автозапуск Windows: ВКЛ 🟢" if is_autostart_enabled() else "⚙️ Автозапуск Windows: ВЫКЛ 🔴"
        markup.add(auto_label)
        markup.add("🔐 Авторизация Steam", "🔐 Steam аккаунты")
        markup.add("🔄 Проверить состояние бота", "🔎 Проверить обновления")
        markup.add("🔁 Перезапустить бота", ADMIN_BACK_MENU)
    else:
        markup.add("📦 Склад", "🟢 FunPay")
        markup.add("🔵 Playerok", "📈 Продажи и аналитика")
        markup.add("🏪 Поставщики")
        markup.add("⚙️ Настройки")
    return markup

def build_customer_keyboard():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add("🔗 Где взять трейд-ссылку?", "❓ Как отправить трейд-ссылку?")
    return markup

def get_tradeurl_help_markup():
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🌐 Открыть мою трейд-ссылку в Steam", url="https://steamcommunity.com/id/me/tradeoffers/privacy#trade_offer_access_url"))
    return markup

def build_admin_start_text():
    """Admin start screen reflecting the real FunPay mode; Playerok stays observation-only."""
    cfg = load_json(FP_CONFIG_FILE, {})
    connected = bool(str(cfg.get("golden_key", "")).strip())
    if not connected:
        funpay_line = "🔴 FunPay: ключ не задан (локальный файл `funpay_config.json`)."
    else:
        funpay_line = "🟡 FunPay: ключ настроен. Реальная автовыдача приостановлена."
    bot_line = (
        f"🤖 Бот для покупателей: `@{BOT_USERNAME}`" if BOT_USERNAME
        else "⚠️ Не удалось подтвердить имя Telegram-бота."
    )
    return (
        "👋 **Бот запущен.**\n"
        f"{bot_line}\n\n"
        f"• {funpay_line}\n"
        "• Playerok: только наблюдение, автовыдачи нет.\n"
        "• Заказы FunPay и Playerok учитываются раздельно.\n"
        "• Статус подключения: кнопка «Статус FunPay 24/7» или `/fp_status`."
    )


@bot.message_handler(commands=["start"])
def start_cmd(message):
    with delivery_lock:
        db = load_voucher_database()
        if db.get("admin_id") is None:
            if not re.fullmatch(r"[1-9][0-9]*", TG_ADMIN_ID):
                logging.error(
                    "TG_ADMIN_ID must be configured before an administrator can be initialized."
                )
                bot.send_message(
                    message.chat.id,
                    "⚠️ Администратор ещё не настроен. Владелец должен задать TG_ADMIN_ID и перезапустить бота.",
                )
                return
            configured_admin_id = int(TG_ADMIN_ID)
            if (
                message.chat.type == "private"
                and message.from_user
                and message.chat.id == message.from_user.id == configured_admin_id
            ):
                db["admin_id"] = configured_admin_id
                save_json(DB_FILE, db)

    is_admin = (
        isinstance(db.get("admin_id"), int)
        and not isinstance(db.get("admin_id"), bool)
        and db["admin_id"] > 0
        and message.chat.type == "private"
        and message.from_user
        and message.chat.id == message.from_user.id == db["admin_id"]
    )
    if is_admin:
        bot.send_message(
            message.chat.id,
            build_admin_start_text(),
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
    with delivery_lock:
        db = load_voucher_database()
        if message.chat.id != db.get("admin_id"):
            return
        parts = (message.text or "").split()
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
    if message.chat.id != db.get("admin_id") or message.from_user.id != db.get("admin_id"):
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
                "❌ Журнал FunPay не очищен: есть незавершённые заказы, резервы или защитная история переданных карточек. "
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
        save_json(FP_ORDERS_FILE, {"orders": {}})
        logging.warning("Admin requested FunPay cold start; archived %s orders to %s", len(orders), backup_path)

    bot.send_message(
        message.chat.id,
        "✅ Журнал заказов FunPay очищен. Резервная копия сохранена: "
        f"<code>{html.escape(backup_path)}</code>\n"
        "Кэш склада, карточки, коды, настройки и данные Playerok не затронуты.",
        parse_mode="HTML",
    )


@bot.message_handler(commands=["fptrace"])
def funpay_poll_trace_cmd(message):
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
    if len(parts) != 2 or not (parts[1].isdigit() or parts[1].lower() == "off"):
        bot.send_message(message.chat.id, "Использование: /fptrace CHAT_ID или /fptrace off")
        return
    if parts[1].lower() == "off":
        fp_state.pop("poll_trace_chat_id", None)
        bot.send_message(message.chat.id, "Диагностика polling отключена.")
        return
    fp_state["poll_trace_chat_id"] = parts[1]
    bot.send_message(
        message.chat.id,
        "Диагностика polling включена для выбранного чата до команды /fptrace off или перезапуска. "
        "Строки FunPay poll trace записываются в журнал без текста сообщений и ссылок. "
        "Команда не запрашивает историю и не выполняет выдачу.",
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
            seller_id=app_data["userId"],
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

    cache, cache_path, cache_error = load_verified_inventory_cache()
    try:
        cache_age_minutes = int(max(0, time.time() - os.path.getmtime(cache_path)) // 60) if cache_path else None
    except OSError:
        cache_age_minutes = None
    freshness_error = cache_error or inventory_cache_freshness_error(cache)
    try:
        effective_cache = apply_reserved_assets_to_cache(
            cache or {},
            orders=orders,
            vouchers=load_voucher_reservations(),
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

    active_account = get_active_steam_account()
    session_file = (
        active_account.get("session_file")
        if isinstance(active_account, dict) and active_account.get("session_file")
        else SESSION_FILE
    )
    steam_session = load_json(session_file, {})
    steam_cookie = steam_session.get("steamLoginSecure")
    steam_age = time.time() - float(steam_session.get("timestamp", 0) or 0)
    steam_ok = bool(steam_cookie) and 0 <= steam_age < 43200
    if steam_ok and isinstance(active_account, dict) and active_account.get("steam_id"):
        steam_ok = cookie_steam_id(steam_cookie) == str(active_account["steam_id"])
    session_label = "выбранного аккаунта" if isinstance(active_account, dict) else "Steam"
    lines.append(
        f"Steam-сессия {session_label}: "
        + ("актуальна по локальному сроку" if steam_ok else "отсутствует/устарела/не совпадает")
    )
    asf_ok, _asf_message = asf_command("status")
    lines.append("ASF: " + ("доступен" if asf_ok else "не отвечает/не запущен"))
    lines.append("Приём ссылок: " + ("ВКЛ" if policy["allow_chat_trade_url"] else "ВЫКЛ"))
    lines.append("Реальная автовыдача: ПРИОСТАНОВЛЕНА")
    revision = get_installed_revision()
    lines.append("Версия программы: " + (revision[:12] if revision else "не определена"))

    blockers = ["реальная Steam-выдача приостановлена"]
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
    if message.chat.id != db.get("admin_id"):
        return
    with funpay_orders_lock:
        orders = list(load_funpay_orders()["orders"].values())
    if not orders:
        bot.send_message(message.chat.id, "📋 Журнал FunPay пока пуст.")
        return
    orders.sort(key=lambda item: item.get("updated_at", 0), reverse=True)
    lines = ["📋 **Последние заказы FunPay**"]
    for item in orders[:10]:
        number = item.get("funpay_order_number") or item.get("key")
        lines.append(
            f"• `{number}` — {item.get('sets_total')} сет., "
            f"{item.get('status')}, данные: {item.get('input_kind') or 'нет'}\n"
            f"  ключ: `{item.get('key')}`"
        )
    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="Markdown")


def _is_reconciliation_admin_message(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    return bool(
        message
        and message.from_user
        and is_reconciliation_admin(
            db.get("admin_id"),
            message.from_user.id,
            message.chat.id,
            message.chat.type,
        )
    )


def _is_wal_admin_message(message):
    if (
        not message
        or not message.from_user
        or not message.chat
        or message.chat.type != "private"
        or message.chat.id != message.from_user.id
    ):
        return False
    try:
        with SHARED_DATA_LOCK:
            with open(DB_FILE, "r", encoding="utf-8") as data_file:
                db = json.load(data_file)
    except (OSError, UnicodeError, json.JSONDecodeError):
        logging.exception("Could not read the configured admin for WAL diagnostics.")
        return False
    return bool(
        isinstance(db, dict)
        and is_reconciliation_admin(
            db.get("admin_id"),
            message.from_user.id,
            message.chat.id,
            message.chat.type,
        )
    )


def _format_wal_diagnosis(diagnosis):
    status_labels = {
        "idle": "Незавершённых транзакций нет",
        "completed": "Последняя транзакция завершена",
        "recoverable": "Транзакцию можно безопасно восстановить",
        "ambiguous": "Неоднозначное состояние — автоматические изменения запрещены",
    }
    lines = [
        "<b>Диагностика WAL освобождения резервов</b>",
        f"<b>Состояние:</b> {html.escape(status_labels.get(diagnosis['status'], 'Неизвестно'))}",
    ]
    transaction_id = diagnosis.get("transaction_id")
    if transaction_id:
        lines.append(f"<b>Transaction ID:</b> <code>{html.escape(transaction_id)}</code>")
    lines.append(f"<b>Этап:</b> {html.escape(diagnosis['stage'])}")
    files = diagnosis.get("files", [])
    if files:
        lines.append("<b>Файлы и фактическое состояние:</b>")
        lines.extend(
            f"• <code>{html.escape(item['name'])}</code>: "
            f"{html.escape(item['state'])}"
            for item in files
        )
    issues = diagnosis.get("issues", [])
    if issues:
        lines.append("<b>Расхождения:</b>")
        lines.extend(f"• {html.escape(issue)}" for issue in issues)
    lines.append(
        f"<b>Рекомендация:</b> {html.escape(diagnosis['recommended_action'])}"
    )
    lines.append("Содержимое файлов, секреты и контрольные суммы не отображаются.")
    return "\n".join(lines)


@bot.message_handler(commands=["fpwaldia"])
def funpay_wal_diagnosis_cmd(message):
    if not _is_wal_admin_message(message):
        return
    try:
        diagnosis = ASSET_RELEASE_JOURNAL.diagnose()
    except AssetReleaseTransactionError:
        logging.exception("Could not diagnose the asset-release WAL.")
        bot.send_message(
            message.chat.id,
            "❌ Не удалось прочитать состояние WAL. Изменения не выполнялись; "
            "операции со складом могут оставаться заблокированными.",
        )
        return

    markup = None
    if diagnosis["status"] == "recoverable" and diagnosis["transaction_id"]:
        markup = types.InlineKeyboardMarkup()
        markup.add(
            types.InlineKeyboardButton(
                "✅ Подтверждаю безопасное восстановление",
                callback_data=f"fpwalrecover:{diagnosis['transaction_id']}",
            )
        )
    bot.send_message(
        message.chat.id,
        _format_wal_diagnosis(diagnosis),
        parse_mode="HTML",
        reply_markup=markup,
    )


@bot.callback_query_handler(
    func=lambda call: bool(call.data) and call.data.startswith("fpwalrecover:")
)
def confirm_funpay_wal_recovery(call):
    if (
        not call.message
        or call.message.chat.type != "private"
        or not call.from_user
        or call.message.chat.id != call.from_user.id
        or not _is_wal_admin_message(call.message)
    ):
        return
    transaction_id = call.data.split(":", 1)[1]
    try:
        with SHARED_DATA_LOCK:
            diagnosis, _audit_entry = ASSET_RELEASE_JOURNAL.recover_pending_with_audit(
                transaction_id=transaction_id,
                admin_telegram_id=call.from_user.id,
                audit=ASSET_RELEASE_RECOVERY_AUDIT,
            )
    except AssetReleaseTransactionError:
        logging.exception("The administrator's WAL recovery decision was not completed.")
        bot.answer_callback_query(call.id, "Recovery запрещён или не завершён.")
        bot.send_message(
            call.message.chat.id,
            "❌ WAL изменился, неоднозначен либо аудит не сохранён. "
            "Файлы не исправлялись автоматически; повторно запроси /fpwaldia.",
        )
        return

    bot.answer_callback_query(call.id, "Recovery завершён.")
    bot.edit_message_reply_markup(
        call.message.chat.id, call.message.message_id, reply_markup=None
    )
    bot.send_message(
        call.message.chat.id,
        _format_wal_diagnosis(diagnosis),
        parse_mode="HTML",
    )


def _format_funpay_reconciliation_pages(deliveries):
    pages = []
    current = ["⚠️ <b>Выдачи, требующие сверки</b> (только просмотр)"]
    def format_time(timestamp):
        if timestamp is None:
            return "не зафиксировано"
        return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(timestamp))

    for delivery in deliveries:
        assets = ", ".join(delivery["asset_ids"]) or "нет данных"
        block = (
            f"\n\n<b>Заказ:</b> {html.escape(delivery['order_id'])}\n"
            f"<b>Ключ:</b> <code>{html.escape(delivery['order_key'])}</code>\n"
            f"<b>Покупатель:</b> {html.escape(delivery['buyer'])} "
            f"(ID: <code>{html.escape(delivery['buyer_id'])}</code>)\n"
            f"<b>Steam-получатель:</b> <code>{html.escape(delivery['steam_recipient_id'])}</code>\n"
            f"<b>Аккаунт резерва:</b> {html.escape(delivery.get('sender_account') or 'не подтверждён')}\n"
            f"<b>Зафиксирован:</b> {format_time(delivery.get('created_at'))}\n"
            f"<b>Последнее изменение:</b> {format_time(delivery.get('updated_at'))}\n"
            f"<b>Попытка:</b> {format_time(delivery['attempt_started_at'])}\n"
            f"<b>Статус:</b> {html.escape(delivery['status'])}\n"
            f"<b>Результат:</b> {html.escape(delivery.get('delivery_outcome', 'не зафиксирован'))}\n"
            f"<b>Резервированные активы:</b> <code>{html.escape(assets)}</code>\n"
            f"<b>Offer ID:</b> <code>{html.escape(delivery['offer_id'] or 'нет')}</code>"
        )
        if delivery["status"] == "identity_review" or delivery.get("buyer_identity_conflict"):
            block += (
                "\n<b>Действие:</b> сверь покупателя с событием оплаты в FunPay. "
                "Не подтверждай выдачу по совпадению карточек без подтверждённого получателя."
            )
        if len("\n".join(current)) + len(block) > 3500 and len(current) > 1:
            pages.append("\n".join(current))
            current = ["⚠️ <b>Выдачи, требующие сверки</b> (продолжение)"]
        current.append(block)
    if len(current) > 1:
        pages.append("\n".join(current))
    return pages


def show_funpay_unresolved_deliveries(message):
    if not _is_wal_admin_message(message):
        return
    try:
        with funpay_orders_lock:
            if ASSET_RELEASE_JOURNAL.diagnose()["status"] not in {"idle", "completed"}:
                deliveries = None
            else:
                ledger = load_funpay_order_ledger(FP_ORDERS_FILE, read_only=True)
                deliveries = list_unresolved_deliveries(ledger)
    except (FunPayOrderLedgerError, DeliveryReconciliationError, AssetReleaseTransactionError):
        logging.warning("Could not read the delivery reconciliation view.")
        deliveries = None

    if deliveries is None:
        bot.send_message(
            message.chat.id,
            "❌ Не удалось подтвердить состояние журнала сверки. Открой /fpwaldia.",
        )
        return

    if not deliveries:
        bot.send_message(message.chat.id, "✅ Незавершённых выдач для сверки нет.")
        return
    for page in _format_funpay_reconciliation_pages(deliveries):
        bot.send_message(message.chat.id, page, parse_mode="HTML")
    bot.send_message(
        message.chat.id,
        "Чтобы открыть подтверждение, сначала проверьте реальный результат в Steam:\n"
        "/fpdeliveryresolve <ключ> success <offer_id> <buyer_id> <steam_recipient_id>\n"
        "/fpdeliveryresolve <ключ> failed <offer_id|-> <buyer_id> <steam_recipient_id> <причина>\n"
        "/fpdeliveryresolve <ключ> confirm_sent <offer_id> <buyer_id> <steam_recipient_id>\n"
        "/fpdeliveryresolve <ключ> confirm_failed_before_send - <buyer_id> <steam_recipient_id> <причина>\n"
        "/fpdeliveryresolve <ключ> keep_uncertain - <buyer_id> <steam_recipient_id> <причина>\n"
        "Обе операции потребуют отдельного нажатия кнопки подтверждения. Неуспешная выдача "
        "останется зарезервированной; автоматического возврата карточек или retry не будет.\n"
        "После ручной проверки возврата всех активов: /fpassetsrelease <ключ> release "
        "<asset_id,asset_id,...> <основание>.",
    )


@bot.message_handler(commands=["fpuncertain"])
def funpay_unresolved_deliveries_cmd(message):
    show_funpay_unresolved_deliveries(message)


@bot.message_handler(func=lambda message: message.text == "⚠️ Сверка Steam")
def funpay_unresolved_deliveries_button(message):
    show_funpay_unresolved_deliveries(message)


@bot.message_handler(commands=["fpdeliveryresolve"])
def funpay_delivery_resolve_cmd(message):
    if not _is_reconciliation_admin_message(message):
        return
    parts = (message.text or "").strip().split(maxsplit=6)
    if len(parts) < 3 or parts[2].lower() not in {
        "success", "failed", "confirm_sent", "confirm_failed_before_send", "keep_uncertain"
    }:
        bot.send_message(
            message.chat.id,
            "Успех: /fpdeliveryresolve <ключ> success <offer_id> <buyer_id> <steam_recipient_id>\n"
            "Неуспех: /fpdeliveryresolve <ключ> failed <offer_id|-> <buyer_id> "
            "<steam_recipient_id> <причина>",
        )
        return

    outcome = parts[2].lower()
    if outcome in {"success", "confirm_sent"} and len(parts) == 6:
        _, order_key, _, offer_id, buyer_id, recipient_id = parts
        reason = "Администратор подтвердил принятие предложения (Accepted), заказ, покупателя и получателя в Steam."
    elif outcome in {"failed", "confirm_failed_before_send", "keep_uncertain"} and len(parts) == 7:
        _, order_key, _, raw_offer_id, buyer_id, recipient_id, reason = parts
        offer_id = None if raw_offer_id == "-" else raw_offer_id
        if not reason.strip():
            bot.send_message(message.chat.id, "❌ Для подтверждённого неуспеха обязательна причина.")
            return
    else:
        bot.send_message(message.chat.id, "❌ Формат команды не соответствует выбранному результату.")
        return

    if not buyer_id.isdigit() or not recipient_id.isdigit():
        bot.send_message(message.chat.id, "❌ Buyer ID и Steam recipient ID должны быть числами.")
        return
    if outcome in {"success", "confirm_sent"} and (
        offer_id is None or not offer_id.isdigit() or int(offer_id) <= 0
    ):
        bot.send_message(message.chat.id, "❌ Для успешной выдачи нужен проверенный положительный offer ID.")
        return
    if offer_id is not None and (not offer_id.isdigit() or int(offer_id) <= 0):
        bot.send_message(message.chat.id, "❌ Offer ID должен быть положительным числом или символом '-'.")
        return

    try:
        with funpay_orders_lock:
            ledger = load_funpay_orders()
            unresolved = list_unresolved_deliveries(ledger)
            if not any(item["order_key"] == order_key for item in unresolved):
                record = ledger["orders"].get(order_key)
                if (
                    outcome in {"success", "confirm_sent"}
                    and isinstance(record, dict)
                    and record.get("status") == "completed"
                    and str(record.get("admin_verified_offer_id") or "") == offer_id
                    and str(record.get("buyer_id") or "") == buyer_id
                    and str(record.get("steam_partner_id") or "") == recipient_id
                    and any(
                        entry.get("operation_id") == record.get("delivery_admin_audit_operation_id")
                        and entry.get("order_id") == order_key
                        and entry.get("new_state") == "completed"
                        and entry.get("offer_id") == offer_id
                        for entry in ledger.get("delivery_admin_audit", [])
                    )
                ):
                    if record.get("reservation") is None:
                        bot.send_message(message.chat.id, "✅ Эта выдача уже подтверждена; данные не изменены.")
                        return
                else:
                    bot.send_message(message.chat.id, "❌ Заказ не найден или уже не требует сверки.")
                    return
            current_record = ledger["orders"][order_key]
            expected_attempt = current_record.get("delivery_attempt_id")
            expected_status = current_record.get("status")
    except (FunPayOrderLedgerError, DeliveryReconciliationError):
        logging.exception("Could not prepare an administrative delivery reconciliation.")
        bot.send_message(message.chat.id, "❌ Не удалось безопасно проверить заказ.")
        return

    now = time.time()
    token = uuid.uuid4().hex
    with pending_funpay_reconciliations_lock:
        for expired_token, pending in list(pending_funpay_reconciliations.items()):
            if now - float(pending.get("created_at", 0) or 0) > 600:
                pending_funpay_reconciliations.pop(expired_token, None)
        if len(pending_funpay_reconciliations) >= 100:
            bot.send_message(message.chat.id, "⏳ Слишком много ожидающих подтверждений. Повтори позже.")
            return
        pending_funpay_reconciliations[token] = {
            "admin_id": message.from_user.id,
            "chat_id": message.chat.id,
            "created_at": now,
            "order_key": order_key,
            "outcome": outcome,
            "accepted": outcome in {"success", "confirm_sent"},
            "offer_id": offer_id,
            "buyer_id": buyer_id,
            "recipient_id": recipient_id,
            "reason": reason,
            "expected_attempt": expected_attempt,
            "expected_status": expected_status,
        }
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton(
            "✅ Предложение принято (Accepted)" if outcome in {"success", "confirm_sent"}
            else "✅ Я проверил результат в Steam",
            callback_data=f"fpdeliveryconfirm:{token}",
        ),
        types.InlineKeyboardButton("Отмена", callback_data=f"fpdeliverycancel:{token}"),
    )
    result_label = {
        "success": "успешную", "confirm_sent": "успешную",
        "failed": "неуспешную", "confirm_failed_before_send": "остановленную до отправки",
        "keep_uncertain": "неопределённую",
    }[outcome]
    bot.send_message(
        message.chat.id,
        f"Подтверди {result_label} выдачу заказа <code>{html.escape(order_key)}</code>.\n"
        f"Покупатель: <code>{html.escape(buyer_id)}</code>; "
        f"Steam-получатель: <code>{html.escape(recipient_id)}</code>; "
        f"offer ID: <code>{html.escape(offer_id or 'не указан')}</code>.\n"
        "Нажимай подтверждение только после проверки фактической истории Steam и совпадения "
        "заказа, покупателя и получателя. "
        + (
            "Подтверди, что предложение именно принято получателем (Accepted): "
            "создания offer и подтверждения ASF недостаточно. "
            if outcome in {"success", "confirm_sent"} else ""
        )
        + (
            "При неуспехе также проверь фактическое состояние каждого зарезервированного актива в Steam. "
            if outcome == "failed" else ""
        )
        + (
            "Повтор будет разрешён только при сохранённом доказательстве остановки до POST; "
            "резерв останется, отправка сейчас не выполняется."
            if outcome == "confirm_failed_before_send"
            else "Автоматическая отправка этой командой не запускается."
        ),
        reply_markup=markup,
        parse_mode="HTML",
    )


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fpdeliverycancel:"))
def cancel_funpay_delivery_reconciliation(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or not call.from_user
        or not is_reconciliation_admin(
            db.get("admin_id"),
            call.from_user.id,
            call.message.chat.id,
            call.message.chat.type,
        )
    ):
        bot.answer_callback_query(call.id, "Нет доступа.")
        return
    token = (call.data or "").split(":", 1)[1]
    with pending_funpay_reconciliations_lock:
        pending = pending_funpay_reconciliations.get(token)
        if (
            not isinstance(pending, dict)
            or pending.get("admin_id") != call.from_user.id
            or pending.get("chat_id") != call.message.chat.id
        ):
            bot.answer_callback_query(call.id, "Подтверждение уже истекло.")
            return
        pending_funpay_reconciliations.pop(token, None)
    bot.answer_callback_query(call.id, "Сверка отменена.")
    bot.send_message(call.message.chat.id, "Сверка отменена; заказ и резерв не изменены.")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fpdeliveryconfirm:"))
def confirm_funpay_delivery_reconciliation(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if (
        not call.message
        or not call.from_user
        or not is_reconciliation_admin(
            db.get("admin_id"),
            call.from_user.id,
            call.message.chat.id,
            call.message.chat.type,
        )
    ):
        bot.answer_callback_query(call.id, "Нет доступа.")
        return

    token = (call.data or "").split(":", 1)[1]
    with pending_funpay_reconciliations_lock:
        pending = pending_funpay_reconciliations.get(token)
        if (
            not isinstance(pending, dict)
            or pending.get("admin_id") != call.from_user.id
            or pending.get("chat_id") != call.message.chat.id
            or time.time() - float(pending.get("created_at", 0) or 0) > 600
        ):
            pending_funpay_reconciliations.pop(token, None)
            bot.answer_callback_query(call.id, "Подтверждение истекло или уже использовано.")
            return
        pending_funpay_reconciliations.pop(token, None)

    with funpay_orders_lock:
        try:
            ledger = load_funpay_orders()
            asset_owners = reserved_asset_owners(
                ledger["orders"], load_voucher_reservations()
            )
            cache, _cache_path, cache_error = load_verified_inventory_cache()
            record = ledger["orders"].get(pending["order_key"], {})
            if "expected_status" in pending and (
                record.get("delivery_attempt_id") != pending.get("expected_attempt")
                or record.get("status") != pending.get("expected_status")
            ):
                raise DeliveryReconciliationError("Состояние или попытка изменились после запроса подтверждения.")
            if cache_error or not reservation_matches_cache(record.get("reservation"), cache):
                raise DeliveryReconciliationError("Склад не соответствует владельцу резерва.")
            audit_entry = reconcile_delivery(
                ledger,
                persist=lambda updated: save_json(FP_ORDERS_FILE, updated),
                order_key=pending["order_key"],
                outcome=pending["outcome"],
                admin_id=pending["admin_id"],
                verified_buyer_id=pending["buyer_id"],
                verified_steam_recipient_id=pending["recipient_id"],
                offer_id=pending["offer_id"],
                reason=pending["reason"],
                confirmed=True,
                accepted=pending.get("accepted") is True,
                asset_owners=asset_owners,
                inventory_cache=cache,
            )
        except DeliveryReconciliationError as exc:
            bot.answer_callback_query(call.id, "Сверка отклонена.")
            bot.send_message(
                call.message.chat.id,
                f"❌ Сверка не выполнена: {html.escape(str(exc))}. Заказ и резерв не изменены.",
                parse_mode="HTML",
            )
            return
        except (FunPayOrderLedgerError, OSError, TypeError, ValueError):
            logging.exception(
                "Could not persist the order and its administrative audit entry."
            )
            bot.answer_callback_query(call.id, "Не удалось сохранить сверку.")
            bot.send_message(
                call.message.chat.id,
                "❌ Журнал аудита и состояние заказа не удалось сохранить. "
                "Операция не считается выполненной; проверь журнал перед повтором.",
            )
            return

    bot.answer_callback_query(call.id, "Решение сохранено.")
    if audit_entry["operation_id"] is None:
        bot.send_message(call.message.chat.id, "Состояние и резерв сохранены без изменений.")
        return
    bot.send_message(
        call.message.chat.id,
        f"✅ Сверка сохранена. Operation ID: <code>{audit_entry['operation_id']}</code>; "
        f"новый статус: <code>{html.escape(audit_entry['new_state'])}</code>.",
        parse_mode="HTML",
    )


@bot.message_handler(commands=["fpofferresolve"])
def funpay_offer_resolve_cmd(message):
    if not _is_reconciliation_admin_message(message):
        return
    bot.send_message(
        message.chat.id,
        "Эта небезопасная команда отключена. Используй /fpuncertain и "
        "/fpdeliveryresolve: нужны offer ID, сверка buyer/recipient и отдельное подтверждение.",
    )


@bot.message_handler(commands=["fprelease"])
def funpay_release_cmd(message):
    if not _is_reconciliation_admin_message(message):
        return
    bot.send_message(
        message.chat.id,
        "Автоматическое снятие резерва отключено. Для неуспешного результата используй "
        "/fpdeliveryresolve; резерв останется удержанным до отдельной проверки активов.",
    )


@bot.message_handler(commands=["fpassetsrelease"])
def funpay_assets_release_cmd(message):
    if not _is_reconciliation_admin_message(message):
        return
    parts = (message.text or "").strip().split(maxsplit=5)
    refund_mode = len(parts) == 6 and parts[1].lower() == "refund"
    if (
        (not refund_mode and len(parts) != 5)
        or (refund_mode and len(parts) != 6)
        or parts[3 if refund_mode else 2].lower() != "release"
        or not parts[4 if refund_mode else 3]
        or not parts[5 if refund_mode else 4].strip()
    ):
        bot.send_message(
            message.chat.id,
            "Формат: /fpassetsrelease <ключ> release <asset_id,asset_id,...> <основание>\n"
            "Для уже аудированного возврата: /fpassetsrelease refund <ключ> release "
            "<asset_id,asset_id,...> <основание>\n"
            "Указывай только активы из заказа, каждый должен быть вручную проверен "
            "в актуальном доступном Steam-инвентаре.",
        )
        return

    if refund_mode:
        _, _, order_key, _, asset_ids_text, reason = parts
    else:
        _, order_key, _, asset_ids_text, reason = parts
    release_mode = "refund_review" if refund_mode else "delivery_failed"
    confirmed_asset_ids = asset_ids_text.split(",")
    try:
        with SHARED_DATA_LOCK:
            ASSET_RELEASE_JOURNAL.recover_pending()
            ledger = load_funpay_orders()
            db = load_voucher_database()
            vouchers = db.get("vouchers", {})
            cache, _cache_path, cache_error = load_verified_inventory_cache()
            record = ledger["orders"].get(order_key, {})
            if cache_error or not reservation_matches_cache(record.get("reservation"), cache):
                raise AssetReleaseError("Склад не соответствует владельцу резерва.")
            owners = reserved_asset_owners(ledger["orders"], vouchers)
            preview = preview_asset_release(
                ledger,
                order_key=order_key,
                admin_id=message.from_user.id,
                configured_admin_id=db.get("admin_id"),
                chat_id=message.chat.id,
                chat_type=message.chat.type,
                vouchers=vouchers,
                asset_owners=owners,
                confirmed_inventory_asset_ids=confirmed_asset_ids,
                inventory_cache=cache,
                release_mode=release_mode,
            )
    except (FunPayOrderLedgerError, AssetReleaseError, AssetReleaseTransactionError):
        logging.exception("Could not prepare an administrative Steam asset release.")
        bot.send_message(
            message.chat.id,
            "❌ Освобождение отклонено: не удалось подтвердить целостность заказа, "
            "резерва и активного склада. Данные не изменены.",
        )
        return

    token = uuid.uuid4().hex
    with pending_funpay_asset_releases_lock:
        now = time.time()
        for expired_token, pending in list(pending_funpay_asset_releases.items()):
            if pending["expires_at"] < now:
                pending_funpay_asset_releases.pop(expired_token, None)
        if len(pending_funpay_asset_releases) >= 100:
            bot.send_message(
                message.chat.id,
                "❌ Слишком много ожидающих подтверждений. Повтори позже.",
            )
            return
        pending_funpay_asset_releases[token] = {
            "order_key": order_key,
            "asset_ids": list(preview["asset_ids"]),
            "reason": reason.strip(),
            "admin_id": message.from_user.id,
            "release_mode": release_mode,
            "expires_at": now + 300,
        }

    markup = types.InlineKeyboardMarkup()
    markup.row(
        types.InlineKeyboardButton(
            "✅ Подтверждаю возврат активов и освобождение",
            callback_data=f"fpassetsreleaseconfirm:{token}",
        ),
        types.InlineKeyboardButton(
            "Отмена", callback_data=f"fpassetsreleasecancel:{token}"
        ),
    )
    bot.send_message(
        message.chat.id,
        "Проверь, что каждый актив действительно находится в доступном Steam-инвентаре "
        "и отсутствует в отправленных предложениях.\n"
        f"Заказ: {preview['funpay_order_number']} ({preview['order_key']})\n"
        f"Активы: {', '.join(preview['asset_ids'])}\n"
        f"Основание: {reason.strip()}\n"
        "Подтверждение выполнит одну атомарно восстанавливаемую операцию; "
        "в кэше наличие актива доказательством возврата не считается.",
        reply_markup=markup,
    )


@bot.callback_query_handler(
    func=lambda call: bool(call.data)
    and call.data.startswith("fpassetsreleasecancel:")
)
def cancel_funpay_assets_release(call):
    if (
        not call.message
        or call.message.chat.type != "private"
        or not call.from_user
        or call.message.chat.id != call.from_user.id
        or not _is_reconciliation_admin_message(call.message)
    ):
        return
    token = call.data.split(":", 1)[1]
    with pending_funpay_asset_releases_lock:
        pending = pending_funpay_asset_releases.get(token)
        if pending and pending["admin_id"] == call.from_user.id:
            pending_funpay_asset_releases.pop(token, None)
    bot.answer_callback_query(call.id, "Операция отменена.")
    bot.edit_message_reply_markup(
        call.message.chat.id, call.message.message_id, reply_markup=None
    )


@bot.callback_query_handler(
    func=lambda call: bool(call.data)
    and call.data.startswith("fpassetsreleaseconfirm:")
)
def confirm_funpay_assets_release(call):
    if (
        not call.message
        or call.message.chat.type != "private"
        or not call.from_user
        or call.message.chat.id != call.from_user.id
        or not _is_reconciliation_admin_message(call.message)
    ):
        return
    token = call.data.split(":", 1)[1]
    with pending_funpay_asset_releases_lock:
        pending = pending_funpay_asset_releases.get(token)
        if (
            not pending
            or pending["expires_at"] < time.time()
            or pending["admin_id"] != call.from_user.id
        ):
            pending_funpay_asset_releases.pop(token, None)
            bot.answer_callback_query(call.id, "Подтверждение отсутствует или истекло.")
            return
        pending_funpay_asset_releases.pop(token, None)

    transaction_id = uuid.uuid4().hex
    try:
        with SHARED_DATA_LOCK:
            ASSET_RELEASE_JOURNAL.recover_pending()
            db = load_voucher_database()
            if not is_reconciliation_admin(
                db.get("admin_id"),
                call.from_user.id,
                call.message.chat.id,
                call.message.chat.type,
            ):
                raise AssetReleaseError("Полномочия администратора изменились.")
            ledger = load_funpay_orders()
            vouchers = db.get("vouchers", {})
            cache, cache_path, cache_error = load_verified_inventory_cache()
            record = ledger["orders"].get(pending["order_key"], {})
            if cache_error or not reservation_matches_cache(record.get("reservation"), cache):
                raise AssetReleaseError("Склад не соответствует владельцу резерва.")
            owners = reserved_asset_owners(ledger["orders"], vouchers)
            updated_ledger, updated_cache, event = build_asset_release_updates(
                ledger,
                cache,
                order_key=pending["order_key"],
                vouchers=vouchers,
                asset_owners=owners,
                confirmed_inventory_asset_ids=pending["asset_ids"],
                admin_id=call.from_user.id,
                configured_admin_id=db.get("admin_id"),
                chat_id=call.message.chat.id,
                chat_type=call.message.chat.type,
                reason=pending["reason"],
                explicit_release=True,
                restore_assets=restore_reserved_assets,
                transaction_id=transaction_id,
                release_mode=pending.get("release_mode", "delivery_failed"),
            )
            ASSET_RELEASE_JOURNAL.commit(
                transaction_id,
                {
                    os.path.basename(FP_ORDERS_FILE): updated_ledger,
                    os.path.basename(cache_path): updated_cache,
                },
            )
            persisted_ledger = load_funpay_orders()
            persisted_record = persisted_ledger["orders"][pending["order_key"]]
            expected_release_status = event.get(
                "new_state", "delivery_failed_assets_released"
            )
            if (
                persisted_record.get("status") != expected_release_status
                or persisted_record.get("delivery_asset_release_operation_id")
                != event["transaction_id"]
            ):
                raise AssetReleaseTransactionError(
                    "Не удалось подтвердить сохранение решения и аудита."
                )
    except (
        AssetReleaseError,
        AssetReleaseTransactionError,
        FunPayOrderLedgerError,
    ):
        logging.exception("Administrative Steam asset release was not confirmed.")
        bot.answer_callback_query(call.id, "Освобождение не подтверждено.")
        bot.send_message(
            call.message.chat.id,
            "❌ Не удалось подтвердить завершение освобождения. Не запускай повторную выдачу. "
            "При незавершённой транзакции данные остаются заблокированы до безопасного recovery.",
        )
        return

    bot.answer_callback_query(call.id, "Резерв безопасно освобождён.")
    bot.edit_message_reply_markup(
        call.message.chat.id, call.message.message_id, reply_markup=None
    )
    bot.send_message(
        call.message.chat.id,
        f"✅ Резерв заказа {pending['order_key']} освобождён после подтверждения Steam-инвентаря.\n"
        f"Transaction ID: {transaction_id}\n"
        f"Активы: {', '.join(event['asset_ids'])}\n"
        "Результат записан в hash-chain журнал аудита; автоматическая повторная выдача запрещена.",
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
    if message.chat.id != db.get("admin_id") or message.from_user.id != db.get("admin_id"):
        return
    _, msg = toggle_autostart()
    bot.send_message(message.chat.id, msg, reply_markup=build_admin_keyboard())

def read_funpay_status_json(filename, default):
    """Read a local snapshot without replaying pending transactions."""
    with SHARED_DATA_LOCK:
        try:
            with open(filename, "r", encoding="utf-8") as file:
                return json.load(file)
        except FileNotFoundError:
            return default


@bot.message_handler(func=lambda m: m.text in {
    "🔑 Ключ FunPay: задан 🟢", "🔑 Ключ FunPay: НЕ задан 🔴",
})
@bot.message_handler(commands=["fp", "fp_status"])
@bot.message_handler(func=lambda m: m.text == "🟢 Статус FunPay 24/7")
def funpay_status_command(message):
    check_fp_status(message)


def build_funpay_dashboard_text():
    """Build the owner dashboard without triggering delivery or lot raising."""
    policy = get_funpay_delivery_policy()
    orders_error = None
    with funpay_orders_lock:
        try:
            order_records = load_funpay_orders()["orders"]
        except (FunPayOrderLedgerError, AssetReleaseTransactionError):
            logging.warning("Could not read the FunPay ledger for the dashboard.")
            order_records = {}
            orders_error = "Журнал заказов недоступен; проверь /fpwaldia"
        orders = list(order_records.values())
        cache, _cache_path, cache_error = load_verified_inventory_cache()
        available_sets = 0
        if cache is not None and not cache_error:
            try:
                effective_cache = apply_reserved_assets_to_cache(cache, orders=order_records)
                available_sets, _ = count_available_sets(effective_cache)
            except (FunPayOrderLedgerError, AssetReleaseTransactionError):
                cache_error = "Не удалось проверить резервы склада."

    counts = {}
    for order in orders:
        status = str(order.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1

    reserved = sum(1 for order in orders if order.get("reservation"))
    pending = sum(1 for order in orders if order.get("status") in {"awaiting_input", "input_received", "reserved", "retry_required"})
    review = sum(1 for order in orders if requires_order_reconciliation(order))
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
        f"📦 Доступно полных сетов в кэше: <b>{available_sets if not cache_error else 'склад недоступен'}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🧾 Всего заказов в журнале: <b>{'недоступно' if orders_error else len(orders)}</b>\n"
        f"⏳ Ожидают данные: <b>{'недоступно' if orders_error else pending}</b>\n"
        f"📌 Зарезервировано заказов: <b>{'недоступно' if orders_error else reserved}</b>\n"
        f"🛡 Требуют проверки: <b>{'недоступно' if orders_error else review}</b>\n"
        f"📤 Steam-предложений создано: <b>{'недоступно' if orders_error else offers_sent}</b>\n"
        f"🕒 Ожидают подтверждения ASF: <b>{'недоступно' if orders_error else offers_pending_confirmation}</b>\n"
        f"✅ Сделки вручную подтверждены: <b>{'недоступно' if orders_error else completed}</b>\n"
        f"🚫 Отменены: <b>{'недоступно' if orders_error else cancelled}</b>\n"
        + (f"⚠️ {html.escape(orders_error)}\n" if orders_error else "")
        + "━━━━━━━━━━━━━━━━━━\n"
        f"📨 Приём ссылки: <b>{html.escape(mode_label)}</b>\n"
        "🚦 Реальная автовыдача: <b>ПРИОСТАНОВЛЕНА</b>\n"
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


@bot.message_handler(func=lambda m: m.text in {
    "🚦 Автовыдача: ВКЛ 🟢", "🚦 Автовыдача: ВЫКЛ 🔴", "🚦 Автовыдача: ПРИОСТАНОВЛЕНА",
})
def show_funpay_delivery_status(message):
    check_fp_status(message)

@bot.message_handler(func=lambda m: m.text in {"📨 Приём ссылок: ВКЛ 🟢", "📨 Приём ссылок: ВЫКЛ 🔴"})
def toggle_funpay_link_input(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if message.chat.id != db.get("admin_id") or message.from_user.id != db.get("admin_id"):
        return
    with SHARED_DATA_LOCK:
        cfg = load_json(FP_CONFIG_FILE, {})
        cfg["allow_chat_trade_url"] = not (cfg.get("allow_chat_trade_url", True) is True)
        save_json(FP_CONFIG_FILE, cfg)
    state = "ВКЛЮЧЁН" if cfg["allow_chat_trade_url"] else "ВЫКЛЮЧЕН"
    bot.send_message(message.chat.id, f"📨 Приём ссылок из чата FunPay {state}.", reply_markup=build_admin_keyboard())

@bot.message_handler(func=lambda m: m.text == "📋 Панель FunPay — сводка")
def show_funpay_dashboard(message):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    if message.chat.id != db.get("admin_id"):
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

def check_fp_status(message):
    if not _is_wal_admin_message(message):
        return
    # Read the last known state only. Connectivity checks and scheduled lot raises
    # are handled by the background worker, never by this read-only dashboard.
    status_icon = "🟢 ОНЛАЙН АКТИВЕН" if fp_state["online"] else "🔴 НЕ ПОДКЛЮЧЕН"
    auto_status = "ВКЛЮЧЕН 🟢" if is_autostart_enabled() else "ВЫКЛЮЧЕН 🔴"
    try:
        cfg = read_funpay_status_json(FP_CONFIG_FILE, {})
    except (OSError, UnicodeError, json.JSONDecodeError):
        cfg = None
    key = cfg.get("golden_key") if isinstance(cfg, dict) else None
    golden_key_configured = isinstance(key, str) and bool(key.strip())
    if not isinstance(cfg, dict):
        status_icon = "⚠️ КОНФИГУРАЦИЯ НЕДОСТУПНА"
        connection_detail = "Не удалось прочитать funpay_config.json. Проверь файл локально."
    elif fp_state.get("error"):
        connection_detail = "Последняя проверка подключения завершилась ошибкой."
    elif not golden_key_configured:
        connection_detail = "Ключ FunPay не настроен. Настрой его локально в файле funpay_config.json."
    elif not fp_state.get("online"):
        connection_detail = "Ключ сохранён, но соединение ещё не подтверждено. Подожди до 3 минут и снова открой /fp."
    else:
        connection_detail = "Подключение подтверждено."
    try:
        with funpay_orders_lock:
            wal_status = ASSET_RELEASE_JOURNAL.diagnose()["status"]
            if wal_status not in {"idle", "completed"}:
                reconciliation_line = "⚠️ состояние журнала требует проверки: /fpwaldia"
            else:
                ledger = load_funpay_order_ledger(FP_ORDERS_FILE, read_only=True)
                unresolved_count = len(list_unresolved_deliveries(ledger))
                reconciliation_line = (
                    f"⚠️ **{unresolved_count}** — открой /fpuncertain"
                    if unresolved_count else "нет"
                )
    except (FunPayOrderLedgerError, DeliveryReconciliationError, AssetReleaseTransactionError):
        logging.warning("Could not read the delivery reconciliation view for status.")
        reconciliation_line = "⚠️ журнал не прочитан, проверь /fpuncertain"
    text = (
        f"📡 **Статус системы FunPay:**\n\n"
        f"• Статус: **{status_icon}** (ID: `{fp_state['user_id']}`)\n"
        f"• Опрос заказов: {fp_state.get('poll_status', 'Ещё не запущен')}\n"
        f"• Последний пинг: `{fp_state['last_ping']}`\n"
        f"• Автоподнятие лотов: `{fp_state['last_raise']}`\n"
        f"• Диагностика: {connection_detail}\n"
        f"• Заказы, ждущие сверки Steam: {reconciliation_line}\n"
        f"• Автовыдача FunPay: **Приостановлена до подтверждения разрешенного способа передачи**\n"
        f"• Автозапуск Windows: **{auto_status}**\n\n"
        "🔐 Не отправляй golden_key в групповые чаты и не публикуй его в сообщениях покупателям."
    )
    bot.send_message(message.chat.id, text, parse_mode="Markdown")

@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("fpreply_"))
def callback_fp_reply(call):
    message = call.message
    db = read_funpay_status_json(DB_FILE, {})
    if (
        not message
        or not call.from_user
        or not isinstance(db, dict)
        or not is_reconciliation_admin(
            db.get("admin_id"), call.from_user.id, message.chat.id, message.chat.type
        )
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    if not re.fullmatch(r"fpreply_[1-9][0-9]{0,19}(?:_.*)?", call.data or ""):
        bot.answer_callback_query(call.id, "Некорректная кнопка ответа.", show_alert=True)
        return
    parts = call.data.split("_", 2)
    node_id = parts[1]
    buyer_name = parts[2] if len(parts) > 2 else node_id
    active_reply_target[call.message.chat.id] = node_id
    bot.answer_callback_query(call.id)
    bot.send_message(
        call.message.chat.id,
        f"✍️ Напиши следующим сообщением ответ покупателю (чат #node{node_id}).\n"
        f"Отправь /cancel для отмены."
    )

def build_steam_accounts_panel():
    rows, bots_error = list_steam_accounts()
    markup = types.InlineKeyboardMarkup()
    lines = ["🔐 Steam аккаунты\n"]
    active = next((row for row in rows if row["active"]), None)
    if active:
        lines.append(f"🟢 {active['display_name']}\nSteamID: {mask_steam_id(active['steam_id'])}\n")
    else:
        lines.append("Активный аккаунт не выбран.\n")
    others = [row for row in rows if not row["active"]]
    if others:
        lines.append("Другие ASF-аккаунты:")
    for row in others:
        state = "онлайн" if row["online"] else ("офлайн" if row["online"] is not None else "нет данных ASF")
        lines.append(f"⚪ {row['display_name']} — {state}\nSteamID: {mask_steam_id(row['steam_id'])}")
        callback = f"stacc:sel:{row['account_id']}"
        if len(callback.encode("utf-8")) <= 64:
            markup.add(types.InlineKeyboardButton(f"Выбрать {row['display_name']}", callback_data=callback))
    if bots_error:
        lines.append(f"\n⚠️ ASF: {bots_error}")
    markup.add(types.InlineKeyboardButton("🔑 Авторизовать", callback_data="stacc:auth"))
    markup.add(
        types.InlineKeyboardButton("🔎 Проверить", callback_data="stacc:check"),
        types.InlineKeyboardButton("🔄 Обновить склад", callback_data="stacc:refresh"),
    )
    return "\n".join(lines), markup

def login_active_steam_account(password):
    """Interactive login for the active account only; the session is saved under that account."""
    account = get_active_steam_account()
    if not account:
        return None, "Активный Steam-аккаунт не выбран. Открой «🔐 Steam аккаунты»."
    steam_id, id_error = resolve_steam_account_id(account)
    if id_error:
        return None, id_error
    return get_steam_session(
        force_new=True, password_override=password, account=dict(account, steam_id=steam_id)
    )

@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("stacc:"))
def handle_steam_accounts_callback(call):
    db = load_json(DB_FILE, {"admin_id": None, "vouchers": {}})
    admin_id = db.get("admin_id")
    message = call.message
    if (
        not message
        or not admin_id
        or call.from_user.id != admin_id
        or message.chat.id != admin_id
        or message.chat.type != "private"
    ):
        bot.answer_callback_query(call.id, "Нет доступа.", show_alert=True)
        return
    action = call.data.split(":")
    bot.answer_callback_query(call.id)
    if action[1] == "sel" and len(action) == 3:
        ok, text = select_steam_account(action[2])
        if ok:
            check_ok, check_text = check_active_steam_account()
            text += "\n\n" + check_text
            if not check_ok:
                text += "\nНажми «🔑 Авторизовать», затем «🔄 Обновить склад»."
        else:
            text = "❌ " + text
        bot.send_message(message.chat.id, text)
    elif action[1] == "auth":
        pending_steam_password_admin.add(message.chat.id)
        bot.send_message(message.chat.id, "Отправь пароль выбранного Steam-аккаунта следующим сообщением в личный чат. Для отмены — /cancel.")
        return
    elif action[1] == "check":
        bot.send_message(message.chat.id, check_active_steam_account()[1])
    elif action[1] == "refresh":
        handle_refresh_cache(message)
    else:
        return
    text, markup = build_steam_accounts_panel()
    bot.send_message(message.chat.id, text, reply_markup=markup)

@bot.message_handler(func=lambda m: m.text == "🔄 Обновить кэш склада")
def handle_refresh_cache(message):
    bot.send_message(message.chat.id, "🔐 Получаю Steam-сессию и скачиваю инвентарь...")
    try:
        cache_data, err = update_inventory_cache()
    except (FunPayOrderLedgerError, AssetReleaseTransactionError):
        bot.send_message(
            message.chat.id,
            "⚠️ Обновление склада остановлено: не удалось проверить журнал или резервы. Открой /fpwaldia.",
        )
        return
    if err:
        bot.send_message(message.chat.id, f"⚠️ {err}")
        return
    total_sets, details = count_available_sets(cache_data)
    binding = cache_data.get("steam_account") or {}
    lines = [f"✅ **Кэш успешно обновлен!**", f"Всего карточек: **{cache_data['total_cards']} шт.**", f"Готовых полных сетов: **{total_sets} шт.**\n"]
    if binding.get("steam_id"):
        lines.insert(1, f"Аккаунт: `{binding.get('account_id')}` (SteamID {mask_steam_id(binding['steam_id'])})")
    diag = INVENTORY_REFRESH_DIAGNOSTICS
    if diag:
        lines.append(
            f"Диагностика: предметов {diag['items_count']}, описаний {diag['descriptions_count']}, "
            f"карточек (любая рамка) {diag['card_candidates_count']}, обычных {diag['normal_cards_count']}\n"
        )
    for g_name, u_cnt, s_cnt in details:
        lines.append(f"• **{g_name}** ({u_cnt} карт): `{s_cnt} сет.`")
    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "📊 Остатки в кэше")
def handle_show_cache(message):
    with SHARED_DATA_LOCK:
        cache_data, _cache_path, cache_error = load_verified_inventory_cache()
        if not cache_error:
            try:
                vouchers = load_voucher_reservations()
                effective_cache = apply_reserved_assets_to_cache(cache_data, vouchers=vouchers)
                total_sets, details = count_available_sets(effective_cache)
            except (FunPayOrderLedgerError, AssetReleaseTransactionError):
                cache_error = "Не удалось проверить резервы склада."
    if cache_error:
        bot.send_message(message.chat.id, "⚠️ " + cache_error)
        return

    fp_1 = sum(1 for v in vouchers.values() if v.get("platform", "funpay") == "funpay" and v.get("sets") == 1 and not v.get("used") and not v.get("sent_to_fp"))
    fp_5 = sum(1 for v in vouchers.values() if v.get("platform", "funpay") == "funpay" and v.get("sets") == 5 and not v.get("used") and not v.get("sent_to_fp"))
    pl_1 = sum(1 for v in vouchers.values() if v.get("platform") == "playerok" and v.get("sets") == 1 and not v.get("used"))
    pl_5 = sum(1 for v in vouchers.values() if v.get("platform") == "playerok" and v.get("sets") == 5 and not v.get("used"))

    lines = [
        f"📊 **Сводка склада и пулов кодов:**",
        f"📦 Полных сетов в кэше Steam: **{total_sets} шт.**",
        f"🟢 Свободных кодов **FunPay**: `{fp_1} шт.` (по 1 сету) | `{fp_5} шт.` (по 5 сетов)",
        f"🔵 Свободных кодов **Playerok**: `{pl_1} шт.` (по 1 сету) | `{pl_5} шт.` (по 5 сетов)\n"
    ]
    for g_name, u_cnt, s_cnt in details:
        lines.append(f"• **{g_name}** ({u_cnt} карт): `{s_cnt} сет.`")
    bot.send_message(message.chat.id, "\n".join(lines), parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text in [
    "🟢 Коды FunPay (1 сет)", "🟢 Коды FunPay (5 сетов)",
    "🔵 Коды Playerok (1 сет)", "🔵 Коды Playerok (5 сетов)"
])
def gen_codes_formatted(message):
    is_playerok = "Playerok" in message.text
    platform_tag = "playerok" if is_playerok else "funpay"
    sets_count = 1 if "1 сет" in message.text else 5
    count_to_gen = 5 if is_playerok else 10

    ready_lines = []
    with delivery_lock:
        db = load_voucher_database()
        if message.chat.id != db.get("admin_id"):
            return
        if is_playerok and not BOT_USERNAME:
            bot.send_message(
                message.chat.id,
                "⚠️ Имя Telegram-бота не подтверждено. Коды Playerok не созданы.",
            )
            return
        for _ in range(count_to_gen):
            code = f"SET{sets_count}-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
            while code in db["vouchers"]:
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
                    f"Ваш пин-код ({sets_count} полн. сет): {code} | Для получения карточек отправьте этот код и вашу трейд-ссылку боту в Telegram: @{BOT_USERNAME}. Можно отправить их одним сообщением или сначала код, затем ссылку. Не отправляйте трейд-ссылку в чат сделки Playerok — выдача оттуда не выполняется."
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
                session_value, auth_error = login_active_steam_account(password_once)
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
        if text == "🔐 Steam аккаунты":
            panel_text, panel_markup = build_steam_accounts_panel()
            bot.send_message(message.chat.id, panel_text, reply_markup=panel_markup)
            return
        if text == "🔐 Авторизация Steam":
            sess = load_json(SESSION_FILE, {})
            valid = bool(sess.get("steamLoginSecure") and time.time() - sess.get("timestamp", 0) < 43200)
            markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
            markup.add("🔑 Войти в Steam", "📡 Статус Steam")
            markup.add("⬅️ Назад")
            bot.send_message(message.chat.id, "🔐 <b>Авторизация Steam</b>\nСессия: " + ("действует по локальному таймеру" if valid else "нет действующей локальной сессии") + "\nПароль запрашивается только по команде входа. Не отправляй пароль в группы; бот попробует удалить сообщение сразу после получения. Удаление не гарантировано.", reply_markup=markup, parse_mode="HTML")
            return
        if text == "📡 Статус Steam":
            sess = load_json(SESSION_FILE, {})
            valid = bool(sess.get("steamLoginSecure") and time.time() - sess.get("timestamp", 0) < 43200)
            asf_ok, _ = asf_command("status")
            bot.send_message(message.chat.id, "Steam-сессия: " + ("по таймеру активна" if valid else "отсутствует или устарела") + "\nЛогин задан: " + ("да" if STEAM_LOGIN else "нет") + "\nASF: " + ("доступен" if asf_ok else "не отвечает/не запущен"), reply_markup=build_admin_keyboard())
            return
        if text == "🔑 Войти в Steam":
            pending_steam_password_admin.add(message.chat.id)
            bot.send_message(message.chat.id, "Отправь пароль Steam следующим сообщением в личный чат. Бот не запишет его в файл или лог и попробует удалить сообщение сразу. Если передумал — отправь /cancel. Учти: сообщение проходит через Telegram, поэтому локальная консоль безопаснее.")
            return

    # Admin navigation is handled here so all existing actions can reuse
    # build_admin_keyboard() and return to the currently open submenu.
    if message.chat.id == db.get("admin_id"):
        section_buttons = {
            "📦 Склад и коды": "stock",
            "📦 Склад": "stock",
            "🟢 FunPay": "funpay",
            "🔵 Playerok": "playerok",
            "📈 Продажи и аналитика": "sales",
            "⚙️ Настройки": "settings",
        }
        if text in section_buttons:
            admin_menu_state[message.chat.id] = section_buttons[text]
            bot.send_message(message.chat.id, "Выбери действие в разделе:", reply_markup=build_admin_keyboard())
            return
        if text in {ADMIN_BACK_MENU, ADMIN_MAIN_MENU}:
            admin_menu_state[message.chat.id] = "main"
            bot.send_message(message.chat.id, "Главное меню:", reply_markup=build_admin_keyboard())
            return
        if text == "📋 Последние заказы FunPay":
            funpay_orders_cmd(message)
            return
        if text == "📋 Последние сделки Playerok":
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
        if text == "🔄 Проверить состояние бота":
            cfg = load_json(FP_CONFIG_FILE, {})
            playerok_configured = bool(os.getenv("PLAYEROK_TOKEN", "").strip())
            steam_session = load_json(SESSION_FILE, {})
            steam_session_age = time.time() - float(steam_session.get("timestamp", 0) or 0)
            steam_session_valid = bool(steam_session.get("steamLoginSecure")) and 0 <= steam_session_age < 43200
            try:
                _cache, cache_path, cache_error = load_verified_inventory_cache()
                if cache_error:
                    raise OSError(cache_error)
                cache_age = time.time() - os.path.getmtime(cache_path)
                cache_status = f"обновлён {int(cache_age // 60)} мин. назад"
            except OSError:
                cache_status = "файл отсутствует"
            if steam_session_valid:
                steam_status = "свежая по локальному таймеру; серверная проверка не выполнялась"
            elif steam_session.get("steamLoginSecure"):
                steam_status = "устарела по локальному таймеру; нужна повторная авторизация"
            else:
                steam_status = "не найдена; нужна авторизация"
            installed_revision = get_installed_revision()
            revision_text = installed_revision[:12] if installed_revision else "не определена"
            diagnostics = (
                "🔎 <b>Диагностика</b>\n"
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
                "Реальная автовыдача FunPay приостановлена.\n"
                "Автовыдача Playerok: выключена."
            )
            bot.send_message(message.chat.id, diagnostics, reply_markup=build_admin_keyboard(), parse_mode="HTML")
            return

    # Route the dashboard action explicitly before general customer processing.
    if text == "📋 Панель FunPay — сводка" and message.chat.id == db.get("admin_id"):
        show_funpay_dashboard(message)
        return

    if text in {"📈 Продажи и склад", "/sales"} and message.chat.id == db.get("admin_id"):
        bot.send_message(
            message.chat.id,
            build_sales_analytics_text(),
            reply_markup=build_admin_keyboard(),
            parse_mode="Markdown",
        )
        return

    if text in {"🏪 Поставщики", "/suppliers"} and message.chat.id == db.get("admin_id"):
        bot.send_message(
            message.chat.id,
            build_supplier_dashboard_text(),
            reply_markup=build_admin_keyboard(),
            parse_mode="HTML",
        )
        return

    if text in {"🔵 Playerok — панель", "/playerok_status"} and message.chat.id == db.get("admin_id"):
        bot.send_message(
            message.chat.id,
            build_playerok_dashboard_text(),
            reply_markup=build_playerok_dashboard_markup(),
            parse_mode="HTML",
        )
        return

    if text == "/playerok_orders" and message.chat.id == db.get("admin_id"):
        bot.send_message(
            message.chat.id,
            build_playerok_dashboard_text(show_orders=True),
            reply_markup=build_playerok_dashboard_markup(),
            parse_mode="HTML",
        )
        return

    # 1. Ответ админа в чат FunPay
    if message.chat.id == db.get("admin_id"):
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
        execute_delivery(
            message.chat.id,
            code,
            trade_url,
            db,
            offer_transport=send_trade_offer,
            report_pre_send_failure=db["vouchers"][code].get("platform", "funpay") == "funpay",
        )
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
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    create_mutex.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    mutex_name = runtime_instance_mutex_name(DATA_DIR)
    handle = create_mutex(None, True, mutex_name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle


def release_python_instance_mutex(handle):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    release_mutex = kernel32.ReleaseMutex
    release_mutex.argtypes = [wintypes.HANDLE]
    release_mutex.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    released = release_mutex(handle)
    release_error = None if released else ctypes.get_last_error()
    closed = close_handle(handle)
    close_error = None if closed else ctypes.get_last_error()
    if release_error is not None:
        raise ctypes.WinError(release_error)
    if close_error is not None:
        raise ctypes.WinError(close_error)


_instance_mutex = acquire_python_instance_mutex()
if _instance_mutex is None:
    logging.error("Повторный запуск пропущен: уже работает другой экземпляр Telegram-бота.")
    raise SystemExit(23)

funpay_stop_event = threading.Event()
funpay_worker = None
try:
    # A first /start can initialize vouchers before the worker is scheduled.
    # Establish the FunPay journal first so vouchers do not look like legacy data.
    with SHARED_DATA_LOCK:
        if not os.path.lexists(DB_FILE) and not os.path.lexists(FP_ORDERS_FILE):
            load_funpay_orders()
    try:
        BOT_USERNAME = bot.get_me().username
    except Exception as exc:
        BOT_USERNAME = None
        logging.warning("Не удалось определить имя Telegram-бота (%s).", type(exc).__name__)
    worker = threading.Thread(target=funpay_background_worker, daemon=True)
    worker.start()
    funpay_worker = worker
    start_playerok_monitor()
    # Long-poll timeout is shorter than the HTTP read timeout so transient socket resets
    # are treated as retriable transport errors by pyTelegramBotAPI's infinity loop.
    # `timeout` is the synchronous TeleBot connection timeout. Do not pass `request_timeout` here.
    bot.infinity_polling(timeout=45, skip_pending=False)
    if restart_requested:
        raise SystemExit(43 if update_restart_requested else 42)
finally:
    stop_accepting_delivery_transports()
    funpay_stop_event.set()
    wait_for_delivery_transports()
    if funpay_worker is not None:
        funpay_worker.join(timeout=30)
        if funpay_worker.is_alive():
            logging.warning(
                "FunPay worker is still stopping; retaining the instance mutex until it exits."
            )
            funpay_worker.join()
    try:
        release_python_instance_mutex(_instance_mutex)
    except OSError:
        logging.exception("Could not release the bot instance mutex cleanly.")
