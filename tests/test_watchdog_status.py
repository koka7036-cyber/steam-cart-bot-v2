from watchdog_status import build_watchdog_status
from heartbeat import записать_heartbeat


def test_status_reports_fresh_heartbeat(tmp_path):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    записать_heartbeat(heartbeat, revision="a" * 40, timestamp=100)
    text = build_watchdog_status(heartbeat, history, now=101)
    assert "Решение: <code>нет</code>" in text
    assert "Ревизия: <code>aaaaaaaaaaaa</code>" in text


def test_status_fails_closed_for_missing_heartbeat(tmp_path):
    text = build_watchdog_status(tmp_path / "missing.json", tmp_path / "history.json", now=100)
    assert "Решение: <code>пауза</code>" in text
    assert "отсутствует" in text


def test_status_shows_restart_budget(tmp_path):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    записать_heartbeat(heartbeat, revision="b" * 40, timestamp=0)
    history.write_text("[50, 60, 70]", encoding="utf-8")
    text = build_watchdog_status(heartbeat, history, now=1000)
    assert "0/3" in text