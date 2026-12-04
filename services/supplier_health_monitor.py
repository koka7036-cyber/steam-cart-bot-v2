"""Управляемый read-only монитор доступности API поставщиков."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any

from supplier_health import отпечаток_конфигурации_поставщика


class SupplierHealthMonitor:
    """Опросить только явно включённые конфигурации и корректно остановиться."""

    def __init__(
        self,
        *,
        get_providers: Callable[[], Iterable[Any]],
        probe: Callable[[Any, threading.Event], bool | None],
        persist: Callable[[Any, bool, float], None],
        logger: logging.Logger | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._get_providers = get_providers
        self._probe = probe
        self._persist = persist
        self._logger = logger or logging.getLogger(__name__)
        self._monotonic = monotonic
        self._next_checks: dict[str, tuple[int, float]] = {}

    def run(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            try:
                providers = tuple(self._get_providers())
            except Exception as exc:
                self._logger.warning(
                    "Фоновый монитор поставщиков не прочитал настройки (%s)",
                    type(exc).__name__,
                )
                providers = ()

            now = self._monotonic()
            next_wait = 60.0
            for provider in providers[:32]:
                if stop_event.is_set():
                    break
                interval = getattr(provider, "monitor_interval_seconds", None)
                if interval is None:
                    continue
                if (
                    isinstance(interval, bool)
                    or not isinstance(interval, int)
                    or not 900 <= interval <= 86_400
                ):
                    self._logger.warning("Фоновый монитор пропустил поставщика с неверным интервалом.")
                    continue
                try:
                    fingerprint = отпечаток_конфигурации_поставщика(provider)
                except (TypeError, ValueError, AttributeError):
                    self._logger.warning("Фоновый монитор пропустил неверную конфигурацию поставщика.")
                    continue
                scheduled = self._next_checks.get(fingerprint)
                due = (
                    scheduled[1]
                    if scheduled is not None and scheduled[0] == interval
                    else now
                )
                if due > now:
                    next_wait = min(next_wait, due - now)
                    continue

                started = self._monotonic()
                self._next_checks[fingerprint] = (interval, started + interval)
                success = False
                try:
                    probe_result = self._probe(provider, stop_event)
                except Exception as exc:
                    self._logger.warning(
                        "Фоновая проверка API поставщика завершилась ошибкой (%s)",
                        type(exc).__name__,
                    )
                    probe_result = False
                if probe_result is None and stop_event.is_set():
                    break
                if probe_result is None:
                    continue
                success = probe_result is True
                try:
                    self._persist(provider, success, started)
                except Exception as exc:
                    self._logger.warning(
                        "Не удалось сохранить результат фоновой проверки (%s)",
                        type(exc).__name__,
                    )
                next_wait = min(next_wait, float(interval))

            if not stop_event.is_set():
                stop_event.wait(max(0.1, min(60.0, next_wait)))
