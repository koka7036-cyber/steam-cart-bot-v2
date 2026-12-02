"""Управляемый фоновый drain read-only очереди Playerok."""
from __future__ import annotations

import logging
from collections.abc import Callable
from threading import Event
from typing import Any


class PlayerokInboxWorker:
    """Периодически запускает consumer и продолжает работу после временных ошибок."""

    def __init__(
        self,
        process_batch: Callable[[int], Any],
        *,
        batch_size: int = 10,
        interval_seconds: float = 15,
        logger: logging.Logger | None = None,
    ) -> None:
        if not callable(process_batch):
            raise TypeError("Обработчик очереди Playerok должен быть вызываемым")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 100:
            raise ValueError("Размер пакета Playerok должен быть от 1 до 100")
        if (
            isinstance(interval_seconds, bool)
            or not isinstance(interval_seconds, (int, float))
            or not 0.1 <= interval_seconds <= 3600
        ):
            raise ValueError("Интервал worker Playerok должен быть от 0,1 до 3600 секунд")
        self._process_batch = process_batch
        self._batch_size = batch_size
        self._interval_seconds = float(interval_seconds)
        self._logger = logger or logging.getLogger(__name__)

    def run(self, stop_event: Event) -> None:
        """Обрабатывать durable inbox до запроса остановки без busy loop."""
        if not callable(getattr(stop_event, "is_set", None)) or not callable(
            getattr(stop_event, "wait", None)
        ):
            raise TypeError("Для остановки worker требуется объект Event")
        while not stop_event.is_set():
            try:
                self._process_batch(self._batch_size)
            except Exception as exc:
                # Не писать текст ошибки: он может содержать URL или чужие данные.
                self._logger.error(
                    "Ошибка фоновой сверки очереди Playerok (%s)", type(exc).__name__
                )
            if stop_event.wait(self._interval_seconds):
                break
