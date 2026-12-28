"""Учёт запросов и фоновых операций для безопасной остановки панели."""
from threading import Condition


class DashboardActivityGate:
    def __init__(self):
        self._lock = Condition()
        self._active = 0
        self._draining = False

    def begin(self) -> bool:
        with self._lock:
            if self._draining:
                return False
            self._active += 1
            return True

    def finish(self) -> None:
        with self._lock:
            if self._active <= 0:
                raise RuntimeError("Нарушен учёт операций панели")
            self._active -= 1
            if not self._active:
                self._lock.notify_all()

    def begin_drain(self) -> None:
        """Запретить новые операции, сохранив выполнение текущих."""
        with self._lock:
            self._draining = True

    def drain(self) -> None:
        """Запретить новые операции и дождаться завершения текущих."""
        with self._lock:
            self._draining = True
            self._lock.wait_for(lambda: self._active == 0)

    def try_drain(self) -> bool:
        """Запретить новые операции, только если все текущие завершены."""
        with self._lock:
            if self._active:
                return False
            self._draining = True
            return True


активность_панели = DashboardActivityGate()
