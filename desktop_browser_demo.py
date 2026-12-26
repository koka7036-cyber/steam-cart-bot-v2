"""Локальная демонстрация панели в браузере с явной остановкой."""
from __future__ import annotations

import json
import secrets
import threading
import time
import webbrowser


_PREFIX = "/__browser_demo/"


class BrowserDemoSession:
    def __init__(self, server, *, idle_seconds=300, clock=time.monotonic):
        self.server = server
        self.idle_seconds = idle_seconds
        self.clock = clock
        self._last_seen = clock()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._token = secrets.token_urlsafe(32)
        self.address = f"http://127.0.0.1:{server.server_port}"
        session = self
        base = server.RequestHandlerClass

        class Handler(base):
            def _ответ(self, код, тело, тип, **kwargs):
                if self.path == "/" and тип.startswith("text/html"):
                    тело = тело.replace(
                        b"</body>", b'<script src="/__browser_demo/session.js" defer></script></body>', 1
                    )
                return super()._ответ(код, тело, тип, **kwargs)

            def do_GET(self):
                if self.path == _PREFIX + "session.js":
                    if not self._локальный_host():
                        self._ответ(421, b"Invalid host", "text/plain")
                        return
                    self._ответ(200, session.script().encode("utf-8"), "text/javascript; charset=utf-8")
                    return
                super().do_GET()

            def do_POST(self):
                if self.path in (_PREFIX + "ping", _PREFIX + "stop"):
                    if (not self._локальный_host() or self.headers.get("Origin") != session.address
                            or not secrets.compare_digest(
                                self.headers.get("X-Demo-Session", "").encode("utf-8"),
                                session._token.encode("ascii"))):
                        self._ответ(403, b"Forbidden", "text/plain")
                        return
                    with session._lock:
                        session._last_seen = session.clock()
                    self._ответ(200, b"OK", "text/plain")
                    if self.path == _PREFIX + "stop":
                        session._stop.set()
                    return
                super().do_POST()

        server.RequestHandlerClass = Handler

    def script(self):
        return """
(() => {
  const headers = {"X-Demo-Session": TOKEN};
  const ping = () => fetch("/__browser_demo/ping", {method:"POST", headers}).catch(() => {});
  const bar = document.createElement("div");
  bar.style.cssText = "position:fixed;bottom:12px;right:12px;z-index:10000;display:flex;align-items:center;gap:8px;padding:8px 12px;border-radius:10px;background:#24272c;color:white;box-shadow:0 2px 12px #0006;font:14px sans-serif";
  const label = document.createElement("span");
  label.textContent = "Демо в браузере";
  const stop = document.createElement("button");
  stop.type = "button";
  stop.textContent = "Завершить демо";
  stop.style.cssText = "padding:6px 10px;border:0;border-radius:6px;background:#ff9238;color:#17191c;cursor:pointer";
  stop.onclick = async () => {
    try {
      const response = await fetch("/__browser_demo/stop", {method:"POST", headers});
      if (!response.ok) throw new Error();
      clearInterval(timer);
      document.body.replaceChildren(document.createTextNode("Деморежим завершён. Эту вкладку можно закрыть."));
    } catch (_) { stop.textContent = "Не удалось завершить. Повторить"; }
  };
  bar.append(label, stop);
  document.body.append(bar);
  ping();
  const timer = setInterval(ping, 20000);
})();
""".replace("TOKEN", json.dumps(self._token))

    def serve(self, open_browser=webbrowser.open):
        try:
            if not open_browser(self.address):
                return 1
            self.server.timeout = 1
            while not self._stop.is_set():
                with self._lock:
                    if self.clock() - self._last_seen > self.idle_seconds:
                        break
                self.server.handle_request()
            return 0
        except (OSError, webbrowser.Error):
            return 1
        finally:
            self.server.server_close()


def run_browser_demo(create_demo_server):
    return BrowserDemoSession(create_demo_server(порт=0)).serve()
