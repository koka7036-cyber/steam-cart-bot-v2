import ctypes
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

import watchdog_runner
from heartbeat import записать_heartbeat
from runtime.process_guards import acquire_store_snapshot_guard


def _pretend_windows(monkeypatch):
    """Mock the runner's platform view without changing process-wide os.name."""
    platform_os = watchdog_runner.os
    monkeypatch.setattr(
        watchdog_runner,
        "os",
        SimpleNamespace(name="nt", getenv=platform_os.getenv),
    )


def test_watchdog_runtime_files_follow_configured_data_directory(monkeypatch, tmp_path):
    data_dir = tmp_path / "runtime-data"
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(data_dir))
    try:
        importlib.reload(watchdog_runner)
        assert watchdog_runner.DATA_DIR == data_dir.resolve()
        assert watchdog_runner.HEARTBEAT_FILE == data_dir / "bot_heartbeat.json"
        assert watchdog_runner.RESTART_HISTORY_FILE == data_dir / "watchdog_restarts.json"
        assert watchdog_runner.ADMIN_STATE_FILE == data_dir / "vouchers.json"
        assert watchdog_runner.RUNNER == watchdog_runner.BASE_DIR / "run_bot.ps1"
        assert watchdog_runner.UPDATE_RECOVERY_MARKER == watchdog_runner.BASE_DIR / ".bot_update_recovery_required"
    finally:
        monkeypatch.undo()
        importlib.reload(watchdog_runner)


def _mock_mutex_api(monkeypatch, *, handle, wait_result=0, last_error=0, release_result=1):
    calls = {"released": 0, "closed": 0}

    class Procedure:
        argtypes = None
        restype = None

        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    api = SimpleNamespace(
        OpenMutexW=Procedure(lambda *_args: handle),
        WaitForSingleObject=Procedure(lambda *_args: wait_result),
        CloseHandle=Procedure(lambda *_args: calls.__setitem__("closed", calls["closed"] + 1) or 1),
        ReleaseMutex=Procedure(lambda *_args: calls.__setitem__("released", calls["released"] + 1) or release_result),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kwargs: api, raising=False)
    monkeypatch.setattr(ctypes, "set_last_error", lambda _value: None, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: last_error, raising=False)
    return calls


@pytest.mark.parametrize(
    ("wait_result", "expected", "releases"),
    ((0x102, True, 0), (0, False, 1), (0x80, False, 1), (0xFFFFFFFF, None, 0)),
)
def test_windows_mutex_probe_classifies_wait_results_without_real_mutex(
    monkeypatch, wait_result, expected, releases
):
    calls = _mock_mutex_api(monkeypatch, handle=123, wait_result=wait_result)

    assert watchdog_runner._python_bot_mutex_state() is expected
    assert calls == {"released": releases, "closed": 1}


@pytest.mark.parametrize(("last_error", "expected"), ((2, False), (5, None)))
def test_windows_mutex_probe_distinguishes_missing_mutex_from_access_error(
    monkeypatch, last_error, expected
):
    calls = _mock_mutex_api(monkeypatch, handle=None, last_error=last_error)

    assert watchdog_runner._python_bot_mutex_state() is expected
    assert calls == {"released": 0, "closed": 0}


def test_fresh_heartbeat_is_observed_without_restart(tmp_path: Path, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)

    args = watchdog_runner.parser().parse_args(
        ["--heartbeat", str(heartbeat), "--history", str(history), "--now", "101", "--restart"]
    )
    assert watchdog_runner.run_once(args) == 0
    assert "action=нет" in capsys.readouterr().out
    assert not history.exists()


def test_stale_heartbeat_without_restart_is_dry_run(tmp_path: Path, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)

    args = watchdog_runner.parser().parse_args(
        ["--heartbeat", str(heartbeat), "--history", str(history), "--now", "300"]
    )
    assert watchdog_runner.run_once(args) == 0
    assert "action=перезапуск" in capsys.readouterr().out
    assert not history.exists()


def test_paused_watchdog_does_not_start_process(tmp_path: Path):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)
    history.write_text("[1, 2, 3]", encoding="utf-8")
    args = watchdog_runner.parser().parse_args(
        ["--heartbeat", str(heartbeat), "--history", str(history), "--now", "300", "--restart"]
    )
    assert watchdog_runner.run_once(args) == 2


def test_missing_heartbeat_pauses_without_spawning_or_recording_restart(tmp_path: Path, monkeypatch):
    history = tmp_path / "history.json"
    spawn = []
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: spawn.append((a, k)))
    args = watchdog_runner.parser().parse_args(
        ["--heartbeat", str(tmp_path / "missing.json"), "--history", str(history), "--now", "300", "--restart"]
    )

    assert watchdog_runner.run_once(args) == 2
    assert spawn == []
    assert not history.exists()


def test_corrupt_heartbeat_fails_closed_before_process_spawn(tmp_path: Path, monkeypatch):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    heartbeat.write_text("{broken", encoding="utf-8")
    spawn = []
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: spawn.append((a, k)))
    args = watchdog_runner.parser().parse_args(
        ["--heartbeat", str(heartbeat), "--history", str(history), "--now", "300", "--restart"]
    )

    import pytest
    with pytest.raises(ValueError, match="heartbeat.*damaged|heartbeat.*поврежд"):
        watchdog_runner.run_once(args)
    assert spawn == []
    assert not history.exists()


def test_restart_requires_script(tmp_path: Path):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)
    args = watchdog_runner.parser().parse_args(
        [
            "--heartbeat",
            str(heartbeat),
            "--history",
            str(history),
            "--run-script",
            str(tmp_path / "missing.ps1"),
            "--now",
            "300",
            "--restart",
        ]
    )
    if watchdog_runner.os.name == "nt":
        assert watchdog_runner.run_once(args) == 2


def test_failed_restart_spawn_does_not_consume_restart_budget(tmp_path: Path, monkeypatch, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    run_script = tmp_path / "run_bot.ps1"
    run_script.write_text("# isolated test stub", encoding="utf-8")
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)
    history.write_text("[90]", encoding="utf-8")
    _pretend_windows(monkeypatch)
    monkeypatch.setattr(watchdog_runner, "_python_bot_mutex_state", lambda: False)
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("powershell missing")))
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history),
        "--run-script", str(run_script), "--now", "300", "--restart",
    ])

    assert watchdog_runner.run_once(args) == 2
    assert history.read_text(encoding="utf-8") == "[90.0]"
    output = capsys.readouterr().out
    assert "не_удалось_запустить_run_bot.ps1" in output
    assert "FileNotFoundError" in output


def test_snapshot_guard_failure_pauses_watchdog_before_process_spawn(tmp_path: Path, monkeypatch, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    run_script = tmp_path / "run_bot.ps1"
    run_script.write_text("# isolated test stub", encoding="utf-8")
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)
    history.write_text("[90]", encoding="utf-8")
    spawn = []
    _pretend_windows(monkeypatch)
    monkeypatch.setattr(watchdog_runner, "_python_bot_mutex_state", lambda: False)

    def reject_history_write(*_args):
        raise OSError("snapshot busy")

    monkeypatch.setattr(watchdog_runner, "записать_историю_перезапусков", reject_history_write)
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: spawn.append((a, k)))
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history),
        "--run-script", str(run_script), "--now", "300", "--restart",
    ])

    assert watchdog_runner.run_once(args) == 2
    assert history.read_text(encoding="utf-8") == "[90]"
    assert spawn == []
    output = capsys.readouterr().out
    assert "action=пауза reason=не_удалось_сохранить_историю" in output


def test_watchdog_pauses_restart_while_store_snapshot_is_active(tmp_path: Path, monkeypatch, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "watchdog_restarts.json"
    run_script = tmp_path / "run_bot.ps1"
    run_script.write_text("# isolated test stub", encoding="utf-8")
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)
    history.write_text("[90]", encoding="utf-8")
    spawn = []
    _pretend_windows(monkeypatch)
    monkeypatch.setattr(watchdog_runner, "_python_bot_mutex_state", lambda: False)
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: spawn.append((a, k)))
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history),
        "--run-script", str(run_script), "--now", "300", "--restart",
    ])

    snapshot_guard = acquire_store_snapshot_guard(tmp_path)
    assert snapshot_guard is not None
    try:
        assert watchdog_runner.run_once(args) == 2
    finally:
        snapshot_guard.close()

    assert history.read_text(encoding="utf-8") == "[90]"
    assert spawn == []
    assert "OSError" in capsys.readouterr().out


def test_stale_heartbeat_with_free_bot_mutex_launches_mocked_runner(tmp_path: Path, monkeypatch, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    run_script = tmp_path / "run_bot.ps1"
    run_script.write_text("# isolated test stub", encoding="utf-8")
    heartbeat.write_text('{"timestamp":100,"pid":1234,"revision":"abc"}', encoding="utf-8")
    history.write_text("[90]", encoding="utf-8")
    spawn = []
    _pretend_windows(monkeypatch)
    monkeypatch.setattr(watchdog_runner, "_python_bot_mutex_state", lambda: False)
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: spawn.append((a, k)))
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history),
        "--run-script", str(run_script), "--now", "300", "--restart",
    ])

    assert watchdog_runner.run_once(args) == 0
    assert history.read_text(encoding="utf-8") == "[90.0,300.0]"
    assert len(spawn) == 1
    assert "action=перезапуск" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("mutex_state", "reason"),
    (
        (True, "Python-бот всё ещё владеет mutex"),
        (None, "не удалось определить состояние Python mutex"),
    ),
)
def test_stale_heartbeat_does_not_consume_restart_when_bot_mutex_is_held_or_unknown(
    tmp_path: Path, monkeypatch, capsys, mutex_state, reason
):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    run_script = tmp_path / "run_bot.ps1"
    run_script.write_text("# isolated test stub", encoding="utf-8")
    heartbeat.write_text('{"timestamp":100,"pid":1234,"revision":"abc"}', encoding="utf-8")
    history.write_text("[90]", encoding="utf-8")
    spawn = []
    notifications = []
    _pretend_windows(monkeypatch)
    monkeypatch.setattr(watchdog_runner, "_python_bot_mutex_state", lambda: mutex_state)
    monkeypatch.setattr(watchdog_runner.subprocess, "Popen", lambda *a, **k: spawn.append((a, k)))
    monkeypatch.setattr(watchdog_runner, "отправить_телеграм", lambda *args: notifications.append(args))
    monkeypatch.setenv("TG_TOKEN", "synthetic-test-token")
    monkeypatch.setenv("WATCHDOG_NOTIFY_CHAT_ID", "42")
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history),
        "--run-script", str(run_script), "--now", "300", "--restart", "--notify",
    ])

    assert watchdog_runner.run_once(args) == 2
    assert history.read_text(encoding="utf-8") == "[90]"
    assert spawn == []
    assert reason in capsys.readouterr().out
    assert notifications and "Watchdog: пауза" in notifications[0][2]
    assert "Watchdog: перезапуск" not in notifications[0][2]


def test_updater_recovery_marker_suppresses_watchdog_restart(tmp_path: Path, monkeypatch, capsys):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    run_script = tmp_path / "run_bot.ps1"
    recovery_marker = tmp_path / ".bot_update_recovery_required"
    run_script.write_text("# isolated test stub", encoding="utf-8")
    heartbeat.write_text('{"timestamp":100,"pid":1234,"revision":"abc"}', encoding="utf-8")
    history.write_text("[90]", encoding="utf-8")
    recovery_marker.write_text("manual recovery required", encoding="utf-8")
    _pretend_windows(monkeypatch)
    monkeypatch.setattr(
        watchdog_runner, "_python_bot_mutex_state",
        lambda: (_ for _ in ()).throw(AssertionError("recovery marker must pause before mutex probing")),
    )
    monkeypatch.setattr(
        watchdog_runner.subprocess, "Popen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("recovery marker must block process launch")),
    )
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history),
        "--run-script", str(run_script), "--recovery-marker", str(recovery_marker),
        "--now", "300", "--restart",
    ])

    assert watchdog_runner.run_once(args) == 2
    assert history.read_text(encoding="utf-8") == "[90]"
    assert "требуется ручное восстановление" in capsys.readouterr().out


@pytest.mark.parametrize(
    "payload",
    (
        '{"admin_id":"101","admin_id":"202"}',
        '{"admin_id":0}',
        '{"admin_id":-1}',
        '{"admin_id":true}',
        '{"admin_id":"not-a-chat"}',
        '[{"admin_id":"101"}]',
    ),
)
def test_watchdog_admin_chat_id_rejects_invalid_or_ambiguous_state(tmp_path: Path, payload):
    state = tmp_path / "vouchers.json"
    state.write_text(payload, encoding="utf-8")
    assert watchdog_runner._watchdog_admin_chat_id(state) == ""


def test_watchdog_admin_chat_id_rejects_oversized_state_without_rewriting_it(tmp_path: Path):
    state = tmp_path / "vouchers.json"
    payload = '{"admin_id":"101","padding":"' + ("x" * watchdog_runner.ADMIN_STATE_MAX_BYTES) + '"}'
    state.write_text(payload, encoding="utf-8")
    before = state.read_bytes()

    assert watchdog_runner._watchdog_admin_chat_id(state) == ""
    assert state.read_bytes() == before


def test_watchdog_notification_uses_explicit_chat_id_before_local_admin_state(tmp_path: Path, monkeypatch):
    heartbeat = tmp_path / "heartbeat.json"
    history = tmp_path / "history.json"
    admin_state = tmp_path / "vouchers.json"
    записать_heartbeat(heartbeat, revision="abc", timestamp=100)
    admin_state.write_text('{"admin_id":"101"}', encoding="utf-8")
    notifications = []
    monkeypatch.setattr(watchdog_runner, "ADMIN_STATE_FILE", admin_state)
    monkeypatch.setattr(watchdog_runner, "отправить_телеграм", lambda *args: notifications.append(args))
    monkeypatch.setenv("TG_TOKEN", "synthetic-test-token")
    monkeypatch.setenv("WATCHDOG_NOTIFY_CHAT_ID", "202")
    args = watchdog_runner.parser().parse_args([
        "--heartbeat", str(heartbeat), "--history", str(history), "--now", "300", "--notify",
    ])

    assert watchdog_runner.run_once(args) == 0
    assert len(notifications) == 1
    assert notifications[0][1] == "202"
