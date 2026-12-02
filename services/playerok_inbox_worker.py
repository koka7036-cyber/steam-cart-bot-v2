"""Управляемая фоновая обработка read-only очереди Playerok inbox."""
from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable
from threading import Event
from typing import Any


class PlayerokInboxWorker:
    """Периодически обрабатывает durable inbox и переживает временные ошибки."""

    def __init__(
        self,
        process_batch: Callable[[int], Any],
        *,
        batch_size: int = 25,
        idle_interval_seconds: float = 2,
        interval_seconds: float = 15,
        logger: logging.Logger | None = None,
    ) -> None:
        if not callable(process_batch):
            raise ValueError("Обработчик Playerok inbox должен быть вызываемым")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 1000:
            raise ValueError("Размер пакета Playerok inbox должен быть от 1 до 1000")
        if not self._valid_interval(idle_interval_seconds, minimum=0, exclusive=True):
            raise ValueError("Пауза Playerok inbox должна быть от 0 до 3600 секунд")
        if not self._valid_interval(interval_seconds, minimum=0.1, exclusive=False):
            raise ValueError("Интервал worker Playerok должен быть от 0,1 до 3600 секунд")
        self._process_batch = process_batch
        self._batch_size = batch_size
        self._idle_interval_seconds = float(idle_interval_seconds)
        self._interval_seconds = float(interval_seconds)
        self._logger = logger or logging.getLogger(__name__)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @staticmethod
    def _valid_interval(value: object, *, minimum: float, exclusive: bool) -> bool:
        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
            and (value > minimum if exclusive else value >= minimum)
            and value <= 3600
        )

    def start(self) -> bool:
        """Запустить один управляемый daemon-поток; повторный запуск ничего не дублирует."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_managed,
                name="PlayerokInboxWorker",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout: float | None = None) -> bool:
        """Остановить управляемый поток и дождаться его в пределах timeout."""
        if timeout is not None and (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout < 0
        ):
            raise ValueError("Тайм-аут остановки worker задан некорректно")
        self._stop_event.set()
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(timeout)
        return not thread.is_alive()

    def run(self, stop_event: Event) -> None:
        """Обрабатывать очередь до запроса остановки внешним lifecycle-владельцем."""
        if not callable(getattr(stop_event, "is_set", None)) or not callable(
            getattr(stop_event, "wait", None)
        ):
            raise TypeError("Для остановки worker требуется объект Event")
        self._drain(stop_event, managed=False)

    def _run_managed(self) -> None:
        self._drain(self._stop_event, managed=True)

    def _drain(self, stop_event: Event, *, managed: bool) -> None:
        while not stop_event.is_set():
            result = None
            try:
                result = self._process_batch(self._batch_size)
            except Exception as exc:
                # Текст исключения может раскрыть путь, URL или данные заказа.
                self._logger.error(
                    "Ошибка фоновой сверки очереди Playerok (%s)", type(exc).__name__
                )
            if managed:
                checked = getattr(result, "проверено", 0)
                deferred = getattr(result, "отложено", 0)
                valid_result = (
                    isinstance(checked, int) and not isinstance(checked, bool) and checked >= 0
                    and isinstance(deferred, int) and not isinstance(deferred, bool) and deferred >= 0
                )
                if valid_result and checked > 0 and deferred == 0:
                    continue
                wait_seconds = self._idle_interval_seconds
            else:
                wait_seconds = self._interval_seconds
            if stop_event.wait(wait_seconds):
                break
