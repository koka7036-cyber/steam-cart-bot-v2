from pathlib import Path

import pytest

from watchdog_model import (
    ДействиеСторожа,
    СостояниеHeartbeat,
    оценить_сторожа,
    прочитать_heartbeat,
    оценить_выход_процесса,
)


def heartbeat(timestamp=100.0):
    return СостояниеHeartbeat(timestamp, 1234, "abc123")


def test_fresh_heartbeat_is_ok():
    result = оценить_сторожа(сейчас=150, heartbeat=heartbeat())
    assert result.действие == ДействиеСторожа.НЕТ


def test_stale_heartbeat_requests_bounded_restart():
    result = оценить_сторожа(сейчас=300, heartbeat=heartbeat())
    assert result.действие == ДействиеСторожа.ПЕРЕЗАПУСК


def test_missing_or_exhausted_heartbeat_pauses():
    assert оценить_сторожа(сейчас=1, heartbeat=None).действие == ДействиеСторожа.ПАУЗА
    assert оценить_сторожа(
        сейчас=300, heartbeat=heartbeat(), перезапусков_за_окно=3
    ).действие == ДействиеСторожа.ПАУЗА


def test_corrupt_heartbeat_fails_closed(tmp_path: Path):
    path = tmp_path / "heartbeat.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        прочитать_heartbeat(path)


@pytest.mark.parametrize(
    "contents",
    (
        '{"timestamp":100,"timestamp":200,"pid":1234,"revision":"abc"}',
        '{"timestamp":100,"pid":1234,"revision":"abc","nested":{"x":1,"x":2}}',
    ),
)
def test_duplicate_heartbeat_json_keys_fail_closed(tmp_path: Path, contents: str):
    path = tmp_path / "heartbeat.json"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="heartbeat.*повреждена"):
        прочитать_heartbeat(path)


@pytest.mark.parametrize("kind", ("heartbeat", "history"))
def test_watchdog_state_invalid_utf8_fails_closed(tmp_path: Path, kind: str):
    from watchdog_model import прочитать_историю_перезапусков

    path = tmp_path / f"{kind}.json"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError):
        if kind == "heartbeat":
            прочитать_heartbeat(path)
        else:
            прочитать_историю_перезапусков(path)


@pytest.mark.parametrize("kind", ("heartbeat", "history"))
def test_watchdog_state_oversize_fails_closed(tmp_path: Path, monkeypatch, kind: str):
    import watchdog_model

    path = tmp_path / f"{kind}.json"
    path.write_bytes(b" " * 9)
    monkeypatch.setattr(watchdog_model, "MAX_WATCHDOG_STATE_BYTES", 8)
    with pytest.raises(ValueError, match="недоступна или повреждена"):
        if kind == "heartbeat":
            прочитать_heartbeat(path)
        else:
            watchdog_model.прочитать_историю_перезапусков(path)


@pytest.mark.parametrize("timestamp", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_heartbeat_timestamp_fails_closed(tmp_path: Path, timestamp: str):
    path = tmp_path / "heartbeat.json"
    path.write_text(
        f'{{"timestamp":{timestamp},"pid":1234,"revision":"abc"}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="heartbeat"):
        прочитать_heartbeat(path)


@pytest.mark.parametrize("timestamp", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_restart_history_fails_closed(tmp_path: Path, timestamp: str):
    from watchdog_model import прочитать_историю_перезапусков

    path = tmp_path / "history.json"
    path.write_text(f"[{timestamp}]", encoding="utf-8")
    with pytest.raises(ValueError, match="история"):
        прочитать_историю_перезапусков(path)


def test_boolean_timestamps_are_rejected_as_corrupt(tmp_path: Path):
    from watchdog_model import прочитать_историю_перезапусков

    history = tmp_path / "history.json"
    history.write_text("[true]", encoding="utf-8")
    with pytest.raises(ValueError, match="история"):
        прочитать_историю_перезапусков(history)
    heartbeat_path = tmp_path / "heartbeat.json"
    heartbeat_path.write_text('{"timestamp":true,"pid":1234,"revision":"abc"}', encoding="utf-8")
    with pytest.raises(ValueError, match="heartbeat"):
        прочитать_heartbeat(heartbeat_path)


def test_unrepresentable_timestamps_are_reported_as_corrupt_data(tmp_path: Path):
    from watchdog_model import прочитать_историю_перезапусков

    history = tmp_path / "history.json"
    history.write_text("[" + ("9" * 400) + "]", encoding="utf-8")
    with pytest.raises(ValueError, match="история"):
        прочитать_историю_перезапусков(history)
    heartbeat_path = tmp_path / "heartbeat.json"
    heartbeat_path.write_text(
        '{"timestamp":' + ("9" * 400) + ',"pid":1234,"revision":"abc"}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="heartbeat"):
        прочитать_heartbeat(heartbeat_path)



def test_launcher_exit_codes_are_classified_without_restart():
    assert оценить_выход_процесса(0, сейчас=100).действие == ДействиеСторожа.НЕТ
    assert оценить_выход_процесса(42, сейчас=100).действие == ДействиеСторожа.НЕТ
    assert оценить_выход_процесса(1, сейчас=100).действие == ДействиеСторожа.ПЕРЕЗАПУСК
    assert оценить_выход_процесса(1, сейчас=100, история=(1, 2, 3)).действие == ДействиеСторожа.ПАУЗА
