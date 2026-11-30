from watchdog_model import (
    актуальные_перезапуски,
    прочитать_историю_перезапусков,
    записать_историю_перезапусков,
)
import pytest


def test_restart_history_is_atomic_and_windowed(tmp_path):
    path = tmp_path / "runtime" / "restarts.json"
    записать_историю_перезапусков(path, (1, 100, 950))
    assert прочитать_историю_перезапусков(path) == (1.0, 100.0, 950.0)
    assert актуальные_перезапуски((1, 100, 950), сейчас=1000, окно_сек=900) == (100.0, 950.0)


@pytest.mark.parametrize("timestamp", [float("nan"), float("inf"), float("-inf")])
def test_restart_history_writer_rejects_non_finite_timestamps(tmp_path, timestamp):
    with pytest.raises(ValueError, match="конечным"):
        записать_историю_перезапусков(tmp_path / "history.json", (timestamp,))
