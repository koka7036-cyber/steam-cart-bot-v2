import errno
from pathlib import Path

import pytest

import run_dashboard


class _FakeServer:
    server_port = 54321
    timeout = None

    def __init__(self):
        self.closed = False
        self.requests = 0

    def serve_forever(self):
        raise KeyboardInterrupt

    def server_close(self):
        self.closed = True

    def handle_request(self):
        self.requests += 1


@pytest.mark.parametrize("mode", ["demo", "local"])
def test_default_port_conflict_retries_on_ephemeral_port(mode, monkeypatch, tmp_path, capsys):
    server = _FakeServer()
    attempted_ports = []
    opened_urls = []

    def create_server(*args, порт):
        attempted_ports.append(порт)
        if порт == 8765:
            raise OSError(errno.EADDRINUSE, "address already in use")
        assert порт == 0
        return (server, "temporary-token") if mode == "local" else server

    arguments = ["run_dashboard.py", f"--{mode}"]
    if mode == "local":
        arguments.extend(["--data-dir", str(tmp_path)])
        monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", create_server)
    else:
        monkeypatch.setattr(run_dashboard, "создать_демо_сервер", create_server)

    monkeypatch.setattr("sys.argv", arguments)
    monkeypatch.setattr(run_dashboard.webbrowser, "open", opened_urls.append)

    assert run_dashboard.main() == 0
    output = capsys.readouterr().out

    assert attempted_ports == [8765, 0]
    assert opened_urls == ["http://127.0.0.1:54321/"]
    assert "8765" in output
    assert "54321" in output
    assert server.closed


def test_custom_port_conflict_is_not_silently_changed(monkeypatch):
    attempted_ports = []

    def create_server(*args, порт):
        attempted_ports.append(порт)
        raise OSError(errno.EADDRINUSE, "address already in use")

    monkeypatch.setattr(run_dashboard, "создать_демо_сервер", create_server)
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--port", "9123"])

    with pytest.raises(OSError):
        run_dashboard.main()

    assert attempted_ports == [9123]


def test_app_window_opens_edge_in_guest_mode(monkeypatch, capsys):
    server = _FakeServer()
    opened = []
    processes = []
    profile_paths = []

    class _FakeProcess:
        def __init__(self):
            self.poll_count = 0

        def poll(self):
            self.poll_count += 1
            return None if self.poll_count == 1 else 0

    monkeypatch.setattr(run_dashboard, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(run_dashboard, "_найти_edge", lambda: r"C:\Edge\msedge.exe", raising=False)

    def запуск_edge(args, **kwargs):
        процессы = (args, kwargs)
        processes.append(процессы)
        путь_профиля = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--user-data-dir="))
        profile_paths.append(путь_профиля)
        assert Path(путь_профиля).is_dir()
        return _FakeProcess()

    monkeypatch.setattr(run_dashboard.subprocess, "Popen", запуск_edge)
    monkeypatch.setattr(run_dashboard.webbrowser, "open", opened.append)
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--app-window", "--port", "0"])

    assert run_dashboard.main() == 0
    output = capsys.readouterr().out

    assert len(processes) == 1
    arguments, options = processes[0]
    assert arguments[:3] == [r"C:\Edge\msedge.exe", "--app=http://127.0.0.1:54321/", "--guest"]
    assert arguments[3].startswith("--user-data-dir=")
    assert arguments[4] == "--no-first-run"
    assert options == {"close_fds": True}
    assert profile_paths and not Path(profile_paths[0]).exists()
    assert opened == []
    assert "окне Edge" in output
    assert server.requests == 1
    assert server.timeout == 0.25
    assert server.closed


def test_app_window_falls_back_to_default_browser_without_edge(monkeypatch, capsys):
    server = _FakeServer()
    opened = []
    monkeypatch.setattr(run_dashboard, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(run_dashboard, "_найти_edge", lambda: None, raising=False)
    monkeypatch.setattr(run_dashboard.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("Edge не найден"))
    monkeypatch.setattr(run_dashboard.webbrowser, "open", opened.append)
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--app-window", "--port", "0"])

    assert run_dashboard.main() == 0
    assert opened == ["http://127.0.0.1:54321/"]
    assert "обычном браузере" in capsys.readouterr().out
    assert server.closed
