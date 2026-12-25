"""Уведомления systemd для автономной панели, без доступа к данным магазина."""
from __future__ import annotations

import http.client
import os
import socket
import threading
from collections.abc import Mapping


def _notify(address: str, message: bytes) -> bool:
    """Отправить короткое сообщение в локальный сокет systemd."""
    destination = "\0" + address[1:] if address.startswith("@") else address
    if not (address.startswith("/") or address.startswith("@") and len(address) > 1):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.settimeout(0.5)
            client.sendto(message, destination)
        return True
    except (OSError, AttributeError, ValueError):
        return False


def _health_ok(port: int, timeout: float) -> bool:
    """Проверить отказ в доступе до чтения данных, без токена и прокси."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/api/settings")
        response = connection.getresponse()
        return response.status == 401 and len(response.read(4097)) <= 4096
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        connection.close()


class DashboardSystemdNotifier:
    """Жизненный цикл уведомлений одного уже привязанного HTTP-сервера."""

    def __init__(self, address: str, port: int, watchdog_seconds: float | None):
        self._address = address
        self._port = port
        self._seconds = watchdog_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @classmethod
    def start(cls, port: int, environment: Mapping[str, str] | None = None):
        env = os.environ if environment is None else environment
        address = env.get("NOTIFY_SOCKET", "")
        if not address:
            return None
        seconds = None
        raw = env.get("WATCHDOG_USEC", "")
        pid = env.get("WATCHDOG_PID", "")
        if raw and (not pid or pid == str(os.getpid())):
            if not raw.isascii() or not raw.isdigit() or len(raw) > 20 or int(raw) < 1_000_000:
                raise RuntimeError("Некорректный интервал watchdog systemd.")
            seconds = int(raw) / 1_000_000
        if not _notify(address, b"READY=1"):
            raise RuntimeError("Не удалось уведомить systemd о готовности панели.")
        notifier = cls(address, port, seconds)
        if seconds is not None:
            notifier._thread = threading.Thread(target=notifier._run, name="dashboard-systemd-watchdog", daemon=True)
            notifier._thread.start()
        return notifier

    def _run(self) -> None:
        assert self._seconds is not None
        interval = min(self._seconds / 2, 60.0)
        timeout = min(self._seconds / 4, 2.0)
        while not self._stop.wait(interval):
            if _health_ok(self._port, timeout) and not self._stop.is_set():
                _notify(self._address, b"WATCHDOG=1")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
