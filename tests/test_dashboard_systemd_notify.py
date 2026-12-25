"""Проверки уведомлений systemd без запуска системных служб."""
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import run_dashboard
from services import dashboard_systemd_notify as notify


def test_no_systemd_environment_does_nothing(monkeypatch):
    monkeypatch.setattr(notify, "_notify", lambda *_: pytest.fail("Уведомление запрещено"))
    assert notify.DashboardSystemdNotifier.start(1234, {"WATCHDOG_USEC": "2000000"}) is None


def test_ready_without_watchdog_and_pid_mismatch(monkeypatch):
    messages = []
    monkeypatch.setattr(notify, "_notify", lambda address, data: messages.append((address, data)) or True)
    for env in (
        {"NOTIFY_SOCKET": "/socket"},
        {"NOTIFY_SOCKET": "/socket", "WATCHDOG_USEC": "2000000", "WATCHDOG_PID": str(os.getpid() + 1)},
    ):
        instance = notify.DashboardSystemdNotifier.start(1234, env)
        assert instance._thread is None
        instance.stop()
    assert messages == [("/socket", b"READY=1")] * 2


@pytest.mark.parametrize("value", ["invalid", "0", "999999", "１２３４５６７", "9" * 21])
def test_invalid_watchdog_fails_before_ready(monkeypatch, value):
    monkeypatch.setattr(notify, "_notify", lambda *_: pytest.fail("Уведомление запрещено"))
    with pytest.raises(RuntimeError, match="интервал"):
        notify.DashboardSystemdNotifier.start(1234, {"NOTIFY_SOCKET": "/socket", "WATCHDOG_USEC": value})


def test_ready_failure_is_reported_without_socket_path(monkeypatch):
    monkeypatch.setattr(notify, "_notify", lambda *_: False)
    with pytest.raises(RuntimeError) as error:
        notify.DashboardSystemdNotifier.start(1234, {"NOTIFY_SOCKET": "/private/socket"})
    assert "/private" not in str(error.value)


def test_health_uses_only_local_unauthenticated_request():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"Unauthorized")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert notify._health_ok(server.server_port, 1)
        assert requests == [("/api/settings", None)]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_health_failure_never_pings_and_stop_joins(monkeypatch):
    messages = []
    checked = threading.Event()
    monkeypatch.setattr(notify, "_notify", lambda address, data: messages.append(data) or True)

    def failed_health(*_):
        checked.set()
        return False

    monkeypatch.setattr(notify, "_health_ok", failed_health)
    instance = notify.DashboardSystemdNotifier("/socket", 1234, 0.02)
    instance._thread = threading.Thread(target=instance._run)
    instance._thread.start()
    assert checked.wait(2)
    instance.stop()
    assert not instance._thread.is_alive()
    assert messages == []


def test_successful_health_sends_watchdog_and_stops(monkeypatch):
    ping = threading.Event()
    messages = []

    def send(address, message):
        messages.append(message)
        if message == b"WATCHDOG=1":
            ping.set()
        return True

    monkeypatch.setattr(notify, "_notify", send)
    monkeypatch.setattr(notify, "_health_ok", lambda *_: True)
    instance = notify.DashboardSystemdNotifier.start(
        1234, {"NOTIFY_SOCKET": "/socket", "WATCHDOG_USEC": "1000000"},
    )
    try:
        assert ping.wait(3)
    finally:
        instance.stop()
    assert messages[0] == b"READY=1"
    assert b"WATCHDOG=1" in messages
    assert not instance._thread.is_alive()


@pytest.mark.skipif(os.name != "posix" or not hasattr(socket, "AF_UNIX"), reason="Требуется Unix datagram")
def test_real_unix_socket_notification(tmp_path):
    address = str(tmp_path / "notify.sock")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.bind(address)
        receiver.settimeout(2)
        assert notify._notify(address, b"READY=1")
        assert receiver.recv(128) == b"READY=1"


def test_launcher_stops_notifier_before_closing_server(monkeypatch, tmp_path):
    events = []

    class Server:
        server_port = 1234

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            events.append("close")

    class Notifier:
        def stop(self):
            events.append("stop")

    def start(port):
        events.append(("start", port))
        return Notifier()

    monkeypatch.setattr(run_dashboard.DashboardSystemdNotifier, "start", start)
    monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", lambda *a, **k: (Server(), "token"))
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--local", "--data-dir", str(tmp_path), "--no-browser"])
    assert run_dashboard.main() == 0
    assert events == [("start", 1234), "stop", "close"]


def test_launcher_closes_server_when_notification_fails(monkeypatch, tmp_path, capsys):
    events = []

    class Server:
        server_port = 1234

        def server_close(self):
            events.append("close")

    def failed_start(_):
        raise RuntimeError("Уведомление недоступно")

    monkeypatch.setattr(run_dashboard.DashboardSystemdNotifier, "start", failed_start)
    monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", lambda *a, **k: (Server(), "private-token"))
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--local", "--data-dir", str(tmp_path), "--no-browser"])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2
    assert events == ["close"]
    assert "private-token" not in capsys.readouterr().err

def test_health_on_real_synthetic_dashboard(tmp_path):
    from dashboard_local import создать_локальный_сервер

    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен="a" * 32)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert notify._health_ok(server.server_port, 2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
