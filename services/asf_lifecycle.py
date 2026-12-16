"""Подтверждённые операции для одного локального экземпляра ASF."""

from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from threading import Lock
from typing import Literal, Protocol


_LOG = logging.getLogger("steam_cart_manager.desktop.asf")
_CONFIRMATION_SECONDS = 60
AsfAction = Literal["start", "stop", "restart"]
_ACTION_LABELS = {"start": "запуск", "stop": "остановка", "restart": "перезапуск"}


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    created_at: int


@dataclass(frozen=True)
class AsfSnapshot:
    binary_id: str
    process: ProcessIdentity | None


@dataclass(frozen=True)
class AsfConfirmation:
    action: AsfAction
    snapshot: AsfSnapshot
    expires_at: float


class AsfProcessHost(Protocol):
    """Адаптер закреплён за явным экземпляром. Неизвестное состояние вызывает исключение."""

    def inspect(self) -> AsfSnapshot: ...

    def start(self, binary_id: str) -> None: ...

    def stop(self, expected: ProcessIdentity) -> None: ...


class AsfLifecycle:
    def __init__(
        self,
        host: AsfProcessHost,
        maintenance: Callable[[], AbstractContextManager[bool | None]],
    ) -> None:
        self._host = host
        self._maintenance = maintenance
        self._operation = Lock()
        self._confirmation: AsfConfirmation | None = None

    def preview(self, action: AsfAction) -> AsfConfirmation:
        if action not in _ACTION_LABELS:
            raise ValueError("Неизвестная операция ASF.")
        if not self._operation.acquire(blocking=False):
            raise RuntimeError("Уже выполняется операция ASF.")
        try:
            snapshot = self._host.inspect()
            if (action == "start") == (snapshot.process is not None):
                raise RuntimeError("Операция недоступна для текущего состояния ASF.")
            confirmation = AsfConfirmation(action, snapshot, time.monotonic() + _CONFIRMATION_SECONDS)
            self._confirmation = confirmation
            return confirmation
        finally:
            self._operation.release()

    def execute(self, confirmation: AsfConfirmation, *, authorized: bool) -> AsfSnapshot:
        if authorized is not True:
            raise PermissionError("Недостаточно прав для управления ASF.")
        if not self._operation.acquire(blocking=False):
            raise RuntimeError("Уже выполняется операция ASF.")
        try:
            if confirmation is not self._confirmation or time.monotonic() >= confirmation.expires_at:
                raise RuntimeError("Требуется новое подтверждение операции ASF.")
            self._confirmation = None
            label = _ACTION_LABELS[confirmation.action]
            try:
                with self._maintenance() as idle:
                    if idle is not True:
                        raise RuntimeError("Не подтверждено отсутствие критических операций.")
                    result = self._apply(confirmation)
            except Exception:
                _LOG.warning("Операция ASF «%s»: не завершена", label)
                raise
            _LOG.info("Операция ASF «%s»: завершена", label)
            return result
        finally:
            self._operation.release()

    def _apply(self, confirmation: AsfConfirmation) -> AsfSnapshot:
        expected = confirmation.snapshot
        current = self._host.inspect()
        if current != expected:
            raise RuntimeError("Состояние экземпляра ASF изменилось.")
        if confirmation.action in {"stop", "restart"}:
            assert current.process is not None
            self._host.stop(current.process)
            current = self._host.inspect()
            if current.process is not None:
                raise RuntimeError("Остановка ASF не подтверждена.")
        if confirmation.action in {"start", "restart"}:
            if current.binary_id != expected.binary_id:
                raise RuntimeError("Исполняемый файл ASF изменился.")
            self._host.start(expected.binary_id)
            current = self._host.inspect()
            if current.process is None or current.binary_id != expected.binary_id:
                raise RuntimeError("Запуск ожидаемого экземпляра ASF не подтверждён.")
        return current


class AsfControlSession:
    """Хранит одно подтверждение между запросами панели."""

    def __init__(self, lifecycle: AsfLifecycle, display_name: str) -> None:
        self._lifecycle = lifecycle
        self._display_name = display_name
        self._lock = Lock()
        self._pending: tuple[str, AsfConfirmation] | None = None

    def список_экземпляров(self) -> tuple[dict[str, str], ...]:
        return ({"ид": "default", "название": self._display_name},)

    def __call__(self, request: dict[str, str]) -> dict[str, str]:
        if not isinstance(request, dict):
            raise ValueError("Некорректный запрос управления ASF.")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Уже выполняется операция ASF.")
        try:
            if "экземпляр" in request:
                if request["экземпляр"] != "default":
                    raise ValueError("Экземпляр ASF не зарегистрирован.")
                request = {key: value for key, value in request.items() if key != "экземпляр"}
            if set(request) == {"действие"}:
                if not isinstance(request["действие"], str) or request["действие"] not in _ACTION_LABELS:
                    raise ValueError("Неизвестная операция ASF.")
                self._pending = None
                confirmation = self._lifecycle.preview(request["действие"])
                token = secrets.token_urlsafe(24)
                self._pending = (token, confirmation)
                return {
                    "подтверждение": token,
                    "экземпляр": self._display_name,
                    "действие": _ACTION_LABELS[confirmation.action],
                }
            if set(request) != {"подтверждение"}:
                raise ValueError("Некорректный запрос управления ASF.")
            if not isinstance(request["подтверждение"], str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{32}", request["подтверждение"], re.ASCII,
            ):
                raise ValueError("Некорректное подтверждение операции ASF.")
            if self._pending is None or not secrets.compare_digest(
                request["подтверждение"], self._pending[0],
            ):
                raise ValueError("Требуется новое подтверждение операции ASF.")
            _, confirmation = self._pending
            self._pending = None
            result = self._lifecycle.execute(confirmation, authorized=True)
            running = result.process is not None
            return {
                "состояние": "запущен" if running else "остановлен",
                "готовность": "не проверена",
            }
        finally:
            self._lock.release()


class AsfControlRegistry:
    """Разделяет процессные сессии и одноразовые подтверждения по экземплярам ASF."""

    _ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z", re.ASCII)

    def __init__(self, instances: tuple[tuple[str, str, AsfControlSession], ...] | list[tuple[str, str, AsfControlSession]]) -> None:
        if not isinstance(instances, (tuple, list)) or not 1 <= len(instances) <= 16:
            raise ValueError("Нужно зарегистрировать от 1 до 16 экземпляров ASF.")
        registered: dict[str, tuple[str, AsfControlSession]] = {}
        names: set[str] = set()
        for item in instances:
            if not isinstance(item, (tuple, list)) or len(item) != 3:
                raise ValueError("Некорректная запись экземпляра ASF.")
            instance_id, display_name, session = item
            if not isinstance(instance_id, str) or not self._ID.fullmatch(instance_id):
                raise ValueError("Некорректный идентификатор экземпляра ASF.")
            if instance_id in registered:
                raise ValueError("Идентификатор экземпляра ASF повторяется.")
            if (
                not isinstance(display_name, str)
                or not display_name.strip()
                or len(display_name) > 80
                or any(ord(char) < 32 or ord(char) == 127 for char in display_name)
            ):
                raise ValueError("Некорректное название экземпляра ASF.")
            if display_name.casefold() in names:
                raise ValueError("Название экземпляра ASF повторяется.")
            if not isinstance(session, AsfControlSession):
                raise ValueError("Для экземпляра ASF нужна отдельная сессия управления.")
            names.add(display_name.casefold())
            registered[instance_id] = (display_name.strip(), session)
        self._instances = registered

    def список_экземпляров(self) -> tuple[dict[str, str], ...]:
        return tuple(
            {"ид": instance_id, "название": display_name}
            for instance_id, (display_name, _session) in self._instances.items()
        )

    def __call__(self, request: dict[str, str]) -> dict[str, str]:
        if not isinstance(request, dict) or set(request) not in (
            {"экземпляр", "действие"}, {"экземпляр", "подтверждение"},
        ):
            raise ValueError("Некорректный запрос управления экземпляром ASF.")
        instance_id = request.get("экземпляр")
        if not isinstance(instance_id, str) or instance_id not in self._instances:
            raise ValueError("Экземпляр ASF не зарегистрирован.")
        _display_name, session = self._instances[instance_id]
        operation = "действие" if "действие" in request else "подтверждение"
        value = request[operation]
        if operation == "действие":
            if not isinstance(value, str) or value not in _ACTION_LABELS:
                raise ValueError("Неизвестная операция ASF.")
        elif not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}", value, re.ASCII):
            raise ValueError("Некорректное подтверждение операции ASF.")
        return session({operation: request[operation]})
