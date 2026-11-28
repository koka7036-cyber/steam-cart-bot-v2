"""Одноразовая проверка heartbeat и безопасный перезапуск бота на Windows."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import time
from notifications import отправить_телеграм

from watchdog_model import (
    ДействиеСторожа,
    актуальные_перезапуски,
    оценить_сторожа,
    прочитать_heartbeat,
    прочитать_историю_перезапусков,
    записать_историю_перезапусков,
)


BASE_DIR = Path(__file__).resolve().parent
HEARTBEAT_FILE = BASE_DIR / "bot_heartbeat.json"
RESTART_HISTORY_FILE = BASE_DIR / "watchdog_restarts.json"
ADMIN_STATE_FILE = BASE_DIR / "vouchers.json"
RUNNER = BASE_DIR / "run_bot.ps1"


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--heartbeat", type=Path, default=HEARTBEAT_FILE)
    result.add_argument("--history", type=Path, default=RESTART_HISTORY_FILE)
    result.add_argument("--run-script", type=Path, default=RUNNER)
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
    print(f"action={decision.действие.value} reason={decision.причина}")
    if args.notify and decision.действие != ДействиеСторожа.НЕТ:
        token = os.getenv("TG_TOKEN", "")
        chat_id = os.getenv("WATCHDOG_NOTIFY_CHAT_ID", "")
        if not chat_id:
            try:
                import json
                chat_id = str(json.loads(ADMIN_STATE_FILE.read_text(encoding="utf-8")).get("admin_id") or "")
            except (OSError, ValueError, TypeError):
                chat_id = ""
        if token and chat_id:
            try:
                отправить_телеграм(token, chat_id, f"🛡 Watchdog: {decision.действие.value}. Причина: {decision.причина}.")
            except Exception as exc:
                print(f"notify=ошибка тип={type(exc).__name__}")
        else:
            print("notify=пропущено причина=не настроен личный чат администратора")

    if decision.действие != ДействиеСторожа.ПЕРЕЗАПУСК or not args.restart:
        return 0 if decision.действие != ДействиеСторожа.ПАУЗА else 2
    if os.name != "nt":
        print("action=пауза reason=перезапуск поддерживается только в Windows")
        return 2
    if not args.run_script.is_file():
        print("action=пауза reason=run_bot.ps1 отсутствует")
        return 2

    updated_history = (*recent, now)
    записать_историю_перезапусков(args.history, updated_history)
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
    print("action=перезапуск reason=run_bot.ps1 запущен")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_once(parser().parse_args()))
