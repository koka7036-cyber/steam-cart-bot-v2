import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import desktop_app
import desktop_startup_health as health


class Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


@pytest.mark.parametrize("rendered,expected", [(True, 0), (False, 1)])
def test_native_check_requires_rendered_dashboard(tmp_path, monkeypatch, rendered, expected):
    profile = tmp_path / "profile"
    previous = os.environ.get("LOCALAPPDATA")
    calls = []

    class Server:
        server_port = 12345

        def handle_request(self):
            import time
            time.sleep(0.01)

        def server_close(self):
            calls.append("server closed")

    class Window:
        def __init__(self):
            self.events = SimpleNamespace(loaded=Event())

        def evaluate_js(self, script):
            assert "состояние-снимка" in script and "127.0.0.1:12345" in script
            return rendered

        def destroy(self):
            calls.append("window closed")

    window = Window()

    def create_window(title, address, **options):
        assert options["hidden"] and not options["focus"]
        return window

    def start(func, **options):
        assert options["gui"] == "edgechromium"
        for handler in window.events.loaded.handlers:
            handler()
        func()

    def create_server(*, порт):
        assert порт == 0 and os.environ["LOCALAPPDATA"] == str(profile)
        return Server()

    monkeypatch.setattr(health.importlib, "import_module", lambda _: SimpleNamespace(
        create_window=create_window, start=start,
    ))
    ticks = iter(range(0, 100, 8))
    monkeypatch.setattr(health.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(health.time, "sleep", lambda _: None)
    assert health.check_desktop_startup(profile, create_server) == expected
    assert calls == ["window closed", "server closed"]
    assert os.environ.get("LOCALAPPDATA") == previous


def test_existing_profile_is_never_used(tmp_path):
    profile = tmp_path / "existing"
    profile.mkdir()
    marker = profile / "keep"
    marker.write_text("unchanged", encoding="utf-8")
    assert health.check_desktop_startup(profile, lambda **_: pytest.fail("unexpected server")) == 1
    assert marker.read_text(encoding="utf-8") == "unchanged"


def test_cli_rejects_mixed_modes(tmp_path):
    with pytest.raises(SystemExit) as exc:
        desktop_app.main(["--startup-health-check", "--health-profile-dir", str(tmp_path), "--local"])
    assert exc.value.code != 0
