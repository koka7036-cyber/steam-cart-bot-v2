"""Подтверждённые операции для одного локального экземпляра ASF."""

from __future__ import annotations

import logging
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

    def __call__(self, request: dict[str, str]) -> dict[str, str]:
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Уже выполняется операция ASF.")
        try:
            if set(request) == {"действие"}:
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
            if self._pending is None or not secrets.compare_digest(
                request["подтверждение"], self._pending[0],
            ):
                raise ValueError("Требуется новое подтверждение операции ASF.")
            _, confirmation = self._pending
            self._pending = None
            result = self._lifecycle.execute(confirmation, authorized=True)
            return {"состояние": "запущен" if result.process is not None else "остановлен"}
        finally:
            self._lock.release()
