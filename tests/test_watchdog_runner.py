from pathlib import Path

import watchdog_runner
from heartbeat import записать_heartbeat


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