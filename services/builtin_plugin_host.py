"""Жизненный цикл встроенных доверенных модулей без загрузки внешнего кода.

Фабрики передаёт приложение. Таймаут ограничивает ожидание вызывающей стороны.
Зависший доверенный поток изолируется от повторных вызовов до его завершения.
Это не песочница для недоверенного Python-кода. Для пакетов используется WASM SDK.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
from threading import Event, Lock, Thread
import time
from typing import Protocol

from plugin_registry import НастройкаМодуля, ПОДДЕРЖИВАЕМЫЕ_ПРАВА

API_VERSION = 1
_ID = re.compile(r"[a-z][a-z0-9_]{0,47}\Z", re.ASCII)
_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}\Z", re.ASCII)


@dataclass(frozen=True)
class HealthFailure:
    """Только фиксированные категории. Текст ответа API сюда не передаётся."""
    code: str
    retry_seconds: int = 0

    def message(self):
        messages = {
            "auth": "Доступ отклонён. Проверьте учётные данные и права.",
            "rate_limit": "Достигнут лимит запросов.",
            "network": "Нет ответа сервиса. Проверьте сеть.",
            "response": "Сервис вернул неподтверждённый ответ.",
            "access": "Доступ не подтверждён. Проверьте подключение и права.",
        }
        message = messages.get(self.code, "Связь не подтверждена")
        if self.code == "rate_limit" and type(self.retry_seconds) is int and 1 <= self.retry_seconds <= 3600:
            message += f" Повторите через {self.retry_seconds} сек."
        return message


class BuiltinPlugin(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def health(self) -> bool: ...


@dataclass(frozen=True)
class BuiltinPluginSpec:
    id: str
    name: str
    version: str
    api_version: int
    permissions: tuple[str, ...]
    factory: Callable[[], BuiltinPlugin] = field(repr=False, compare=False)
    settings: tuple[НастройкаМодуля, ...] = ()

    def __post_init__(self):
        if (not isinstance(self.id, str) or not _ID.fullmatch(self.id)
                or not isinstance(self.name, str) or not 1 <= len(self.name) <= 80
                or self.name != self.name.strip() or not self.name.isprintable()
                or not isinstance(self.version, str) or not _VERSION.fullmatch(self.version)
                or type(self.api_version) is not int or self.api_version != API_VERSION
                or not isinstance(self.permissions, tuple)
                or any(not isinstance(p, str) or p not in ПОДДЕРЖИВАЕМЫЕ_ПРАВА for p in self.permissions)
                or len(set(self.permissions)) != len(self.permissions) or not callable(self.factory)
                or not isinstance(self.settings, tuple) or len(self.settings) > 32
                or any(not isinstance(s, НастройкаМодуля) for s in self.settings)
                or len({s.ключ for s in self.settings}) != len(self.settings)):
            raise ValueError("Некорректный контракт встроенного модуля.")


@dataclass
class _Entry:
    spec: BuiltinPluginSpec
    operation: Lock = field(default_factory=Lock)
    guard: Lock = field(default_factory=Lock)
    instance: BuiltinPlugin | None = None
    busy: bool = False
    blocked: bool = False
    state: str = "disabled"
    message: str = "Выключен"


def _settings(spec, values):
    if not isinstance(values, dict):
        raise ValueError("Некорректные настройки модуля.")
    fields = {item.ключ: item for item in spec.settings}
    if set(values) - fields.keys():
        raise ValueError("Неизвестная настройка модуля.")
    result = {}
    for key, item in fields.items():
        value = values.get(key, item.значение_по_умолчанию)
        if item.тип == "bool":
            valid = type(value) is bool
        elif item.тип == "int":
            valid = (type(value) is int and abs(value) <= 1_000_000_000
                     and (item.минимум is None or value >= item.минимум)
                     and (item.максимум is None or value <= item.максимум))
        else:
            valid = isinstance(value, str) and value in item.варианты
        if not valid:
            raise ValueError("Недопустимое значение настройки модуля.")
        result[key] = value
    return result


class BuiltinPluginHost:
    def __init__(self, specs: Iterable[BuiltinPluginSpec], db_path: str | Path, *,
                 allowed_permissions=ПОДДЕРЖИВАЕМЫЕ_ПРАВА, timeout: float = 3.0,
                 default_enabled: bool = False):
        if type(default_enabled) is not bool:
            raise ValueError("Начальное состояние модуля должно быть логическим.")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 30:
            raise ValueError("Некорректный предел времени модуля.")
        allowed = frozenset(allowed_permissions)
        if not allowed <= ПОДДЕРЖИВАЕМЫЕ_ПРАВА:
            raise ValueError("Недопустимые права встроенных модулей.")
        self._entries = {}
        for spec in specs:
            if not isinstance(spec, BuiltinPluginSpec) or spec.id in self._entries:
                raise ValueError("Некорректный или повторяющийся модуль.")
            if not set(spec.permissions) <= allowed:
                raise PermissionError("Модулю не разрешены запрошенные права.")
            self._entries[spec.id] = _Entry(spec)
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._db_lock = Lock()
        self._timeout = float(timeout)
        self._closed = False
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS builtin_plugin_state "
                       "(id TEXT PRIMARY KEY, version TEXT NOT NULL, enabled INTEGER NOT NULL "
                       "CHECK(enabled IN (0,1)), settings TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS builtin_plugin_log "
                       "(id INTEGER PRIMARY KEY AUTOINCREMENT, plugin_id TEXT NOT NULL, "
                       "event TEXT NOT NULL, created REAL NOT NULL)")
            for entry in self._entries.values():
                spec = entry.spec
                db.execute("INSERT OR IGNORE INTO builtin_plugin_state VALUES(?,?,?,?)",
                           (spec.id, spec.version, int(default_enabled), json.dumps(_settings(spec, {}))))

    def _connect(self):
        return sqlite3.connect(self._path, timeout=5)

    def _entry(self, identity):
        if not isinstance(identity, str) or identity not in self._entries:
            raise ValueError("Модуль не найден.")
        return self._entries[identity]

    def _saved(self, identity):
        with self._db_lock, closing(self._connect()) as db:
            row = db.execute("SELECT version,enabled,settings FROM builtin_plugin_state WHERE id=?",
                             (identity,)).fetchone()
        if row is None:
            raise ValueError("Состояние модуля отсутствует.")
        return row[0], bool(row[1]), json.loads(row[2])

    def _save(self, identity, version, enabled, settings):
        with self._db_lock, closing(self._connect()) as db, db:
            db.execute("UPDATE builtin_plugin_state SET version=?,enabled=?,settings=? WHERE id=?",
                       (version, int(enabled), json.dumps(settings, ensure_ascii=False), identity))

    def _audit(self, identity, event):
        # Только фиксированные коды событий. Исключения и настройки в журнал не попадают.
        with self._db_lock, closing(self._connect()) as db, db:
            db.execute("INSERT INTO builtin_plugin_log(plugin_id,event,created) VALUES(?,?,?)",
                       (identity, event, time.time()))
            db.execute("DELETE FROM builtin_plugin_log WHERE plugin_id=? AND id NOT IN "
                       "(SELECT id FROM builtin_plugin_log WHERE plugin_id=? ORDER BY id DESC LIMIT 200)",
                       (identity, identity))

    def logs(self, identity, limit=50):
        self._entry(identity)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Некорректный размер журнала.")
        with self._db_lock, closing(self._connect()) as db:
            rows = db.execute("SELECT event,created FROM builtin_plugin_log WHERE plugin_id=? "
                              "ORDER BY id DESC LIMIT ?", (identity, limit)).fetchall()
        return [{"event": event, "created": created} for event, created in rows]

    def _call(self, entry, function, cleanup=None):
        """Один вызов на модуль. После таймаута новый вызов ждёт его завершения."""
        done, gate = Event(), Lock()
        result = {}
        abandoned = False
        with entry.guard:
            if entry.busy:
                raise RuntimeError("Предыдущий вызов модуля ещё не завершён.")
            entry.busy = True

        def run():
            nonlocal abandoned
            try:
                result["value"] = function()
            except BaseException:
                result["failed"] = True
            with gate:
                if not abandoned:
                    with entry.guard:
                        entry.busy = False
                    done.set()
                    return
            try:
                if cleanup is not None:
                    cleanup()
            except BaseException:
                entry.blocked = True
            finally:
                with entry.guard:
                    entry.busy = False
                done.set()

        try:
            Thread(target=run, name="builtin-plugin-" + entry.spec.id, daemon=True).start()
        except RuntimeError:
            with entry.guard:
                entry.busy = False
            raise
        if not done.wait(self._timeout):
            with gate:
                if not done.is_set():
                    abandoned = True
                    raise TimeoutError("Модуль не ответил вовремя.")
        if result.get("failed"):
            raise RuntimeError("Ошибка модуля.")
        return result.get("value")

    def _start(self, entry, settings):
        def stop_instance():
            instance = entry.instance
            try:
                if instance is not None:
                    instance.stop()
            except BaseException:
                entry.blocked = True
                raise
            finally:
                entry.instance = None

        def start():
            instance = entry.spec.factory()
            if any(not callable(getattr(instance, method, None)) for method in ("start", "stop", "health")):
                raise ValueError("Некорректный модуль.")
            entry.instance = instance
            try:
                configure = getattr(instance, "configure", None)
                if configure is not None:
                    configure(dict(settings))
                elif settings:
                    raise ValueError("Модуль не поддерживает настройки.")
                instance.start()
            except Exception:
                stop_instance()
                raise
        self._call(entry, start, stop_instance)

    def _stop(self, entry):
        def stop():
            instance = entry.instance
            try:
                if instance is not None:
                    instance.stop()
            except BaseException:
                entry.blocked = True
                raise
            finally:
                entry.instance = None
        self._call(entry, stop)

    def set_enabled(self, identity, enabled):
        if type(enabled) is not bool:
            raise ValueError("Состояние модуля должно быть логическим.")
        entry = self._entry(identity)
        with entry.operation:
            if self._closed:
                raise RuntimeError("Менеджер модулей закрыт.")
            version, was_enabled, raw = self._saved(identity)
            if not enabled:
                # Отключение сохраняется даже при ошибке остановки.
                self._save(identity, version, False, raw)
                try:
                    if entry.instance is not None:
                        self._stop(entry)
                    entry.state, entry.message = "disabled", "Выключен"
                    self._audit(identity, "disabled")
                except (RuntimeError, TimeoutError):
                    entry.state, entry.message = "error", "Остановка модуля не подтверждена."
                    self._audit(identity, "stop_failed")
                    raise
            elif entry.blocked:
                raise RuntimeError("Остановка не подтверждена. Перезапустите приложение.")
            elif entry.instance is None:
                settings = _settings(entry.spec, raw)
                try:
                    self._start(entry, settings)
                except (RuntimeError, TimeoutError):
                    entry.state, entry.message = "error", "Запуск модуля не подтверждён."
                    self._audit(identity, "start_failed")
                    raise
                try:
                    self._save(identity, entry.spec.version, True, settings)
                except Exception:
                    self._stop(entry)
                    raise
                entry.state, entry.message = "running", "Запущен, связь не проверена"
                self._audit(identity, "started")
            elif not was_enabled or version != entry.spec.version:
                raise RuntimeError("Сначала остановите модуль для смены версии.")
        return self.status(identity)

    def configure(self, identity, values):
        entry = self._entry(identity)
        with entry.operation:
            if self._closed or entry.instance is not None or entry.busy:
                raise RuntimeError("Для изменения настроек остановите модуль.")
            version, enabled, _ = self._saved(identity)
            settings = _settings(entry.spec, values)
            self._save(identity, version, enabled, settings)
            self._audit(identity, "configured")
        return settings

    def settings(self, identity):
        entry = self._entry(identity)
        return _settings(entry.spec, self._saved(identity)[2])

    def is_enabled(self, identity):
        entry = self._entry(identity)
        version, enabled, _ = self._saved(identity)
        return not self._closed and enabled and version == entry.spec.version

    def is_running(self, identity, *, allow_busy=False):
        entry = self._entry(identity)
        if not self.is_enabled(identity):
            return False
        with entry.guard:
            return (entry.instance is not None and not entry.blocked
                    and (allow_busy or not entry.busy))

    def start_enabled(self):
        """Восстановить только явно включённые модули текущей версии."""
        for identity, entry in self._entries.items():
            version, enabled, _ = self._saved(identity)
            if enabled and version == entry.spec.version:
                try:
                    self.set_enabled(identity, True)
                except (ValueError, RuntimeError, TimeoutError):
                    continue
        return self.status()

    def check(self, identity):
        entry = self._entry(identity)
        with entry.operation:
            if self._closed or entry.instance is None or not self._saved(identity)[1]:
                raise RuntimeError("Сначала включите модуль.")
            try:
                instance = entry.instance

                def stop_after_timeout():
                    try:
                        instance.stop()
                    finally:
                        entry.instance = None

                healthy = self._call(entry, instance.health, stop_after_timeout)
                if type(healthy) is not bool:
                    raise RuntimeError("Некорректный ответ модуля.")
                entry.state = "healthy" if healthy else "error"
                failure = getattr(instance, "health_failure", None)
                entry.message = ("Связь подтверждена" if healthy else
                                 failure.message() if type(failure) is HealthFailure else "Связь не подтверждена")
                self._audit(identity, "healthy" if healthy else "unhealthy")
            except (RuntimeError, TimeoutError):
                entry.state, entry.message = "error", "Проверка модуля не завершена."
                self._audit(identity, "health_failed")
                raise
        return self.status(identity)

    def status(self, identity=None):
        entries = [self._entry(identity)] if identity is not None else self._entries.values()
        result = []
        for entry in entries:
            spec = entry.spec
            version, enabled, _ = self._saved(spec.id)
            state, message = entry.state, entry.message
            if enabled and version != spec.version and entry.instance is None:
                state, message = "update_required", "Версия изменилась. Подтвердите запуск."
            elif enabled and entry.instance is None and state == "disabled":
                state, message = "stopped", "Включён, ещё не запущен"
            result.append({"id": spec.id, "name": spec.name, "version": spec.version,
                           "api_version": spec.api_version, "permissions": list(spec.permissions),
                           "saved_version": version, "enabled": enabled, "state": state,
                           "message": message})
        return result[0] if identity is not None else result

    def close(self):
        self._closed = True
        for entry in self._entries.values():
            with entry.operation:
                if entry.instance is not None:
                    try:
                        self._stop(entry)
                        entry.state, entry.message = "stopped", "Остановлен"
                    except (RuntimeError, TimeoutError):
                        entry.state, entry.message = "error", "Остановка модуля не подтверждена."
