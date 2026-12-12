import pytest

from runtime.process_guards import acquire_store_snapshot_guard
from watchdog_model import (
    актуальные_перезапуски,
    прочитать_историю_перезапусков,
    записать_историю_перезапусков,
)


def test_restart_history_is_atomic_and_windowed(tmp_path):
    path = tmp_path / "runtime" / "restarts.json"
    записать_историю_перезапусков(path, (1, 100, 950))
    assert прочитать_историю_перезапусков(path) == (1.0, 100.0, 950.0)
    assert актуальные_перезапуски((1, 100, 950), сейчас=1000, окно_сек=900) == (100.0, 950.0)


def test_restart_history_writer_refuses_active_store_snapshot(tmp_path):
    path = tmp_path / "watchdog_restarts.json"
    записать_историю_перезапусков(path, (1, 2))
    snapshot_guard = acquire_store_snapshot_guard(tmp_path)
    assert snapshot_guard is not None
    with snapshot_guard:
        with pytest.raises(OSError, match="снимок магазина"):
            записать_историю_перезапусков(path, (1, 2, 3))
    assert прочитать_историю_перезапусков(path) == (1.0, 2.0)


@pytest.mark.parametrize("timestamp", [float("nan"), float("inf"), float("-inf")])
def test_restart_history_writer_rejects_non_finite_timestamps(tmp_path, timestamp):
    with pytest.raises(ValueError, match="конечным"):
        записать_историю_перезапусков(tmp_path / "history.json", (timestamp,))
