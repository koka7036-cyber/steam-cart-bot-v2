import errno

import pytest

import run_dashboard


class _FakeServer:
    server_port = 54321

    def __init__(self):
        self.closed = False

    def serve_forever(self):
        raise KeyboardInterrupt

    def server_close(self):
        self.closed = True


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
