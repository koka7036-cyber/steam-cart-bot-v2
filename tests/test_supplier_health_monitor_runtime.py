"""Проверки безопасного подключения монитора к lifecycle бота."""

from supplier_http import HTTPНастройкиПоставщика


def test_bot_keeps_background_supplier_monitor_disabled_without_explicit_interval(monkeypatch):
    import bot

    monkeypatch.setattr(
        bot,
        "_configured_supplier_settings",
        lambda: (HTTPНастройкиПоставщика("api", "https://api.example.test/catalog"),),
    )
    monkeypatch.setattr(bot, "_supplier_health_monitor_thread", None)

    assert bot.start_supplier_health_monitor() is False
    assert bot._supplier_health_monitor_thread is None


def test_bot_starts_and_stops_monitor_only_for_opted_in_provider(monkeypatch):
    import bot

    class FakeThread:
        def __init__(self, *, target, args, name, daemon):
            self.target = target
            self.args = args
            self.name = name
            self.daemon = daemon
            self.started = False
            self.join_timeout = None

        def start(self):
            self.started = True

        def is_alive(self):
            return self.started

        def join(self, timeout=None):
            self.join_timeout = timeout

    provider = HTTPНастройкиПоставщика(
        "api", "https://api.example.test/catalog", monitor_interval_seconds=900
    )
    monkeypatch.setattr(bot, "_configured_supplier_settings", lambda: (provider,))
    monkeypatch.setattr(bot, "_supplier_health_monitor_thread", None)
    monkeypatch.setattr(bot, "_supplier_health_monitor_stop", bot.threading.Event())
    monkeypatch.setattr(bot.threading, "Thread", FakeThread)

    assert bot.start_supplier_health_monitor() is True
    thread = bot._supplier_health_monitor_thread
    assert thread.started and thread.name == "supplier-health-monitor" and thread.daemon
    assert thread.target.__self__.__class__.__name__ == "SupplierHealthMonitor"

    bot.stop_supplier_health_monitor()

    assert bot._supplier_health_monitor_stop.is_set()
    assert thread.join_timeout == 6


def test_monitor_does_not_probe_if_shutdown_arrives_while_waiting_for_catalog_lock(monkeypatch):
    import bot

    class LockCancelledByStop:
        def __init__(self):
            self.stop_event = None

        def acquire(self, *, timeout):
            assert timeout == 0.1
            self.stop_event.set()
            return False

        def release(self):
            raise AssertionError("lock was not acquired")

    class StopEvent:
        stopped = False

        def is_set(self):
            return self.stopped

        def set(self):
            self.stopped = True

    stop = StopEvent()
    lock = LockCancelledByStop()
    lock.stop_event = stop
    monkeypatch.setattr(bot, "_supplier_health_http_lock", lock)
    monkeypatch.setattr(
        bot,
        "_supplier_http_client",
        lambda _settings: (_ for _ in ()).throw(AssertionError("shutdown must prevent GET")),
    )

    assert bot._probe_supplier_health(object(), stop) is None
