"""Управление явно запущенными подписками в процессе панели."""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import Event, Lock, Thread, current_thread
import re
import time

from services.dashboard_activity import активность_панели


@dataclass
class _Subscription:
    stop: Event = field(default_factory=Event)
    thread: Thread | None = None
    state: str = "запущена"
    processed: int = 0
    review_key: str | None = None


class PluginSubscriptions:
    def __init__(self, staging_factory, *, interval=30):
        if not callable(staging_factory) or not 1 <= interval <= 3600:
            raise ValueError("Некорректная настройка подписок")
        self._factory = staging_factory
        self._interval = interval
        self._lock = Lock()
        self._entries = {}
        self._closed = False

    def status(self):
        with self._lock:
            return [{"name": name, "version": version, "state": entry.state, "processed": entry.processed,
                     **({"review_key": entry.review_key} if entry.review_key else {})}
                    for (name, version), entry in self._entries.items()]

    def start(self, name, version):
        staging = self._factory()
        if staging.trading_db is None or not staging.trading_db.is_file():
            raise ValueError("История ядра не подключена")
        staging._verified_package(name, version, subscription=True)
        key = (name, version)
        with self._lock:
            if self._closed:
                raise ValueError("Панель закрывается")
            existing = self._entries.get(key)
            if existing and existing.thread and existing.thread.is_alive():
                raise ValueError("Подписка уже запущена или останавливается")
            active = sum(bool(item.thread and item.thread.is_alive()) for item in self._entries.values())
            if active >= 4:
                raise ValueError("Достигнут предел активных подписок")
            if key not in self._entries and len(self._entries) >= 32:
                stale = next((k for k, item in self._entries.items() if not item.thread or not item.thread.is_alive()), None)
                if stale is None:
                    raise ValueError("Достигнут предел подписок")
                del self._entries[stale]
            entry = _Subscription()
            entry.thread = Thread(target=self._run, args=(entry, name, version), name="plugin-subscription", daemon=True)
            if not активность_панели.begin():
                raise ValueError("Панель завершает работу")
            self._entries[key] = entry
            try:
                entry.thread.start()
            except RuntimeError:
                del self._entries[key]
                raise
            finally:
                активность_панели.finish()

    def _run(self, entry, name, version):
        state = "остановлена"
        try:
            while not entry.stop.is_set():
                if not активность_панели.begin():
                    break
                try:
                    result = self._factory().replay_events(name, version, limit=1)
                    with self._lock:
                        entry.processed += result["обработано"]
                        if result["состояние"] == "требуется проверка":
                            state = "требуется проверка"
                            key = result.get("событие")
                            if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key):
                                entry.review_key = key
                            break
                finally:
                    активность_панели.finish()
                if result["обработано"] == 0:
                    entry.stop.wait(self._interval)
        except Exception:
            state = "ошибка"
        finally:
            with self._lock:
                entry.state = state

    def stop(self, name, version):
        if not isinstance(name, str) or not isinstance(version, str):
            raise ValueError("Некорректная подписка")
        with self._lock:
            entry = self._entries.get((name, version))
            if entry is None:
                raise ValueError("Подписка не найдена")
            if entry.thread and entry.thread.is_alive():
                if entry.state == "запущена":
                    entry.state = "останавливается"
                entry.stop.set()

    def skip_review(self, name, version, key):
        """Пропустить только событие, на котором остановилась эта подписка."""
        if not isinstance(name, str) or not isinstance(version, str) or not isinstance(key, str):
            raise ValueError("Некорректная подписка")
        with self._lock:
            entry = self._entries.get((name, version))
            if not entry or entry.state != "требуется проверка" or not entry.review_key or entry.review_key != key:
                raise ValueError("Событие не ожидает проверки")
            if not активность_панели.begin():
                raise ValueError("Панель завершает работу")
            try:
                self._factory().skip_event(name, version, key)
                entry.review_key = None
                entry.state = "событие пропущено"
            finally:
                активность_панели.finish()

    def close(self, timeout=35):
        with self._lock:
            self._closed = True
            threads = []
            for entry in self._entries.values():
                entry.stop.set()
                if entry.thread and entry.thread.is_alive():
                    if entry.state == "запущена":
                        entry.state = "останавливается"
                    threads.append(entry.thread)
        deadline = time.monotonic() + timeout
        for thread in threads:
            if thread is not current_thread():
                thread.join(max(0, deadline - time.monotonic()))
