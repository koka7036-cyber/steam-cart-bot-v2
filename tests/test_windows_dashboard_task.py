"""Проверки фоновой панели без регистрации задач Windows."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from dashboard_service import запустить_панель

ROOT = Path(__file__).resolve().parents[1]


def test_service_passes_only_local_headless_arguments(tmp_path, capsys):
    original = sys.argv
    seen = []

    def fake():
        seen.extend(sys.argv)
        print("synthetic secret")
        return 0

    logs = tmp_path / "logs"
    assert запустить_панель(tmp_path / "data", tmp_path / "token", 8765, logs, запуск=fake) == 0
    assert sys.argv is original
    assert seen == ["run_dashboard.py", "--local", "--data-dir", str(tmp_path / "data"),
                    "--token-file", str(tmp_path / "token"), "--port", "8765",
                    "--require-port", "--no-browser"]
    assert "synthetic secret" not in (logs / "dashboard.log").read_text(encoding="utf-8")
    assert capsys.readouterr().out == ""


def test_service_fails_without_exposing_exception(tmp_path):
    def fail():
        raise ValueError("synthetic secret")
    logs = tmp_path / "logs"
    assert запустить_панель(tmp_path, tmp_path / "token", 8765, logs, запуск=fail) == 1
    text = (logs / "dashboard.log").read_text(encoding="utf-8")
    assert "ValueError" in text and "synthetic secret" not in text
    assert запустить_панель(tmp_path, tmp_path / "token", 0, logs, запуск=fail) == 2


def test_service_starts_real_local_dashboard_with_synthetic_data(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    token = tmp_path / "token.txt"
    token.write_text("a" * 40, encoding="ascii")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = ("from pathlib import Path; import sys, threading, _thread; "
               "from dashboard_service import запустить_панель; "
               "threading.Thread(target=lambda: (sys.stdin.buffer.readline(), _thread.interrupt_main()), daemon=True).start(); "
               "sys.exit(запустить_панель(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]),Path(sys.argv[4])))")
    process = subprocess.Popen([sys.executable, "-c", command, str(data), str(token), str(port), str(tmp_path / "logs")],
                               cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while True:
            if process.poll() is not None:
                pytest.fail(f"Панель завершилась с кодом {process.returncode}")
            try:
                with urlopen(f"http://127.0.0.1:{port}/", timeout=1) as response:
                    assert response.status == 200
                    from services.dashboard_systemd_notify import _health_ok
                    assert _health_ok(port, 2)
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    pytest.fail("Панель не ответила на локальном порту")
                time.sleep(0.1)
        assert (tmp_path / "logs" / "dashboard.log").is_file()
    finally:
        try:
            process.communicate(input=b"\n", timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("pwsh"), reason="Нужен PowerShell 7 на Windows")
def test_windows_task_is_headless_and_does_not_register(tmp_path):
    project = tmp_path / "project with spaces"
    project.mkdir()
    for name in ("dashboard_service.py", "run_dashboard.py"):
        (project / name).touch()
    data = tmp_path / "store data"
    data.mkdir()
    token = tmp_path / "token.txt"
    token.write_text("synthetic", encoding="ascii")
    python = Path(sys.executable).with_name("pythonw.exe")
    if not python.is_file():
        pytest.skip("pythonw.exe недоступен")
    env = {**os.environ, "TASK_SCRIPT": str(ROOT / "scripts/new_windows_dashboard_task.ps1"),
           "TASK_PROJECT": str(project), "TASK_DATA": str(data), "TASK_TOKEN": str(token),
           "TASK_PYTHON": str(python)}
    command = ("$ErrorActionPreference='Stop'; $task = & $env:TASK_SCRIPT -PythonPath $env:TASK_PYTHON "
               "-DataDirectory $env:TASK_DATA -TokenFile $env:TASK_TOKEN -ProjectDirectory $env:TASK_PROJECT; "
               "@{ exe=$task.Actions[0].Execute; args=$task.Actions[0].Arguments; "
               "instances=[string]$task.Settings.MultipleInstances; user=$task.Principal.UserId; "
               "restart=$task.Settings.RestartCount } | ConvertTo-Json -Compress")
    result = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-Command", command],
                            env=env, capture_output=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    task = json.loads(result.stdout)
    assert Path(task["exe"]) == python
    assert str(project / "dashboard_service.py") in task["args"]
    assert str(data) in task["args"] and str(token) in task["args"]
    assert "--local" not in task["args"]  # Режим фиксирован в обёртке.
    assert "bot.py" not in task["args"] and "asf" not in task["args"].lower()
    assert task["instances"] == "IgnoreNew" and task["restart"] == 3 and task["user"]

def test_service_log_rotates_and_rejects_linked_files(tmp_path):
    from dashboard_service import _журнал
    logs = tmp_path / "logs"
    logger = _журнал(logs)
    try:
        logger.info("x" * (1024 * 1024))
        logger.info("следующая запись")
    finally:
        for handler in logger.handlers:
            handler.close()
    assert (logs / "dashboard.log.1").is_file()
    target = tmp_path / "other"
    target.write_text("unchanged", encoding="utf-8")
    (logs / "dashboard.log.2").unlink(missing_ok=True)
    try:
        os.link(target, logs / "dashboard.log.2")
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны")
    with pytest.raises(ValueError):
        _журнал(logs)
    assert target.read_text(encoding="utf-8") == "unchanged"

def test_watchdog_waits_for_active_operations_and_resets_after_recovery():
    import logging
    from dashboard_service import _следить_за_панелью
    from services.dashboard_activity import DashboardActivityGate

    activity = DashboardActivityGate()
    assert activity.begin()
    checks = iter([False, False, True, False, False, False])
    count, exits, waits = [], [], []

    class Stop:
        def is_set(self):
            return False
        def wait(self, seconds):
            waits.append(seconds)
            if len(waits) == 8:
                assert not activity.begin()
                activity.finish()
            return False

    def check(port, timeout):
        count.append(port)
        return next(checks)

    _следить_за_панелью(8765, Stop(), logging.getLogger("test-watchdog"),
                       check=check, exit_process=exits.append, activity=activity)
    assert len(count) == 6 and exits == [3]
    assert not activity.begin()


def test_activity_gate_never_drains_during_work():
    from services.dashboard_activity import DashboardActivityGate
    activity = DashboardActivityGate()
    assert activity.begin() and activity.begin()
    assert not activity.try_drain()
    activity.finish()
    assert not activity.try_drain()
    activity.finish()
    assert activity.try_drain()
    assert not activity.begin()
    with pytest.raises(RuntimeError):
        activity.finish()

def test_watchdog_waits_for_ready_before_probing():
    import logging
    from threading import Event, Thread
    from dashboard_service import _следить_за_панелью
    from services.dashboard_activity import DashboardActivityGate
    ready, stop, probed = Event(), Event(), Event()
    exits = []
    worker = Thread(target=_следить_за_панелью, args=(8765, stop, logging.getLogger("test")),
                    kwargs={"ready": ready, "startup": 0, "interval": .01,
                            "check": lambda *_: probed.set() or False,
                            "exit_process": exits.append, "activity": DashboardActivityGate()})
    worker.start()
    try:
        assert not probed.wait(.1)
        ready.set()
        worker.join(3)
        assert not worker.is_alive() and exits == [3]
    finally:
        stop.set()
        worker.join(3)


def test_normal_drain_waits_for_active_work():
    from threading import Event, Thread
    from services.dashboard_activity import DashboardActivityGate
    gate = DashboardActivityGate()
    assert gate.begin()
    done = Event()
    worker = Thread(target=lambda: (gate.drain(), done.set()))
    worker.start()
    try:
        assert not done.wait(.1)
        assert not gate.begin()
    finally:
        gate.finish()
        worker.join(3)
    assert done.is_set()


def test_idle_http_client_cannot_hold_drain_forever(monkeypatch):
    from threading import Event, Thread
    import web_dashboard
    from dashboard_demo import создать_демо_сервер
    from services.dashboard_activity import DashboardActivityGate
    gate = DashboardActivityGate()
    entered = Event()
    begin = gate.begin
    def track_begin():
        result = begin()
        entered.set()
        return result
    monkeypatch.setattr(gate, "begin", track_begin)
    monkeypatch.setattr(web_dashboard, "активность_панели", gate)
    monkeypatch.setattr(web_dashboard, "_HTTP_REQUEST_TIMEOUT", .1)
    server = создать_демо_сервер(порт=0)
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=3):
            assert entered.wait(3)
            deadline = time.monotonic() + 3
            while not gate.try_drain():
                assert time.monotonic() < deadline
                time.sleep(.02)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(3)

def test_watchdog_does_not_exit_after_shutdown_requested():
    import logging
    from threading import Event
    from dashboard_service import _следить_за_панелью
    from services.dashboard_activity import DashboardActivityGate
    stop = Event()
    exits = []
    def check(*args):
        stop.set()
        return False
    _следить_за_панелью(8765, stop, logging.getLogger("test"), startup=0, interval=0,
                       check=check, exit_process=exits.append, activity=DashboardActivityGate())
    assert exits == []


def test_slow_http_client_has_absolute_read_deadline(monkeypatch):
    from threading import Event, Thread
    import web_dashboard
    from dashboard_demo import создать_демо_сервер
    from services.dashboard_activity import DashboardActivityGate
    gate = DashboardActivityGate()
    entered = Event()
    begin = gate.begin
    def track_begin():
        result = begin()
        entered.set()
        return result
    monkeypatch.setattr(gate, "begin", track_begin)
    monkeypatch.setattr(web_dashboard, "активность_панели", gate)
    monkeypatch.setattr(web_dashboard, "_HTTP_REQUEST_TIMEOUT", .2)
    server = создать_демо_сервер(порт=0)
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        with socket.create_connection(("127.0.0.1", server.server_port), timeout=1) as client:
            client.sendall(b"G")
            assert entered.wait(3)
            deadline = time.monotonic() + 1
            while not gate.try_drain():
                assert time.monotonic() < deadline
                try:
                    client.sendall(b"E")
                except OSError:
                    pass
                time.sleep(.02)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(3)
