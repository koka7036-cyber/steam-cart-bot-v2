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
