"""Безопасное управление редкими read-only проверками поставщиков."""

from services.supplier_health_monitor import SupplierHealthMonitor
from supplier_http import HTTPНастройкиПоставщика


class OneCycleStop:
    def __init__(self):
        self.stopped = False
        self.waits = []

    def is_set(self):
        return self.stopped

    def wait(self, seconds):
        self.waits.append(seconds)
        self.stopped = True


def test_monitor_checks_only_explicitly_opted_in_providers():
    providers = (
        HTTPНастройкиПоставщика("off", "https://off.example.test/catalog"),
        HTTPНастройкиПоставщика(
            "on", "https://on.example.test/catalog", monitor_interval_seconds=900
        ),
    )
    checked = []
    persisted = []
    monitor = SupplierHealthMonitor(
        get_providers=lambda: providers,
        probe=lambda provider, _stop: checked.append(provider.имя) or True,
        persist=lambda provider, success, started: persisted.append(
            (provider.имя, success, started)
        ),
    )
    stop = OneCycleStop()

    monitor.run(stop)

    assert checked == ["on"]
    assert persisted[0][:2] == ("on", True)
    assert stop.waits == [60]


def test_monitor_masks_probe_errors_and_checks_following_provider(caplog):
    providers = tuple(
        HTTPНастройкиПоставщика(
            name,
            f"https://{name}.example.test/catalog",
            "PRIVATE_TOKEN",
            monitor_interval_seconds=900,
        )
        for name in ("first", "second")
    )
    checked = []
    persisted = []

    def probe(provider, _stop):
        checked.append(provider.имя)
        if provider.имя == "first":
            raise RuntimeError("PRIVATE_TOKEN")
        return True

    monitor = SupplierHealthMonitor(
        get_providers=lambda: providers,
        probe=probe,
        persist=lambda provider, success, _started: persisted.append((provider.имя, success)),
    )
    monitor.run(OneCycleStop())

    assert checked == ["first", "second"]
    assert persisted == [("first", False), ("second", True)]
    assert "PRIVATE_TOKEN" not in caplog.text


def test_monitor_does_not_persist_a_probe_cancelled_during_shutdown():
    provider = HTTPНастройкиПоставщика(
        "api", "https://api.example.test/catalog", monitor_interval_seconds=900
    )
    stop = OneCycleStop()
    persisted = []

    def probe(_provider, stop_event):
        stop_event.stopped = True
        return None

    monitor = SupplierHealthMonitor(
        get_providers=lambda: (provider,),
        probe=probe,
        persist=lambda *args: persisted.append(args),
    )

    monitor.run(stop)

    assert persisted == []


def test_monitor_applies_updated_interval_for_same_provider_immediately():
    settings = [
        HTTPНастройкиПоставщика(
            "api", "https://api.example.test/catalog", monitor_interval_seconds=900
        )
    ]
    checked = []
    now = [1_000.0]

    class TwoCycleStop:
        def __init__(self):
            self.stopped = False
            self.waits = 0

        def is_set(self):
            return self.stopped

        def wait(self, seconds):
            self.waits += 1
            if self.waits == 1:
                now[0] += seconds
                settings[0] = HTTPНастройкиПоставщика(
                    "api", "https://api.example.test/catalog", monitor_interval_seconds=1800
                )
                return False
            self.stopped = True
            return True

    monitor = SupplierHealthMonitor(
        get_providers=lambda: tuple(settings),
        probe=lambda provider, _stop: checked.append(provider.monitor_interval_seconds) or True,
        persist=lambda *_args: None,
        monotonic=lambda: now[0],
    )

    monitor.run(TwoCycleStop())

    assert checked == [900, 1800]
