"""Управляемый разбор очередей площадок без внешних торговых действий."""
from __future__ import annotations

import logging
from collections.abc import Callable
from threading import Event
from typing import Any


class MarketplaceInboxWorker:
    """Периодически запускает consumer и продолжает работу после временных ошибок.

    Consumer может записывать снимки и резервировать общий локальный склад после
    явного события оплаты; выдачу товара и изменения на площадке worker не выполняет.
    """

    def __init__(
        self,
        process_batch: Callable[[int], Any],
        *,
        batch_size: int = 10,
        max_batches_per_cycle: int = 5,
        interval_seconds: float = 15,
        logger: logging.Logger | None = None,
        marketplace: str = "Playerok",
    ) -> None:
        if marketplace not in ("Playerok", "FunPay"):
            raise ValueError("Неизвестная площадка очереди")
        if not callable(process_batch):
            raise TypeError(f"Обработчик очереди {marketplace} должен быть вызываемым")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 100:
            raise ValueError(f"Размер пакета {marketplace} должен быть от 1 до 100")
        if (
            isinstance(max_batches_per_cycle, bool)
            or not isinstance(max_batches_per_cycle, int)
            or not 1 <= max_batches_per_cycle <= 20
        ):
            raise ValueError(f"Число пакетов {marketplace} за цикл должно быть от 1 до 20")
        if (
            isinstance(interval_seconds, bool)
            or not isinstance(interval_seconds, (int, float))
            or not 0.1 <= interval_seconds <= 3600
        ):
            raise ValueError(f"Интервал worker {marketplace} должен быть от 0,1 до 3600 секунд")
        self._process_batch = process_batch
        self._batch_size = batch_size
        self._max_batches_per_cycle = max_batches_per_cycle
        self._interval_seconds = float(interval_seconds)
        self._logger = logger or logging.getLogger(__name__)
        self._marketplace = marketplace

    def run(self, stop_event: Event) -> None:
        """Обрабатывать durable inbox до запроса остановки без busy loop."""
        if not callable(getattr(stop_event, "is_set", None)) or not callable(
            getattr(stop_event, "wait", None)
        ):
            raise TypeError("Для остановки worker требуется объект Event")
        while not stop_event.is_set():
            for _ in range(self._max_batches_per_cycle):
                if stop_event.is_set():
                    break
                try:
                    result = self._process_batch(self._batch_size)
                except Exception as exc:
                    # Не писать текст ошибки: он может содержать URL или чужие данные.
                    self._logger.error(
                        "Ошибка фоновой сверки очереди %s (%s)", self._marketplace, type(exc).__name__
                    )
                    break
                processed = getattr(result, "проверено", None)
                if type(processed) is not int or processed != self._batch_size:
                    break
            if stop_event.wait(self._interval_seconds):
                break
