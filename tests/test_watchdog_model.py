from pathlib import Path

import pytest

from watchdog_model import (
    ДействиеСторожа,
    СостояниеHeartbeat,
    оценить_сторожа,
    прочитать_heartbeat,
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

