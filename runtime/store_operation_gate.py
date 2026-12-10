"""Coordinate store operations and snapshots within one process."""
from contextlib import contextmanager
from threading import Condition, local


class StoreOperationGate:
    """Share one instance across the top-level writers covered by a snapshot."""

    def __init__(self) -> None:
        self._changed = Condition()
        self._active = 0
        self._paused = False
        self._operation = local()

    @contextmanager
    def operation(self):
        if getattr(self._operation, "active", False):
            yield
            return
        with self._changed:
            self._changed.wait_for(lambda: not self._paused)
            self._active += 1
            self._operation.active = True
        try:
            yield
        finally:
            with self._changed:
                self._operation.active = False
                self._active -= 1
                if self._active == 0:
                    self._changed.notify_all()

    @contextmanager
    def pause(self, *, timeout: float):
        """Stop admitting operations and wait for active writers to finish."""
        with self._changed:
            if self._paused:
                raise RuntimeError("Уже выполняется снимок магазина")
            self._paused = True
        try:
            with self._changed:
                if not self._changed.wait_for(lambda: self._active == 0, timeout=timeout):
                    raise TimeoutError("Операции магазина не завершились до тайм-аута снимка")
            yield
        finally:
            with self._changed:
                self._paused = False
                self._changed.notify_all()
