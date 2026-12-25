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


def test_asf_management_config_requires_local_mode(monkeypatch):
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--asf-instances", "asf.json"])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2


def test_local_dashboard_loads_asf_registry_only_when_explicitly_configured(monkeypatch, tmp_path, capsys):
    server = _FakeServer()
    config = tmp_path / "asf-instances.json"
    registry = object()
    loaded = []
    created = []

    def load_registry(path, *, project_dir, data_dir):
        loaded.append((path, project_dir, data_dir))
        return registry

    def create_server(data_dir, *, порт, управление_процессом_asf=None):
        created.append((data_dir, порт, управление_процессом_asf))
        return server, "local-token-123456789012345678901234"

    monkeypatch.setattr(run_dashboard, "загрузить_реестр_экземпляров_asf", load_registry)
    monkeypatch.setattr(run_dashboard, "создать_локальный_сервер", create_server)
    monkeypatch.setattr(run_dashboard.webbrowser, "open", lambda _url: None)
    monkeypatch.setattr("sys.argv", [
        "run_dashboard.py", "--local", "--data-dir", str(tmp_path),
        "--asf-instances", str(config), "--port", "0",
    ])

    assert run_dashboard.main() == 0
    assert loaded == [(config, Path(run_dashboard.__file__).resolve().parent, str(tmp_path))]
    assert created == [(Path(tmp_path), 0, registry)]
    assert "отдельного подтверждения" in capsys.readouterr().out
    assert server.closed


def test_app_window_keeps_server_until_edge_window_closes(monkeypatch, tmp_path, capsys):
    server = _FakeServer()
    opened = []
    processes = []
    profile_paths = []
    windows = iter([{101}, {101, 202}])
    window_lifecycle = iter([True] * 12 + [True, False])

    monkeypatch.setattr(run_dashboard, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(run_dashboard, "_найти_edge", lambda: r"C:\Edge\msedge.exe", raising=False)
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path, raising=False)
    monkeypatch.setattr(run_dashboard, "_список_окон_edge", lambda _edge: next(windows, {101, 202}), raising=False)
    monkeypatch.setattr(run_dashboard, "_окно_edge_существует", lambda _hwnd: next(window_lifecycle, False), raising=False)
    maximized = []
    monkeypatch.setattr(run_dashboard, "_развернуть_окно_edge", lambda hwnd: maximized.append(hwnd) or True)
    monkeypatch.setattr(run_dashboard.time, "sleep", lambda _seconds: None)

    def запуск_edge(args, **kwargs):
        процессы = (args, kwargs)
        processes.append(процессы)
        путь_профиля = next(arg.split("=", 1)[1] for arg in args if arg.startswith("--user-data-dir="))
        profile_paths.append(путь_профиля)
        assert Path(путь_профиля).is_dir()
        return object()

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
    assert len(arguments) == 5
    assert maximized == [202] * 12
    assert options == {"close_fds": True}
    assert profile_paths and not Path(profile_paths[0]).exists()
    assert opened == []
    assert "окне Edge" in output
    assert server.requests == 14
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


def test_edge_profile_cleanup_is_limited_to_generated_project_child(monkeypatch, tmp_path):
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path)
    profile = tmp_path / "steam-cart-dashboard-test"
    profile.mkdir()
    (profile / "profile.txt").write_text("temporary", encoding="utf-8")

    assert run_dashboard._удалить_профиль_edge(profile)
    assert not profile.exists()

    outside = tmp_path.parent / "outside-profile"
    outside.mkdir()
    with pytest.raises(ValueError, match="вне временного каталога проекта"):
        run_dashboard._удалить_профиль_edge(outside)
    assert outside.exists()


@pytest.mark.skipif(run_dashboard.os.name != "nt", reason="Проверяется Windows API управления окнами")
def test_edge_dashboard_window_is_maximized_and_state_is_confirmed(monkeypatch):
    calls = []

    class _FakeFunction:
        def __init__(self, result):
            self.result = result
            self.argtypes = None
            self.restype = None

        def __call__(self, hwnd, *args):
            calls.append((hwnd, *args))
            return self.result

    class _FakeUser32:
        ShowWindowAsync = _FakeFunction(True)
        IsZoomed = _FakeFunction(True)

    monkeypatch.setattr(run_dashboard.ctypes, "WinDLL", lambda *_args, **_kwargs: _FakeUser32())
    assert run_dashboard._развернуть_окно_edge(202) is True
    assert len(calls) == 2
    assert calls[0][0].value == 202
    assert calls[0][1] == 3
    assert calls[1][0].value == 202


def test_edge_profile_cleanup_retries_transient_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path)
    profile = tmp_path / "steam-cart-dashboard-test"
    profile.mkdir()
    (profile / "profile.txt").write_text("temporary", encoding="utf-8")
    удалить_каталог = run_dashboard.shutil.rmtree
    попытки = 0

    def удалить_с_гонкой(путь):
        nonlocal попытки
        попытки += 1
        if попытки == 1:
            raise FileNotFoundError(2, "файл уже удалён", str(Path(путь) / "lockfile"))
        удалить_каталог(путь)

    monkeypatch.setattr(run_dashboard.shutil, "rmtree", удалить_с_гонкой)

    assert run_dashboard._удалить_профиль_edge(profile)
    assert попытки == 2
    assert not profile.exists()


def test_edge_profile_cleanup_retries_transient_windows_file_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path)
    profile = tmp_path / "steam-cart-dashboard-locked"
    profile.mkdir()
    (profile / "profile.txt").write_text("temporary", encoding="utf-8")
    удалить_каталог = run_dashboard.shutil.rmtree
    паузы = []
    попытки = 0

    def удалить_после_снятия_блокировки(путь):
        nonlocal попытки
        попытки += 1
        if попытки <= 9:
            raise PermissionError(13, "файл временно занят", str(Path(путь) / "SingletonLock"))
        удалить_каталог(путь)

    monkeypatch.setattr(run_dashboard.shutil, "rmtree", удалить_после_снятия_блокировки)
    monkeypatch.setattr(run_dashboard.time, "sleep", паузы.append)

    assert run_dashboard._удалить_профиль_edge(profile)
    assert попытки == 10
    assert паузы == [run_dashboard._ПАУЗА_ОЧИСТКИ_ПРОФИЛЯ_EDGE] * 9
    assert not profile.exists()


def test_edge_profile_cleanup_leaves_profile_when_lock_outlives_retry_window(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path)
    profile = tmp_path / "steam-cart-dashboard-still-locked"
    profile.mkdir()
    attempts = []

    def удалить_занятый_профиль(path):
        attempts.append(path)
        raise PermissionError(13, "файл временно занят", str(Path(path) / "SingletonLock"))

    pauses = []
    monkeypatch.setattr(run_dashboard.shutil, "rmtree", удалить_занятый_профиль)
    monkeypatch.setattr(run_dashboard.time, "sleep", pauses.append)

    assert not run_dashboard._удалить_профиль_edge(profile)
    assert len(attempts) == run_dashboard._ПОПЫТКИ_ОЧИСТКИ_ПРОФИЛЯ_EDGE
    assert len(pauses) == run_dashboard._ПОПЫТКИ_ОЧИСТКИ_ПРОФИЛЯ_EDGE - 1
    assert profile.is_dir()
    assert str(profile) in capsys.readouterr().out


def test_app_window_keeps_profile_when_edge_window_cannot_be_detected(monkeypatch, tmp_path, capsys):
    server = _FakeServer()
    opened = []
    profile_paths = []
    clock = iter([0.0, 1.0, 16.0])

    monkeypatch.setattr(run_dashboard, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(run_dashboard, "_найти_edge", lambda: r"C:\Edge\msedge.exe", raising=False)
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path, raising=False)
    monkeypatch.setattr(run_dashboard, "_список_окон_edge", lambda _edge: {101}, raising=False)
    monkeypatch.setattr(run_dashboard.time, "monotonic", lambda: next(clock))

    def запуск_edge(arguments, **_kwargs):
        profile_paths.append(next(arg.split("=", 1)[1] for arg in arguments if arg.startswith("--user-data-dir=")))
        return object()

    monkeypatch.setattr(run_dashboard.subprocess, "Popen", запуск_edge)
    monkeypatch.setattr(run_dashboard.webbrowser, "open", opened.append)
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--app-window", "--port", "0"])

    assert run_dashboard.main() == 0
    output = capsys.readouterr().out
    assert "Не удалось определить окно Edge" in output
    assert len(profile_paths) == 1
    assert Path(profile_paths[0]).is_dir()
    assert opened == ["http://127.0.0.1:54321/"]
    assert server.requests == 1
    assert server.closed


def test_edge_profile_cleanup_retries_transient_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path)
    profile = tmp_path / "steam-cart-dashboard-test"
    profile.mkdir()
    (profile / "profile.txt").write_text("temporary", encoding="utf-8")
    удалить_каталог = run_dashboard.shutil.rmtree
    попытки = 0

    def удалить_с_гонкой(путь):
        nonlocal попытки
        попытки += 1
        if попытки == 1:
            raise FileNotFoundError(2, "файл уже удалён", str(Path(путь) / "lockfile"))
        удалить_каталог(путь)

    monkeypatch.setattr(run_dashboard.shutil, "rmtree", удалить_с_гонкой)

    assert run_dashboard._удалить_профиль_edge(profile)
    assert попытки == 2
    assert not profile.exists()


def test_edge_profile_cleanup_waits_for_windows_profile_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(run_dashboard, "_КАТАЛОГ_ПРОФИЛЕЙ_EDGE", tmp_path)
    monkeypatch.setattr(run_dashboard.time, "sleep", lambda _delay: None)
    profile = tmp_path / "steam-cart-dashboard-test"
    profile.mkdir()
    (profile / "profile.txt").write_text("temporary", encoding="utf-8")
    удалить_каталог = run_dashboard.shutil.rmtree
    попытки = 0

    def удалить_после_снятия_блокировки(путь):
        nonlocal попытки
        попытки += 1
        if попытки < 3:
            raise PermissionError(32, "файл используется другим процессом", str(путь))
        удалить_каталог(путь)

    monkeypatch.setattr(run_dashboard.shutil, "rmtree", удалить_после_снятия_блокировки)

    assert run_dashboard._удалить_профиль_edge(profile)
    assert попытки == 3
    assert not profile.exists()


@pytest.mark.parametrize("mode", ["demo", "local"])
def test_required_default_port_never_falls_back(mode, monkeypatch, tmp_path):
    attempted = []
    def create(*args, порт):
        attempted.append(порт)
        raise OSError(errno.EADDRINUSE, "address already in use")
    monkeypatch.setattr(run_dashboard, "создать_демо_сервер" if mode == "demo" else "создать_локальный_сервер", create)
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--" + mode, "--require-port"])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2 and attempted == [8765]


@pytest.mark.parametrize("port", ["0", "65536", "-1"])
def test_required_port_must_be_explicit_valid_tcp_port(port, monkeypatch):
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--port", port, "--require-port"])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2


def test_headless_dashboard_does_not_open_browser(monkeypatch):
    server = _FakeServer()
    opened = []
    monkeypatch.setattr(run_dashboard, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(run_dashboard.webbrowser, "open", opened.append)
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--no-browser", "--require-port"])
    assert run_dashboard.main() == 0
    assert not opened and server.closed


def test_headless_and_app_window_are_incompatible(monkeypatch):
    monkeypatch.setattr("sys.argv", ["run_dashboard.py", "--demo", "--no-browser", "--app-window"])
    with pytest.raises(SystemExit) as error:
        run_dashboard.main()
    assert error.value.code == 2
