from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from runtime.store_operation_gate import StoreOperationGate


def test_snapshot_waits_for_current_operation_and_delays_new_one():
    gate = StoreOperationGate()
    entered = Event()
    finish = Event()
    paused = Event()
    resume = Event()
    new_attempt = Event()
    new_entered = Event()

    def operation():
        with gate.operation():
            entered.set()
            assert finish.wait(3)

    def snapshot():
        with gate.pause(timeout=3):
            paused.set()
            assert resume.wait(3)

    def new_operation():
        new_attempt.set()
        with gate.operation():
            new_entered.set()

    with ThreadPoolExecutor(max_workers=3) as pool:
        current = pool.submit(operation)
        assert entered.wait(1)
        backup = pool.submit(snapshot)
        try:
            assert not paused.wait(0.05)
            finish.set()
            assert paused.wait(1)
            later = pool.submit(new_operation)
            assert new_attempt.wait(1)
            assert not new_entered.wait(0.05)
        finally:
            finish.set()
            resume.set()
        current.result(timeout=3)
        backup.result(timeout=3)
        later.result(timeout=3)
        assert new_entered.is_set()


def test_pause_timeout_and_capture_failure_release_gate():
    gate = StoreOperationGate()
    with gate.operation():
        with pytest.raises(TimeoutError):
            with gate.pause(timeout=0):
                pytest.fail("Пауза получена при активной записи")

    with pytest.raises(RuntimeError, match="тестовый сбой"):
        with gate.pause(timeout=0):
            raise RuntimeError("тестовый сбой")

    with gate.pause(timeout=0):
        pass
