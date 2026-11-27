import json

from heartbeat import записать_heartbeat
from watchdog_model import прочитать_heartbeat


def test_heartbeat_is_written_atomically(tmp_path):
    path = tmp_path / "runtime" / "heartbeat.json"
    записать_heartbeat(path, revision="abc", timestamp=100)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["timestamp"] == 100
    assert прочитать_heartbeat(path).revision == "abc"
