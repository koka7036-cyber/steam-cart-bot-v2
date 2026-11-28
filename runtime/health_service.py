"""Runtime heartbeat service with a small, testable lifecycle boundary."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from heartbeat import записать_heartbeat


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
