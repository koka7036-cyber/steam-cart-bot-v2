"""Учёт запросов и фоновых операций для безопасной остановки панели."""
from threading import Lock


class DashboardActivityGate:
    def __init__(self):
        self._lock = Lock()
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

    def try_drain(self) -> bool:
        """Запретить новые операции, только если все текущие завершены."""
        with self._lock:
            if self._active:
                return False
            self._draining = True
            return True


активность_панели = DashboardActivityGate()
