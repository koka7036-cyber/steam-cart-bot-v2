import threading

from runtime.health_service import HeartbeatService
from runtime.update_service import build_update_available_message, parse_update_status
from watchdog_model import прочитать_heartbeat


def test_health_service_writes_one_heartbeat(tmp_path):
    path = tmp_path / "heartbeat.json"
    service = HeartbeatService(path, lambda: "a" * 40)

    service.write_once()

    state = прочитать_heartbeat(path)
    assert state is not None
    assert state.revision == "a" * 40


def test_health_service_stops_without_waiting_for_full_interval(tmp_path):
    path = tmp_path / "heartbeat.json"
    service = HeartbeatService(path, lambda: "b" * 40, interval_seconds=60)
    stop = threading.Event()
    stop.set()

    service.run(stop)

    assert not path.exists()


def test_update_service_parses_only_full_sha_status():
    sha = "a" * 40

    assert parse_update_status(f"noise\nUPDATE_AVAILABLE:{sha}\n") == ("UPDATE_AVAILABLE", sha)
    assert parse_update_status("CURRENT:short") is None


def test_update_service_builds_russian_confirmation_without_secret_data():
    sha = "b" * 40

    text = build_update_available_message(sha)

    assert "bbbbbbbbbbbb" in text
    assert "Продолжить" in text
