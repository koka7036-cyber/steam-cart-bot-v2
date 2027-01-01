"""Проверки границ скрытого нативного входа без настоящего WebView."""
import json
import os
import sys
import tempfile
from types import SimpleNamespace
from uuid import uuid4
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import desktop_app
import desktop_startup_health as health


def native_root(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    root = tmp_path / ("scm-native-check-" + uuid4().hex)
    root.mkdir()
    (root / ".synthetic-check").write_text("scm-native-check-v1", encoding="utf-8")
    return root


def test_native_entry_requires_fresh_marked_temp_profile(tmp_path, monkeypatch):
    root = native_root(tmp_path, monkeypatch)
    assert health._native_test_root(root) == root
    (root / "existing.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError):
        health._native_test_root(root)
    assert desktop_app.main(["--seller-native-check", str(root), "--local"]) == 2
    assert desktop_app.main(["--seller-native-check", str(root)]) == 1
    assert (root / "existing.txt").read_text(encoding="utf-8") == "keep"


def test_native_check_uses_hidden_window_and_read_only_server(tmp_path, monkeypatch):
    root = native_root(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "addaudithook", lambda hook: None)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

    def create_server(profile, *, порт, каталог_проекта, рабочий_профиль):
        assert порт == 0 and profile == каталог_проекта == root / "profile"
        assert рабочий_профиль.isolated
        return HTTPServer(("127.0.0.1", 0), Handler), "synthetic-token"

    class Loaded:
        def __iadd__(self, callback):
            self.callback = callback
            return self

    class Window:
        events = SimpleNamespace(loaded=Loaded())

        def evaluate_js(self, script):
            if "__scmNativeStarted" in script:
                assert "synthetic-token" in script and "seller-plugins" in script
                return None
            return "ok"

        def destroy(self):
            calls.append("closed")

    window = Window()
    address = []

    def create_window(title, url, **options):
        assert options["hidden"] and not options["focus"]
        address.append(url)
        return window

    def start(func, **options):
        assert options["gui"] == "edgechromium" and options["private_mode"]
        assert os.environ["LOCALAPPDATA"] == str(root / "runtime")
        for action, expected in (("studio_status", 200), ("secret", 403)):
            request = Request(address[0] + "api/workspace", data=json.dumps({"action": action}).encode(),
                              headers={"Content-Type": "application/json"})
            try:
                with urlopen(request, timeout=5) as response:
                    status = response.status
            except HTTPError as error:
                status = error.code
            assert status == expected
        window.events.loaded.callback()
        func()

    view = SimpleNamespace(create_window=create_window, start=start)
    original_import = health.importlib.import_module
    monkeypatch.setattr(health.importlib, "import_module", lambda name: view if name == "webview" else original_import(name))
    previous = dict(os.environ)
    assert health.check_seller_desktop_startup(root, create_server) == 0
    assert calls == [{"action": "studio_status"}, "closed"]
    assert dict(os.environ) == previous
