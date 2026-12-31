from threading import Event
import time

import pytest

from plugin_registry import НастройкаМодуля
from services.builtin_plugin_host import API_VERSION, BuiltinPluginHost, BuiltinPluginSpec


class Plugin:
    def __init__(self):
        self.started = self.stopped = False
        self.config = None

    def configure(self, config):
        self.config = config

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def health(self):
        return self.started and not self.stopped


def spec(identity="funpay", factory=Plugin, version="1.0.0", settings=()):
    return BuiltinPluginSpec(identity, identity.title(), version, API_VERSION,
                             ("orders.read",), factory, settings)


def test_persistence_startup_and_version_confirmation(tmp_path):
    made = []

    def factory():
        made.append(Plugin())
        return made[-1]

    db = tmp_path / "plugins.sqlite3"
    host = BuiltinPluginHost([spec(factory=factory)], db, default_enabled=True)
    assert host.is_enabled("funpay") and not made
    assert host.status("funpay")["state"] == "stopped"
    host.start_enabled()
    assert len(made) == 1 and made[0].started
    assert host.check("funpay")["state"] == "healthy"
    host.close()
    assert made[0].stopped
    host = BuiltinPluginHost([spec(factory=factory, version="2.0.0")], db)
    host.start_enabled()
    assert len(made) == 1 and not host.is_enabled("funpay")
    assert host.status("funpay")["state"] == "update_required"
    host.set_enabled("funpay", True)
    assert len(made) == 2 and host.is_enabled("funpay")
    host.set_enabled("funpay", False)
    host.close()
    host = BuiltinPluginHost([spec(factory=factory, version="2.0.0")], db, default_enabled=True)
    assert not host.is_enabled("funpay")
    host.start_enabled()
    assert len(made) == 2
    assert {row["event"] for row in host.logs("funpay")} >= {"started", "healthy", "disabled"}
    host.close()


def test_manifest_permissions_settings_and_failed_plugin_isolation(tmp_path):
    field = НастройкаМодуля("interval", "int", 10, минимум=1, максимум=60)
    made = []

    def factory():
        made.append(Plugin())
        return made[-1]

    class Broken(Plugin):
        def start(self):
            raise RuntimeError("secret should not be logged")

    with pytest.raises(ValueError):
        BuiltinPluginSpec("bad", "Bad", "1.0.0", API_VERSION, ("secrets.read",), Plugin)
    with pytest.raises(PermissionError):
        BuiltinPluginHost([spec()], tmp_path / "denied.db", allowed_permissions=())
    with pytest.raises(ValueError):
        BuiltinPluginHost([spec(), spec()], tmp_path / "duplicate.db")
    host = BuiltinPluginHost([spec(factory=factory, settings=(field,)), spec("broken", Broken)],
                             tmp_path / "plugins.db")
    assert host.settings("funpay") == {"interval": 10}
    with pytest.raises(ValueError):
        host.configure("funpay", {"interval": True})
    with pytest.raises(ValueError):
        host.configure("funpay", {"api_key": "never"})
    host.configure("funpay", {"interval": 20})
    host.set_enabled("funpay", True)
    assert made[0].config == {"interval": 20}
    with pytest.raises(RuntimeError, match="Ошибка модуля"):
        host.set_enabled("broken", True)
    assert not host.is_enabled("broken")
    assert host.check("funpay")["state"] == "healthy"
    assert "secret" not in str(host.logs("broken"))
    with pytest.raises(RuntimeError):
        host.configure("funpay", {"interval": 30})
    host.close()


def test_timed_out_health_is_quarantined_then_stopped(tmp_path):
    entered, release, stopped = Event(), Event(), Event()

    class Slow(Plugin):
        def health(self):
            entered.set()
            release.wait(5)
            return True

        def stop(self):
            stopped.set()

    host = BuiltinPluginHost([spec(factory=Slow), spec("other")], tmp_path / "plugins.db", timeout=.05)
    try:
        host.set_enabled("funpay", True)
        host.set_enabled("other", True)
        with pytest.raises(TimeoutError):
            host.check("funpay")
        assert entered.is_set() and not stopped.is_set()
        assert host.check("other")["state"] == "healthy"
        with pytest.raises(RuntimeError):
            host.check("funpay")
        release.set()
        assert stopped.wait(2)
        deadline = time.monotonic() + 2
        while host._entries["funpay"].busy and time.monotonic() < deadline:
            time.sleep(.005)
        host.set_enabled("funpay", False)
        assert not host.is_enabled("funpay")
    finally:
        release.set()
        host.close()


def test_timed_out_start_cleans_up_without_persisting_enable(tmp_path):
    release, stopped = Event(), Event()

    class Slow(Plugin):
        def start(self):
            release.wait(5)

        def stop(self):
            stopped.set()

    host = BuiltinPluginHost([spec(factory=Slow)], tmp_path / "plugins.db", timeout=.05)
    try:
        with pytest.raises(TimeoutError):
            host.set_enabled("funpay", True)
        assert not host.is_enabled("funpay")
        with pytest.raises(RuntimeError):
            host.set_enabled("funpay", True)
        release.set()
        assert stopped.wait(2)
    finally:
        release.set()
        host.close()


def test_disable_remains_available_after_incompatible_settings_update(tmp_path):
    db = tmp_path / "plugins.db"
    old = НастройкаМодуля("interval", "int", 10, минимум=1, максимум=60)
    host = BuiltinPluginHost([spec(settings=(old,))], db, default_enabled=True)
    host.close()
    host = BuiltinPluginHost([spec(version="2.0.0")], db)
    assert host.status("funpay")["state"] == "update_required"
    host.set_enabled("funpay", False)
    assert not host.is_enabled("funpay")
    host.configure("funpay", {})
    host.set_enabled("funpay", True)
    assert host.is_enabled("funpay")
    host.close()
