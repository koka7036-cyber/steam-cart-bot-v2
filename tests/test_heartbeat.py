import json
import threading
from unittest.mock import Mock

from heartbeat import записать_heartbeat
from runtime.health_service import HeartbeatService
from watchdog_model import прочитать_heartbeat


def test_heartbeat_is_written_atomically(tmp_path):
    path = tmp_path / "runtime" / "heartbeat.json"
    записать_heartbeat(path, revision="abc", timestamp=100)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["timestamp"] == 100
    assert прочитать_heartbeat(path).revision == "abc"


def test_heartbeat_service_recovers_after_transient_write_error(tmp_path):
    stop = threading.Event()
    logger = Mock()
    service = HeartbeatService(tmp_path / "heartbeat.json", lambda: "test", interval_seconds=0.001, logger=logger)
    attempts = []

    def write_once():
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("simulated transient filesystem error")
        stop.set()

    service.write_once = write_once
    service.run(stop)

    assert len(attempts) == 2
    logger.exception.assert_called_once_with("Не удалось записать heartbeat")
