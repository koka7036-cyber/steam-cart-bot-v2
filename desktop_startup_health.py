"""Проверка настоящего WebView на синтетическом магазине в отдельном профиле."""
from __future__ import annotations

import importlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import threading
import time


def _native_test_root(path: Path) -> Path:
    """Принимает только новую помеченную папку непосредственно в TEMP."""
    root = path.absolute()
    temporary = Path(tempfile.gettempdir()).resolve(strict=True)
    if (not path.is_absolute() or root.resolve(strict=True) != root or root.parent != temporary
            or not re.fullmatch(r"scm-native-check-[0-9a-f]{32}", root.name)):
        raise ValueError("Недопустимый каталог проверки.")
    marker = root / ".synthetic-check"
    for entry in (root, marker):
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Ссылки в каталоге проверки запрещены.")
    if (set(root.iterdir()) != {marker} or not marker.is_file() or marker.stat().st_nlink != 1
            or marker.stat().st_size > 100 or marker.read_text(encoding="utf-8") != "scm-native-check-v1"):
        raise ValueError("Нужен новый синтетический профиль.")
    return root


_NATIVE_SCRIPT = r"""(token) => {
  if (window.__scmNativeStarted) return;
  window.__scmNativeStarted = true;
  const wait = async (test) => {
    for (let i=0; i<100; i++) {
      if (test()) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw Error('timeout');
  };
  void (async () => {
    try {
      const field = document.querySelector('#токен');
      field.value = token;
      document.querySelector('#форма').requestSubmit();
      await wait(() => document.querySelector('#состояние-снимка')?.dataset.state === 'ok');
      const nav = document.querySelector('nav[aria-label="Основная навигация"] [data-nav-group="основное"]');
      for (const route of ['рабочий-стол','студия-лотов','раздел-заказы','seller-messages',
                           'раздел-склад','раздел-финансы','seller-plugins','раздел-настройки']) {
        const link = [...nav.querySelectorAll('a')].find(a => decodeURIComponent(a.hash.slice(1)) === route);
        if (!link) throw Error('link');
        link.click();
        await wait(() => !document.querySelector(`[data-page="${route}"]`)?.hidden &&
          link.getAttribute('aria-current') === 'page');
      }
      window.__scmNativeResult = 'ok';
    } catch { window.__scmNativeResult = 'failed'; }
  })();
}"""


def check_seller_desktop_startup(path: Path, create_server) -> int:
    """Запускает скрытый WebView рабочего места только на новом тестовом профиле.

    Вызывается в отдельном процессе EXE. Ошибка WebView считается ошибкой проверки.
    """
    root = _native_test_root(path)
    runtime = root / "runtime"
    runtime.mkdir(exist_ok=False)
    previous_env, previous_cwd, previous_temp = dict(os.environ), Path.cwd(), tempfile.tempdir
    server = workspace = thread = None
    try:
        system = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "ProgramFiles", "ProgramFiles(x86)")
                  if k in os.environ}
        os.environ.clear()
        os.environ.update(system)
        for key in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME", "TEMP", "TMP"):
            os.environ[key] = str(runtime)
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--disable-background-networking"
        tempfile.tempdir = str(runtime)
        os.chdir(runtime)

        # Этот вход предназначен для отдельного процесса проверки. Разрешены только
        # локальные соединения, необходимые Python для WebView и тестового сервера.
        def deny_external(event, args):
            if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
                raise OSError("Внешняя сеть отключена.")
            if event in ("os.system", "os.startfile"):
                raise OSError("Запуск внешних программ отключён.")

        sys.addaudithook(deny_external)
        from services.seller_workspace import SellerWorkspace, initialize_workspace
        profile = initialize_workspace(root / "profile", isolated=True)
        workspace = SellerWorkspace(profile, isolated=True)
        server, token = create_server(profile, порт=0, каталог_проекта=profile, рабочий_профиль=workspace)
        original = server.RequestHandlerClass

        class ReadOnlyHandler(original):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                if self.path not in ("/", "/app.js", "/workspace.js", "/api/workspace", "/api/status"):
                    self.send_error(404)
                    return
                super().do_GET()

            def do_POST(self):
                lengths = self.headers.get_all("Content-Length", [])
                if (self.path != "/api/workspace" or len(lengths) != 1 or not lengths[0].isdigit()
                        or not 1 <= int(lengths[0]) <= 8192 or self.headers.get("Transfer-Encoding")):
                    self.send_error(403)
                    return
                raw = self.rfile.read(int(lengths[0]))
                try:
                    if json.loads(raw) != {"action": "studio_status"}:
                        raise ValueError()
                except (ValueError, UnicodeError):
                    self.send_error(403)
                    return
                stream, self.rfile = self.rfile, io.BytesIO(raw)
                try:
                    super().do_POST()
                finally:
                    self.rfile = stream

        server.RequestHandlerClass = ReadOnlyHandler
        server.timeout = 0.25
        stop, loaded, result = threading.Event(), threading.Event(), threading.Event()
        webview = importlib.import_module("webview")
        address = f"http://127.0.0.1:{server.server_port}/"
        window = webview.create_window("Steam Cart Manager — проверка", address,
                                       hidden=True, focus=False, width=1280, height=800)
        window.events.loaded += loaded.set

        def serve():
            while not stop.is_set():
                server.handle_request()

        def verify():
            try:
                if not loaded.wait(25):
                    return
                script = "(" + _NATIVE_SCRIPT + ")(" + json.dumps(token) + ")"
                window.evaluate_js(script)
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    state = window.evaluate_js("window.__scmNativeResult || 'pending'")
                    if state == "ok":
                        result.set()
                        break
                    if state == "failed":
                        break
                    time.sleep(0.25)
            finally:
                window.destroy()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        webview.start(func=verify, gui="edgechromium", private_mode=True, storage_path=str(runtime / "webview"))
        return 0 if result.is_set() else 1
    finally:
        if thread is not None:
            stop.set()
            thread.join(timeout=3)
        if server is not None:
            server.server_close()
        if workspace is not None:
            workspace.close()
        os.chdir(previous_cwd)
        tempfile.tempdir = previous_temp
        os.environ.clear()
        os.environ.update(previous_env)


def check_desktop_startup(profile: Path, create_demo_server) -> int:
    """Проверить загрузку панели. Вызывающая сторона ограничивает время процесса."""
    server = None
    thread = None
    previous_local = os.environ.get("LOCALAPPDATA")
    try:
        # Новый каталог исключает использование существующего профиля магазина.
        profile.mkdir(exist_ok=False)
        os.environ["LOCALAPPDATA"] = str(profile)
        webview = importlib.import_module("webview")
        server = create_demo_server(порт=0)
        address = f"http://127.0.0.1:{server.server_port}/"
        window = webview.create_window(
            "Steam Cart Manager — проверка запуска", address,
            hidden=True, focus=False, width=1200, height=800,
        )
        loaded = threading.Event()
        window.events.loaded += loaded.set
        result = threading.Event()
        server.timeout = 0.25
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                server.handle_request()

        def verify():
            try:
                if not loaded.wait(25):
                    return
                script = (
                    "window.location.href === " + json.dumps(address) +
                    " && document.querySelector('#название-приложения')?.textContent === 'Steam Cart Manager'"
                    " && document.querySelector('#состояние-снимка')?.dataset.state === 'ok'"
                )
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if window.evaluate_js(script) is True:
                        result.set()
                        break
                    time.sleep(0.25)
            except Exception:
                pass
            finally:
                window.destroy()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        webview.start(
            func=verify, gui="edgechromium", private_mode=True,
            storage_path=str(profile / "webview"),
        )
        return 0 if result.is_set() else 1
    except Exception:
        return 1
    finally:
        if thread is not None:
            stop.set()
            thread.join(timeout=3)
        if server is not None:
            server.server_close()
        if previous_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = previous_local
