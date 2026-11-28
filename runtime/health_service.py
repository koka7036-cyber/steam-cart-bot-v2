"""Read-only health/watchdog presentation service.

The service only reads local heartbeat/history files and formats a Telegram
message. It never restarts processes or changes runtime state.
"""
from __future__ import annotations

import html
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from heartbeat import записать_heartbeat

from watchdog_model import (
    актуальные_перезапуски,
    оценить_сторожа,
    прочитать_heartbeat,
    прочитать_историю_перезапусков,
)


class HeartbeatService:
    """Write the bot heartbeat periodically without owning business logic."""

    def __init__(
        self,
        path: str | Path,
        revision_provider: Callable[[], str | None],
        *,
        interval_seconds: float = 30.0,
        logger: logging.Logger | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self.path = Path(path)
        self.revision_provider = revision_provider
        self.interval_seconds = interval_seconds
        self.logger = logger or logging.getLogger(__name__)

    def write_once(self) -> None:
        revision = self.revision_provider() or "unknown"
        записать_heartbeat(self.path, revision=revision)

    def run(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        while not stop.is_set():
            try:
                self.write_once()
            except Exception:
                self.logger.exception("Не удалось записать heartbeat")
            stop.wait(self.interval_seconds)

    def start(self, *, name: str = "BotHeartbeat", daemon: bool = True) -> tuple[threading.Thread, threading.Event]:
        stop_event = threading.Event()
        thread = threading.Thread(target=self.run, args=(stop_event,), name=name, daemon=daemon)
        thread.start()
        return thread, stop_event


def build_watchdog_status(
    heartbeat_path: str | Path,
    history_path: str | Path,
    *,
    now: float | None = None,
    stale_seconds: float = 120,
    window_seconds: float = 900,
    max_restarts: int = 3,
) -> str:
    """Return a safe, read-only Telegram status for the local watchdog."""
    current = time.time() if now is None else now
    heartbeat = прочитать_heartbeat(heartbeat_path)
    history = прочитать_историю_перезапусков(history_path)
    recent = актуальные_перезапуски(history, сейчас=current, окно_сек=window_seconds)
    decision = оценить_сторожа(
        сейчас=current,
        heartbeat=heartbeat,
        устаревание_сек=stale_seconds,
        перезапусков_за_окно=len(recent),
        максимум_перезапусков=max_restarts,
    )
    lines = [
        "🛡 <b>Watchdog</b>",
        f"Решение: <code>{html.escape(decision.действие.value)}</code>",
        f"Причина: {html.escape(decision.причина)}",
        f"Перезапуски за окно: <b>{len(recent)}/{max_restarts}</b>",
    ]
    if heartbeat is None:
        lines.append("Heartbeat: отсутствует")
    else:
        age = max(0.0, current - heartbeat.timestamp)
        owner = "процесс текущего пользователя" if heartbeat.pid == os.getpid() else "процесс бота"
        lines.extend(
            [
                f"Heartbeat: <b>{age:.0f} сек. назад</b>",
                f"PID: <code>{heartbeat.pid}</code> ({owner})",
                f"Ревизия: <code>{html.escape(heartbeat.revision[:12])}</code>",
            ]
        )
    lines.append("ℹ️ Read-only: эта команда не перезапускает бот и не меняет файлы.")
    return "\n".join(lines)
