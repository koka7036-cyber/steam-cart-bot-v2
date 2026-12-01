"""Фоновая обработка read-only очереди Playerok inbox."""
from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable


class PlayerokInboxWorker:
    """Периодически сверяет durable inbox, не выполняя операций продажи."""

    def __init__(
        self,
        process_batch: Callable[[int], object],
        *,
        batch_size: int = 25,
        idle_interval_seconds: float = 2,
        logger: logging.Logger | None = None,
    ) -> None:
        if not callable(process_batch):
            raise ValueError("Обработчик Playerok inbox должен быть вызываемым")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 1000:
            raise ValueError("Размер пакета Playerok inbox должен быть от 1 до 1000")
        if (
            isinstance(idle_interval_seconds, bool)
            or not isinstance(idle_interval_seconds, (int, float))
            or not math.isfinite(idle_interval_seconds)
            or idle_interval_seconds <= 0
            or idle_interval_seconds > 3600
        ):
            raise ValueError("Пауза Playerok inbox должна быть от 0 до 3600 секунд")
        self._process_batch = process_batch
        self._batch_size = batch_size
        self._idle_interval_seconds = float(idle_interval_seconds)
        self._logger = logger or logging.getLogger(__name__)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        """Запустить один daemon worker; повторный start не создаёт поток."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="PlayerokInboxWorker",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout: float | None = None) -> bool:
        """Остановить цикл и дождаться потока в пределах timeout."""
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

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                result = self._process_batch(self._batch_size)
                checked = getattr(result, "проверено", 0)
                deferred = getattr(result, "отложено", 0)
                if (
                    isinstance(checked, bool) or not isinstance(checked, int) or checked < 0
                    or isinstance(deferred, bool) or not isinstance(deferred, int) or deferred < 0
                ):
                    raise ValueError("Результат сверки Playerok inbox задан некорректно")
            except Exception as exc:
                self._logger.error(
                    "Фоновая сверка Playerok inbox не выполнена (%s)", type(exc).__name__,
                )
                checked = 0
                deferred = 0
            if checked == 0 or deferred:
                self._stop_event.wait(self._idle_interval_seconds)
