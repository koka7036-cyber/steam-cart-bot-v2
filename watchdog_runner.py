"""Одноразовая проверка heartbeat и безопасный перезапуск бота на Windows."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from notifications import отправить_телеграм

from watchdog_model import (
    ДействиеСторожа,
    РешениеСторожа,
    актуальные_перезапуски,
    оценить_сторожа,
    прочитать_heartbeat,
    прочитать_историю_перезапусков,
    записать_историю_перезапусков,
)


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("CARDBOT_DATA_DIR") or BASE_DIR).expanduser().resolve()
HEARTBEAT_FILE = DATA_DIR / "bot_heartbeat.json"
RESTART_HISTORY_FILE = DATA_DIR / "watchdog_restarts.json"
ADMIN_STATE_FILE = DATA_DIR / "vouchers.json"
RUNNER = BASE_DIR / "run_bot.ps1"
UPDATE_RECOVERY_MARKER = BASE_DIR / ".bot_update_recovery_required"
PYTHON_BOT_MUTEX = r"Local\CardBotPythonTelegramPolling"
ADMIN_STATE_MAX_BYTES = 64 * 1024


def _watchdog_admin_chat_id(path: Path = ADMIN_STATE_FILE) -> str:
    """Read a valid admin chat ID, rejecting ambiguous or oversized state."""
    try:
        with path.open("rb") as file:
            raw = file.read(ADMIN_STATE_MAX_BYTES + 1)
        if len(raw) > ADMIN_STATE_MAX_BYTES:
            return ""

        def reject_duplicate_keys(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON key")
                result[key] = value
            return result

        state = json.loads(raw.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
        if not isinstance(state, dict):
            return ""
        value = state.get("admin_id")
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            return ""
        chat_id = str(value).strip()
        return chat_id if chat_id.isdecimal() and int(chat_id) > 0 else ""
    except (OSError, UnicodeError, ValueError, TypeError):
        return ""


def _python_bot_mutex_state() -> bool | None:
    """Return True if the bot mutex is held, False if free, None if unknown."""
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_mutex = kernel32.OpenMutexW
    open_mutex.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    open_mutex.restype = ctypes.c_void_p
    wait = kernel32.WaitForSingleObject
    wait.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    wait.restype = ctypes.c_uint32
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int
    release_mutex = kernel32.ReleaseMutex
    release_mutex.argtypes = [ctypes.c_void_p]
    release_mutex.restype = ctypes.c_int

    ctypes.set_last_error(0)
    handle = open_mutex(0x00100000, False, PYTHON_BOT_MUTEX)  # SYNCHRONIZE
    if not handle:
        return False if ctypes.get_last_error() == 2 else None  # ERROR_FILE_NOT_FOUND
    try:
        result = wait(handle, 0)
        if result == 0x00000102:  # WAIT_TIMEOUT: another thread owns the mutex
            return True
        if result in (0x00000000, 0x00000080):  # WAIT_OBJECT_0 / WAIT_ABANDONED
            return False if release_mutex(handle) else None
        return None
    finally:
        close_handle(handle)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--heartbeat", type=Path, default=HEARTBEAT_FILE)
    result.add_argument("--history", type=Path, default=RESTART_HISTORY_FILE)
    result.add_argument("--run-script", type=Path, default=RUNNER)
    result.add_argument("--recovery-marker", type=Path, default=UPDATE_RECOVERY_MARKER)
    result.add_argument("--stale-seconds", type=float, default=120)
    result.add_argument("--window-seconds", type=float, default=900)
    result.add_argument("--max-restarts", type=int, default=3)
    result.add_argument("--now", type=float, default=None, help=argparse.SUPPRESS)
    result.add_argument(
        "--restart",
        action="store_true",
        help="запустить run_bot.ps1 только если watchdog разрешит перезапуск",
    )
    result.add_argument("--notify", action="store_true", help="уведомить настроенный личный чат администратора")
    return result


def run_once(args: argparse.Namespace) -> int:
    now = time.time() if args.now is None else args.now
    heartbeat = прочитать_heartbeat(args.heartbeat)
    history = прочитать_историю_перезапусков(args.history)
    recent = актуальные_перезапуски(history, сейчас=now, окно_сек=args.window_seconds)
    decision = оценить_сторожа(
        сейчас=now,
        heartbeat=heartbeat,
        устаревание_сек=args.stale_seconds,
        перезапусков_за_окно=len(recent),
        максимум_перезапусков=args.max_restarts,
    )
    try:
        args.recovery_marker.lstat()
    except FileNotFoundError:
        pass
    except OSError:
        decision = РешениеСторожа(
            ДействиеСторожа.ПАУЗА,
            "не удалось проверить marker восстановления updater",
        )
    else:
        decision = РешениеСторожа(
            ДействиеСторожа.ПАУЗА,
            "требуется ручное восстановление после неудачного updater rollback",
        )
    if decision.действие == ДействиеСторожа.ПЕРЕЗАПУСК and args.restart:
        if os.name != "nt":
            decision = РешениеСторожа(ДействиеСторожа.ПАУЗА, "перезапуск поддерживается только в Windows")
        elif not args.run_script.is_file():
            decision = РешениеСторожа(ДействиеСторожа.ПАУЗА, "run_bot.ps1 отсутствует")
        else:
            mutex_state = _python_bot_mutex_state()
            if mutex_state is True:
                decision = РешениеСторожа(
                    ДействиеСторожа.ПАУЗА,
                    "heartbeat устарел, но Python-бот всё ещё владеет mutex",
                )
            elif mutex_state is None:
                decision = РешениеСторожа(
                    ДействиеСторожа.ПАУЗА,
                    "не удалось определить состояние Python mutex",
                )
    print(f"action={decision.действие.value} reason={decision.причина}")
    if args.notify and decision.действие != ДействиеСторожа.НЕТ:
        token = os.getenv("TG_TOKEN", "")
        chat_id = os.getenv("WATCHDOG_NOTIFY_CHAT_ID", "")
        if not chat_id:
            chat_id = _watchdog_admin_chat_id()
        if token and chat_id:
            try:
                отправить_телеграм(token, chat_id, f"🛡 Watchdog: {decision.действие.value}. Причина: {decision.причина}.")
            except Exception as exc:
                print(f"notify=ошибка тип={type(exc).__name__}")
        else:
            print("notify=пропущено причина=не настроен личный чат администратора")

    if decision.действие != ДействиеСторожа.ПЕРЕЗАПУСК or not args.restart:
        return 0 if decision.действие != ДействиеСторожа.ПАУЗА else 2

    updated_history = (*recent, now)
    try:
        записать_историю_перезапусков(args.history, updated_history)
    except OSError as exc:
        print(f"action=пауза reason=не_удалось_сохранить_историю тип={type(exc).__name__}")
        return 2
    try:
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(args.run_script),
            ],
            cwd=str(args.run_script.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        # A process that could not be created must not consume the restart budget.
        # If history rollback itself fails, fail closed with the attempt retained.
        try:
            записать_историю_перезапусков(args.history, recent)
        except OSError as history_exc:
            print(f"action=пауза reason=не_удалось_запустить_или_восстановить_историю тип={type(history_exc).__name__}")
            return 2
        print(f"action=пауза reason=не_удалось_запустить_run_bot.ps1 тип={type(exc).__name__}")
        return 2
    print("action=перезапуск reason=run_bot.ps1 запущен")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_once(parser().parse_args()))
