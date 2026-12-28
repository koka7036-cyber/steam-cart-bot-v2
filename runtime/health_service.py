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
from contextlib import nullcontext
from collections.abc import Callable
from pathlib import Path

from heartbeat import записать_heartbeat

from watchdog_model import (
    ДействиеСторожа,
    РешениеСторожа,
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
        operation: Callable = nullcontext,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self.path = Path(path)
        self.revision_provider = revision_provider
        self.interval_seconds = interval_seconds
        self.logger = logger or logging.getLogger(__name__)
        self.operation = operation

    def write_once(self) -> None:
        revision = self.revision_provider() or "unknown"
        with self.operation():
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
    recovery_marker_path: str | Path | None = None,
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
    recovery_marker_state = "не задан"
    if recovery_marker_path is not None:
        try:
            Path(recovery_marker_path).lstat()
        except FileNotFoundError:
            recovery_marker_state = "не обнаружен"
        except OSError:
            recovery_marker_state = "не удалось проверить"
            decision = РешениеСторожа(
                ДействиеСторожа.ПАУЗА,
                "не удалось проверить marker восстановления updater",
            )
        else:
            recovery_marker_state = "обнаружен"
            decision = РешениеСторожа(
                ДействиеСторожа.ПАУЗА,
                "требуется ручное восстановление после updater rollback",
            )
    lines = [
        "🛡 <b>Watchdog</b>",
        f"Решение: <code>{html.escape(decision.действие.value)}</code>",
        f"Причина: {html.escape(decision.причина)}",
        f"Перезапуски за окно: <b>{len(recent)}/{max_restarts}</b>",
        f"Маркер восстановления updater: <code>{html.escape(recovery_marker_state)}</code>",
    ]
    if recovery_marker_state == "обнаружен":
        lines.extend([
            "⚠️ <b>Автозапуск заблокирован.</b> Сверь установленные файлы с backup в <code>backups/</code> и восстанови целостную версию.",
            "Удали <code>.bot_update_recovery_required</code> только после ручной проверки целостности.",
        ])
    elif recovery_marker_state == "не удалось проверить":
        lines.append("⚠️ Автозапуск заблокирован, пока состояние recovery marker не удаётся проверить.")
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
