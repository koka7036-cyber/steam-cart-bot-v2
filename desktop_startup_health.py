"""Проверка настоящего WebView на синтетическом магазине в отдельном профиле."""
from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import threading
import time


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
