import builtins
import ctypes
import importlib
import importlib.util
import json
import sys
import threading
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def block_native_message_boxes(monkeypatch):
    # Даже прямой вызов MessageBoxW не должен остановить неинтерактивный CI.
    if hasattr(ctypes, "windll"):
        def unexpected_message_box(*_args, **_kwargs):
            pytest.fail("Тест попытался открыть системное окно сообщения")

        monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", unexpected_message_box)


@pytest.fixture
def desktop_app(monkeypatch):
    assert importlib.util.find_spec("desktop_app") is not None, "Windows-приложению нужен отдельный entrypoint"
    app = importlib.import_module("desktop_app")

    def unexpected_startup_error(message):
        pytest.fail(f"Неожиданная ошибка запуска: {message}")

    # Тесты, проверяющие сообщение об ошибке, заменяют этот обработчик своим списком.
    monkeypatch.setattr(app, "_показать_ошибку", unexpected_startup_error)
    return app


class _Событие:
    def __init__(self):
        self.обработчики = []

    def __iadd__(self, обработчик):
        self.обработчики.append(обработчик)
        return self

    def вызвать(self, *аргументы):
        for обработчик in self.обработчики:
            обработчик(*аргументы)


class _Сервер:
    server_port = 43210

    def __init__(self):
        self.timeout = None
        self.остановлен = threading.Event()
        self.закрыт = False
        self.запросов = 0

    def handle_request(self):
        self.запросов += 1
        self.остановлен.wait(0.01)

    def shutdown(self):
        self.остановлен.set()

    def server_close(self):
        self.закрыт = True


class _Окно:
    def __init__(self):
        self.width = 1440
        self.height = 900
        self.events = type("События", (), {"closed": _Событие(), "resized": _Событие(), "loaded": _Событие()})()
        self.js_calls = []
        self.url = None

    def get_current_url(self):
        return self.url

    def evaluate_js(self, code):
        self.js_calls.append(code)


class _Webview:
    def __init__(self):
        self.options = None
        self.window = _Окно()
        self.start_options = None

    def create_window(self, title, url, **options):
        self.options = (title, url, options)
        if self.window.url is None:
            self.window.url = url
        return self.window

    def start(self, **options):
        self.start_options = options
        self.window.events.loaded.вызвать()
        self.window.events.resized.вызвать(1600, 1000)
        self.window.events.closed.вызвать()


def test_window_size_load_accepts_only_bounded_integers(desktop_app, tmp_path):
    state = tmp_path / "window.json"
    state.write_text(json.dumps({"width": 1600, "height": 1000}), encoding="utf-8")
    assert desktop_app._прочитать_размер_окна(state) == (1600, 1000)

    state.write_text(json.dumps({"width": True, "height": 1000}), encoding="utf-8")
    assert desktop_app._прочитать_размер_окна(state) == (1440, 900)
    state.write_text("повреждённые настройки", encoding="utf-8")
    assert desktop_app._прочитать_размер_окна(state) == (1440, 900)


def test_window_size_is_clamped_to_available_screen_area(desktop_app):
    assert desktop_app._ограничить_размер_окна_экраном(1718, 924, (1707, 912)) == (1659, 864)
    assert desktop_app._ограничить_размер_окна_экраном(1200, 800, (1707, 912)) == (1200, 800)


def test_windows_build_script_waits_for_explicit_smoke_exit_code():
    script = Path(__file__).parents[1] / "scripts" / "build_windows_app.ps1"
    source = script.read_text(encoding="utf-8")

    assert "Start-Process `" in source
    assert "-FilePath $executable" in source
    assert "-PassThru" in source
    assert "WaitForExit(60000)" in source
    assert "Stop-Process -Id $smokeCheck.Id" in source
    assert "$smokeCheck.ExitCode -ne 0" in source


def test_playerok_sdk_check_imports_without_starting_services(desktop_app, monkeypatch):
    calls = []

    def load(name):
        calls.append(name)
        if name == "PyPlayerokAPI.account":
            return type("Account", (), {"AccountClient": object})
        if name == "PyPlayerokAPI.models.item":
            return type("Item", (), {"MyItem": object})
        if name == "PlayerokAPI":
            return type("KeySdk", (), {"Account": object})
        return object()

    monkeypatch.setattr(desktop_app.importlib, "import_module", load)
    assert desktop_app.main(["--playerok-sdk-check"]) == 0
    assert calls == ["PyPlayerokAPI.account", "PyPlayerokAPI.models.item", "PyPlayerokAPI.transport", "PlayerokAPI"]
    monkeypatch.setattr(desktop_app.importlib, "import_module", lambda _: (_ for _ in ()).throw(ImportError()))
    assert desktop_app.main(["--playerok-sdk-check"]) == 1


def test_shop_sandbox_check_runs_without_gui(desktop_app, monkeypatch):
    import services.shop_sandbox_scenarios as scenarios

    assert desktop_app.main(["--shop-sandbox-check"]) == 0
    monkeypatch.setattr(scenarios, "выполнить_сценарии_магазина",
                        lambda: (_ for _ in ()).throw(RuntimeError("synthetic")))
    assert desktop_app.main(["--shop-sandbox-check"]) == 1


def test_smoke_check_serves_demo_without_local_runtime_or_gui(desktop_app, monkeypatch):
    original_import = builtins.__import__

    def reject_runtime_import(name, *args, **kwargs):
        if name in {"dashboard_local", "webview"}:
            raise RuntimeError(f"runtime import must be skipped: {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", reject_runtime_import)
    desktop_app = importlib.reload(desktop_app)

    servers = []
    create = desktop_app.создать_демо_сервер

    def record_demo_server(*, порт):
        server = create(порт=порт)
        servers.append(server)
        return server

    monkeypatch.setattr(desktop_app, "создать_демо_сервер", record_demo_server)
    assert desktop_app.main(["--smoke-check", "--local"]) == 0
    assert len(servers) == 1
    assert servers[0].socket.fileno() == -1


def test_smoke_check_fails_if_demo_cannot_start(desktop_app, monkeypatch):
    def fail_demo_server(*, порт):
        raise OSError("synthetic startup failure")

    monkeypatch.setattr(desktop_app, "создать_демо_сервер", fail_demo_server)
    assert desktop_app.main(["--smoke-check"]) == 1


def test_window_size_is_saved_atomically_without_unbounded_values(desktop_app, tmp_path):
    state = tmp_path / "settings" / "window.json"
    desktop_app._сохранить_размер_окна(state, 1600, 1000)
    assert json.loads(state.read_text(encoding="utf-8")) == {"width": 1600, "height": 1000}

    desktop_app._сохранить_размер_окна(state, 1_000_000, 1_000_000)
    assert json.loads(state.read_text(encoding="utf-8")) == {"width": 1600, "height": 1000}
    assert not state.with_suffix(".json.tmp").exists()


def test_demo_app_closes_loopback_server_when_native_window_closes(desktop_app, monkeypatch, tmp_path):
    server = _Сервер()
    view = _Webview()
    monkeypatch.setattr(desktop_app, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(desktop_app, "_путь_данных_приложения", lambda: tmp_path / "appdata")
    monkeypatch.setattr(desktop_app, "_получить_размер_экрана", lambda: (1300, 800))
    monkeypatch.setitem(sys.modules, "webview", view)

    assert desktop_app.main(["--demo"]) == 0

    title, url, options = view.options
    assert title == "Steam Cart Manager 3.0 — демо"
    assert url == "http://127.0.0.1:43210/"
    assert options["width"] == 1252
    assert options["height"] == 752
    assert options["x"] == 0
    assert options["y"] == 0
    assert options["min_size"] == (960, 640)
    assert options["resizable"] is True
    assert options["zoomable"] is True
    assert "js_api" not in options
    assert view.start_options["private_mode"] is False
    assert view.start_options["storage_path"] == str(tmp_path / "appdata" / "webview")
    assert server.timeout == 0.25
    assert server.закрыт
    assert json.loads((tmp_path / "appdata" / "window.json").read_text(encoding="utf-8")) == {
        "width": 1600,
        "height": 1000,
    }


def test_project_window_files_are_separated_and_documented(desktop_app, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    demo = desktop_app._каталог_данных_окна(project, False)
    local = desktop_app._каталог_данных_окна(project, True)
    assert demo == project / "var" / "desktop-runtime" / "demo"
    assert local == project / "var" / "desktop-runtime" / "local"
    notes = project / "var" / "desktop-runtime" / "README.md"
    assert "WebView2" in notes.read_text(encoding="utf-8")
    notes.write_text("Мои заметки", encoding="utf-8")
    assert desktop_app._каталог_данных_окна(project, False) == demo
    assert notes.read_text(encoding="utf-8") == "Мои заметки"


def test_project_window_rejects_missing_or_redirected_directory(desktop_app, tmp_path, monkeypatch):
    with pytest.raises(OSError):
        desktop_app._каталог_данных_окна(tmp_path / "missing", False)
    project = tmp_path / "project"
    project.mkdir()
    original = Path.resolve

    def redirect(path, *args, **kwargs):
        if path == project / "var" / "desktop-runtime":
            return tmp_path / "outside"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirect)
    with pytest.raises(ValueError):
        desktop_app._каталог_данных_окна(project, False)
    assert not (project / "var").exists()


@pytest.mark.parametrize("local", [False, True])
def test_native_window_uses_project_runtime_profile(desktop_app, monkeypatch, tmp_path, local):
    import logging
    from services import windows_update_bridge

    project = tmp_path / "проект с пробелами"
    project.mkdir()
    server = _Сервер()
    view = _Webview()
    monkeypatch.setattr(desktop_app, "создать_демо_сервер", lambda **_kwargs: server)
    monkeypatch.setattr(desktop_app, "создать_локальный_сервер",
                        lambda *_args, **_kwargs: (server, "synthetic-token"))
    monkeypatch.setattr(desktop_app, "_настроить_журнал", lambda _path: logging.getLogger("test.desktop"))
    monkeypatch.setattr(windows_update_bridge, "installed_panel", lambda: False)
    monkeypatch.setitem(sys.modules, "webview", view)
    args = ["--project-dir", str(project)]
    if local:
        args += ["--local", "--data-dir", str(tmp_path / "shop")]
    else:
        # Без --demo приложение открывает рабочий профиль продавца.
        args += ["--demo"]
    assert desktop_app.main(args) == 0
    profile = project / "var" / "desktop-runtime" / ("local" if local else "demo")
    assert view.start_options["storage_path"] == str(profile / "webview")
    assert (profile / "window.json").is_file()
    assert server.закрыт


def test_local_read_only_mode_enters_ephemeral_token_only_into_own_page(desktop_app, monkeypatch, tmp_path):
    server = _Сервер()
    view = _Webview()
    token = "fake-local-token-for-desktop-test-0001"
    monkeypatch.setattr(desktop_app, "создать_локальный_сервер", lambda *_args, порт: (server, token))
    monkeypatch.setattr(desktop_app, "_путь_данных_приложения", lambda: tmp_path / "appdata")
    monkeypatch.setitem(sys.modules, "webview", view)

    assert desktop_app.main(["--local", "--data-dir", str(tmp_path / "shop")]) == 0

    assert len(view.window.js_calls) == 1
    assert view.options[0] == "Steam Cart Manager 3.0 — только чтение"
    assert token in view.window.js_calls[0]
    assert "requestSubmit" in view.window.js_calls[0]
    assert 'window.location.origin !== "http://127.0.0.1:43210"' in view.window.js_calls[0]
    assert "js_api" not in view.options[2]
    assert server.закрыт


def test_native_app_loads_multiple_asf_instances_only_with_explicit_opt_in(
    desktop_app, monkeypatch, tmp_path,
):
    from services import asf_instance_config

    server = _Сервер()
    view = _Webview()
    shop = tmp_path / "shop"
    shop.mkdir()
    config = tmp_path / "asf-instances.json"
    registry = object()
    loaded = []
    created = []
    errors = []

    def load_registry(path, *, project_dir, data_dir):
        loaded.append((path, project_dir, data_dir))
        return registry

    def create_local(data_dir, *, порт, управление_процессом_asf=None):
        created.append((data_dir, порт, управление_процессом_asf))
        return server, "synthetic-local-token-123456789012345"

    monkeypatch.setattr(asf_instance_config, "загрузить_реестр_экземпляров_asf", load_registry)
    monkeypatch.setattr(desktop_app, "создать_локальный_сервер", create_local)
    monkeypatch.setattr(desktop_app, "_путь_данных_приложения", lambda: tmp_path / "appdata")
    monkeypatch.setattr(desktop_app, "_показать_ошибку", errors.append)
    monkeypatch.setitem(sys.modules, "webview", view)

    assert desktop_app.main([
        "--local", "--data-dir", str(shop), "--asf-instances", str(config),
    ]) == 0, errors

    assert loaded == [(config, Path(desktop_app.__file__).resolve().parent, shop.resolve())]
    assert created == [(shop.resolve(), 0, registry)]
    assert view.options[0] == "Steam Cart Manager 3.0 — управление ASF"
    assert errors == []
    assert server.закрыт


@pytest.mark.parametrize("foreign_url", ["https://example.invalid/", "http://127.0.0.1:12345/"])
def test_local_read_only_mode_skips_authentication_on_other_origins(
    desktop_app, monkeypatch, tmp_path, foreign_url,
):
    server = _Сервер()
    view = _Webview()
    view.window.url = foreign_url
    monkeypatch.setattr(desktop_app, "создать_локальный_сервер", lambda *_args, порт: (server, "synthetic-token"))
    monkeypatch.setattr(desktop_app, "_путь_данных_приложения", lambda: tmp_path / "appdata")
    monkeypatch.setitem(sys.modules, "webview", view)

    assert desktop_app.main(["--local", "--data-dir", str(tmp_path / "shop")]) == 0
    assert view.window.js_calls == []


def test_native_window_startup_error_closes_server_and_shows_safe_message(
    desktop_app, monkeypatch, tmp_path
):
    server = _Сервер()
    messages = []

    class _BrokenWebview(_Webview):
        def create_window(self, *_args, **_options):
            raise RuntimeError("случайный секрет не должен попасть в сообщение")

    monkeypatch.setattr(desktop_app, "создать_демо_сервер", lambda *, порт: server)
    monkeypatch.setattr(desktop_app, "_путь_данных_приложения", lambda: tmp_path / "appdata")
    monkeypatch.setattr(desktop_app, "_показать_ошибку", messages.append)
    monkeypatch.setitem(sys.modules, "webview", _BrokenWebview())

    assert desktop_app.main(["--demo"]) == 1
    assert server.закрыт
    assert len(messages) == 1
    assert "случайный секрет" not in messages[0]
    assert "desktop.log" in messages[0]
