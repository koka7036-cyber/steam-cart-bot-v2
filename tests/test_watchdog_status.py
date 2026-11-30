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


def test_status_explains_recovery_marker_and_manual_clear_gate(tmp_path):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    recovery_marker = tmp_path / ".bot_update_recovery_required"
    записать_heartbeat(heartbeat, revision="c" * 40, timestamp=100)
    recovery_marker.write_text("recovery required", encoding="utf-8")

    text = build_watchdog_status(
        heartbeat,
        history,
        recovery_marker_path=recovery_marker,
        now=101,
    )

    assert "Решение: <code>пауза</code>" in text
    assert "Маркер восстановления updater: <code>обнаружен</code>" in text
    assert "Автозапуск заблокирован" in text
    assert "backups/" in text
    assert "Удали <code>.bot_update_recovery_required</code> только после ручной проверки целостности" in text
    assert recovery_marker.read_text(encoding="utf-8") == "recovery required"


def test_status_fails_closed_when_recovery_marker_cannot_be_checked(tmp_path, monkeypatch):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    recovery_marker = tmp_path / ".bot_update_recovery_required"
    записать_heartbeat(heartbeat, revision="d" * 40, timestamp=100)
    real_lstat = type(recovery_marker).lstat

    def blocked_lstat(path):
        if path == recovery_marker:
            raise PermissionError("synthetic marker access failure")
        return real_lstat(path)

    monkeypatch.setattr(type(recovery_marker), "lstat", blocked_lstat)

    text = build_watchdog_status(
        heartbeat,
        history,
        recovery_marker_path=recovery_marker,
        now=101,
    )

    assert "Решение: <code>пауза</code>" in text
    assert "не удалось проверить" in text
    assert "Автозапуск заблокирован" in text
