"""Read-only presentation of the local watchdog state."""
from __future__ import annotations

import html
import os
import time
from pathlib import Path

from watchdog_model import (
    актуальные_перезапуски,
    оценить_сторожа,
    прочитать_heartbeat,
    прочитать_историю_перезапусков,
)


def build_watchdog_status(heartbeat_path: str | Path, history_path: str | Path, *, now: float | None = None, stale_seconds: float = 120, window_seconds: float = 900, max_restarts: int = 3) -> str:
    current = time.time() if now is None else now
    heartbeat = прочитать_heartbeat(heartbeat_path)
    history = прочитать_историю_перезапусков(history_path)
    recent = актуальные_перезапуски(history, сейчас=current, окно_сек=window_seconds)
    decision = оценить_сторожа(сейчас=current, heartbeat=heartbeat, устаревание_сек=stale_seconds, перезапусков_за_окно=len(recent), максимум_перезапусков=max_restarts)
    lines = ["🛡 <b>Watchdog</b>", f"Решение: <code>{html.escape(decision.действие.value)}</code>", f"Причина: {html.escape(decision.причина)}", f"Перезапуски за окно: <b>{len(recent)}/{max_restarts}</b>"]
    if heartbeat is None:
        lines.append("Heartbeat: отсутствует")
    else:
        age = max(0.0, current - heartbeat.timestamp)
        lines.extend([f"Heartbeat: <b>{age:.0f} сек. назад</b>", f"PID: <code>{heartbeat.pid}</code> ({'процесс текущего пользователя' if heartbeat.pid == os.getpid() else 'процесс бота'})", f"Ревизия: <code>{html.escape(heartbeat.revision[:12])}</code>"])
    lines.append("ℹ️ Read-only: эта команда не перезапускает бот и не меняет файлы.")
    return "\n".join(lines)