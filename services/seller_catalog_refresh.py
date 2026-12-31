"""Явное обновление каталогов только на время сеанса приложения."""
from __future__ import annotations

import threading

from services.seller_supplier_catalogs import SOURCES

INTERVAL_SECONDS = 600


class CatalogRefresh:
    def __init__(self, workspace, *, interval=INTERVAL_SECONDS):
        self.workspace = workspace
        self.interval = interval
        self._lock = threading.RLock()
        self._jobs = {}
        self._states = {}

    def status(self):
        with self._lock:
            return {source: {"running": source in self._jobs,
                             "state": self._states.get(source, "Выключено")}
                    for source in SOURCES}

    def start(self, source, currency, confirmed):
        if (self.workspace.isolated or confirmed is not True or source not in SOURCES
                or currency not in ("RUB", "USD")):
            raise ValueError("Подтвердите обновление доступного каталога на время сеанса.")
        self.workspace.require_plugin(source)
        if not self.workspace.secret(source):
            raise ValueError("Сначала подключите поставщика.")
        with self._lock:
            if source in self._jobs:
                raise ValueError("Обновление уже запущено или останавливается.")
            stop = threading.Event()
            worker = threading.Thread(target=self._run, args=(source, currency, stop), daemon=True,
                                      name="SteamCart-Catalog-" + source)
            self._jobs[source] = (stop, worker)
            self._states[source] = "Ожидает обновления"
            worker.start()
        return self.status()

    def _run(self, source, currency, stop):
        try:
            while not stop.is_set():
                with self._lock:
                    self._states[source] = "Чтение каталога"
                try:
                    self.workspace.operations().check_supplier(source, currency, True, cancelled=stop.is_set)
                except Exception:
                    state = "Обновление не удалось. Повтор позже."
                else:
                    state = "Обновлено. Ожидает следующей проверки."
                with self._lock:
                    if not stop.is_set():
                        self._states[source] = state
                stop.wait(self.interval)
        finally:
            with self._lock:
                self._jobs.pop(source, None)
                self._states[source] = "Выключено"

    def stop(self, source):
        if source not in SOURCES:
            raise ValueError("Неизвестный поставщик.")
        with self._lock:
            if source in self._jobs:
                self._states[source] = "Останавливается"
                self._jobs[source][0].set()
        return self.status()

    def close(self):
        with self._lock:
            jobs = list(self._jobs.values())
            for stop, _ in jobs:
                stop.set()
        for _, worker in jobs:
            # Не освобождаем профиль, пока запрос не завершён или не отменён.
            worker.join()
