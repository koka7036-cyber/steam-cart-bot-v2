"""Изолированный вход для браузерной приёмки установленного приложения."""
from __future__ import annotations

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
from urllib.parse import urlsplit


_MARKER = "scm-browser-acceptance-v1"
_ACTIONS = frozenset({
    "studio_status", "studio_preview", "studio_save", "studio_apply",
    "studio_listing_prepare", "studio_listing_sandbox", "operations_status", "sandbox_queue",
    "plugin_list", "plugin_set_enabled", "plugin_logs", "plugin_health",
})


def _plain(path: Path) -> None:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
        raise ValueError("Перенаправленные пути проверки запрещены.")


def validate_base(path: Path) -> Path:
    """Принимает только помеченную папку непосредственно в системном TEMP."""
    root = path.absolute()
    temporary = Path(tempfile.gettempdir()).resolve(strict=True)
    if (not path.is_absolute() or root.resolve(strict=True) != root or root.parent != temporary
            or not re.fullmatch(r"scm-browser-check-[a-zA-Z0-9_-]+", root.name)):
        raise ValueError("Недопустимый каталог проверки.")
    _plain(root)
    marker = root / ".synthetic-check"
    _plain(marker)
    if not marker.is_file() or marker.stat().st_size > 100 or marker.read_text(encoding="utf-8") != _MARKER:
        raise ValueError("Нет маркера синтетического профиля.")
    # Не разрешаем перенаправления внутри существующего профиля при перезапуске.
    for parent, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            _plain(Path(parent) / name)
    if (root / "endpoint.json").exists() or (root / "stop").exists():
        raise ValueError("Предыдущий сеанс проверки ещё не завершён.")
    return root


def run_browser_acceptance(base: Path, create_server) -> int:
    base = validate_base(base)
    # Не наследуем ключи и пути рабочей установки.
    system = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    runtime = base / "runtime"
    runtime.mkdir(exist_ok=True)
    os.environ.clear()
    os.environ.update(system)
    for name in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME", "TEMP", "TMP"):
        os.environ[name] = str(runtime)
    tempfile.tempdir = str(runtime)
    os.chdir(runtime)

    def deny_external(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyaddr",
                     "subprocess.Popen", "os.system", "os.startfile"):
            raise OSError("Внешние обращения отключены в режиме проверки.")

    sys.addaudithook(deny_external)
    from services.seller_workspace import SellerWorkspace, initialize_workspace

    profile = initialize_workspace(base / "profile", isolated=True)
    workspace = SellerWorkspace(profile, isolated=True)
    server = None
    try:
        server, token = create_server(profile, порт=0, каталог_проекта=profile, рабочий_профиль=workspace)
        original_handler = server.RequestHandlerClass

        class RestrictedHandler(original_handler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                if self.path not in ("/", "/app.js", "/workspace.js", "/api/workspace", "/api/status"):
                    self.send_error(404)
                    return
                super().do_GET()

            def do_POST(self):
                if self.path != "/api/workspace":
                    self.send_error(404)
                    return
                lengths = self.headers.get_all("Content-Length", [])
                if (len(lengths) != 1 or not lengths[0].isdigit()
                        or not 1 <= int(lengths[0]) <= 8192
                        or self.headers.get("Transfer-Encoding")):
                    self.send_error(400)
                    return
                raw = self.rfile.read(int(lengths[0]))
                try:
                    data = json.loads(raw)
                    if not isinstance(data, dict) or data.get("action") not in _ACTIONS:
                        raise ValueError()
                    # Проверка чтения нужна только для LittleFox в сценарии приёмки.
                    # Изолированный профиль не читает ключи и не обращается к API.
                    if data["action"] == "plugin_health" and (
                            set(data) != {"action", "id"} or data["id"] != "littlefox"):
                        raise ValueError()
                    if data["action"] == "sandbox_queue" and data.get("step") not in ("seed", "process", "deliver"):
                        raise ValueError()
                except (ValueError, UnicodeError):
                    self.send_error(403)
                    return
                stream = self.rfile
                self.rfile = io.BytesIO(raw)
                try:
                    super().do_POST()
                finally:
                    self.rfile = stream

        server.RequestHandlerClass = RestrictedHandler
        endpoint = base / "endpoint.json"
        pending = base / "endpoint.tmp"
        with pending.open("x", encoding="utf-8") as output:
            os.chmod(pending, 0o600)
            json.dump({"port": server.server_port, "token": token}, output)
        os.replace(pending, endpoint)

        def watch_stop():
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline and not (base / "stop").exists():
                time.sleep(0.1)
            server.shutdown()

        threading.Thread(target=watch_stop, daemon=True).start()
        server.serve_forever(poll_interval=0.1)
        return 0
    finally:
        if server is not None:
            server.server_close()
        workspace.close()
