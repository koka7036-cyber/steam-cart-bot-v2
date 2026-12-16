from contextlib import contextmanager
import subprocess
import sys
from threading import Event, Thread
import time

import pytest

from services.asf_lifecycle import AsfControlRegistry, AsfControlSession, AsfLifecycle, AsfSnapshot, ProcessIdentity


_PROCESS = ProcessIdentity(pid=101, created_at=1000)
_REUSED_PID = ProcessIdentity(pid=101, created_at=2000)


class FakeHost:
    def __init__(self, process=_PROCESS):
        self.snapshot = AsfSnapshot("binary-v1", process)
        self.calls = []
        self.keep_running = False

    def inspect(self):
        return self.snapshot

    def stop(self, expected):
        self.calls.append(("stop", expected))
        if not self.keep_running:
            self.snapshot = AsfSnapshot(self.snapshot.binary_id, None)

    def start(self, binary_id):
        self.calls.append(("start", binary_id))
        self.snapshot = AsfSnapshot(binary_id, _REUSED_PID)


@contextmanager
def _idle():
    yield True


def test_restart_stops_confirmed_process_then_starts_same_binary():
    host = FakeHost()
    lifecycle = AsfLifecycle(host, _idle)
    done = lifecycle.execute(lifecycle.preview("restart"), authorized=True)
    assert done == AsfSnapshot("binary-v1", _REUSED_PID)
    assert host.calls == [("stop", _PROCESS), ("start", "binary-v1")]


def test_restart_does_not_start_if_host_still_reports_process():
    host = FakeHost()
    host.keep_running = True
    lifecycle = AsfLifecycle(host, _idle)
    with pytest.raises(RuntimeError, match="Остановка ASF не подтверждена"):
        lifecycle.execute(lifecycle.preview("restart"), authorized=True)
    assert host.calls == [("stop", _PROCESS)]


def test_same_pid_with_new_creation_time_invalidates_confirmation():
    host = FakeHost()
    lifecycle = AsfLifecycle(host, _idle)
    preview = lifecycle.preview("stop")
    host.snapshot = AsfSnapshot("binary-v1", _REUSED_PID)
    with pytest.raises(RuntimeError, match="Состояние экземпляра ASF изменилось"):
        lifecycle.execute(preview, authorized=True)
    assert host.calls == []


def test_denied_or_unknown_maintenance_state_blocks_action():
    host = FakeHost(process=None)

    @contextmanager
    def unknown():
        yield None

    lifecycle = AsfLifecycle(host, unknown)
    confirmation = lifecycle.preview("start")
    with pytest.raises(PermissionError):
        lifecycle.execute(confirmation, authorized=False)
    with pytest.raises(RuntimeError, match="критических операций"):
        lifecycle.execute(confirmation, authorized=True)
    assert host.calls == []


def test_concurrent_confirmation_cannot_start_second_process():
    host = FakeHost(process=None)
    entered, release = Event(), Event()

    @contextmanager
    def held():
        entered.set()
        assert release.wait(5)
        yield True

    lifecycle = AsfLifecycle(host, held)
    confirmation = lifecycle.preview("start")
    results = []
    worker = Thread(target=lambda: results.append(lifecycle.execute(confirmation, authorized=True)))
    worker.start()
    try:
        assert entered.wait(5)
        with pytest.raises(RuntimeError, match="выполняется"):
            lifecycle.execute(confirmation, authorized=True)
    finally:
        release.set()
        worker.join(timeout=5)
    assert results == [AsfSnapshot("binary-v1", _REUSED_PID)]
    assert host.calls == [("start", "binary-v1")]


def test_confirmation_is_consumed_even_if_operation_fails():
    host = FakeHost()
    host.keep_running = True
    lifecycle = AsfLifecycle(host, _idle)
    confirmation = lifecycle.preview("restart")
    with pytest.raises(RuntimeError, match="Остановка ASF не подтверждена"):
        lifecycle.execute(confirmation, authorized=True)
    with pytest.raises(RuntimeError, match="новое подтверждение"):
        lifecycle.execute(confirmation, authorized=True)
    assert host.calls == [("stop", _PROCESS)]


def test_lifecycle_of_isolated_local_child_process():
    class ChildHost:
        child = None
        identity = None

        def inspect(self):
            process = self.identity if self.child is not None and self.child.poll() is None else None
            return AsfSnapshot("synthetic-child", process)

        def start(self, binary_id):
            assert binary_id == "synthetic-child"
            self.child = subprocess.Popen(
                [sys.executable, "-c", "import sys; sys.stdin.read()"],
                stdin=subprocess.PIPE,
            )
            self.identity = ProcessIdentity(self.child.pid, time.monotonic_ns())

        def stop(self, expected):
            assert expected == self.inspect().process
            self.child.stdin.close()
            self.child.wait(timeout=5)

    host = ChildHost()
    lifecycle = AsfLifecycle(host, _idle)
    try:
        first = lifecycle.execute(lifecycle.preview("start"), authorized=True)
        second = lifecycle.execute(lifecycle.preview("restart"), authorized=True)
        assert first.process and second.process and first.process != second.process
        stopped = lifecycle.execute(lifecycle.preview("stop"), authorized=True)
        assert stopped.process is None
    finally:
        if host.child is not None and host.child.poll() is None:
            host.child.kill()
            host.child.wait(timeout=5)


def test_control_session_invalidates_previous_token_and_consumes_current_token():
    host = FakeHost(process=None)
    session = AsfControlSession(AsfLifecycle(host, _idle), "Тестовый экземпляр")
    first = session({"действие": "start"})
    second = session({"действие": "start"})
    assert first["подтверждение"] != second["подтверждение"]
    with pytest.raises(ValueError, match="новое подтверждение"):
        session({"подтверждение": first["подтверждение"]})
    assert session({"подтверждение": second["подтверждение"]}) == {
        "состояние": "запущен",
        "готовность": "не проверена",
    }
    with pytest.raises(ValueError, match="новое подтверждение"):
        session({"подтверждение": second["подтверждение"]})
    assert host.calls == [("start", "binary-v1")]


def test_control_session_reports_stopped_process_without_claiming_readiness():
    host = FakeHost()
    session = AsfControlSession(AsfLifecycle(host, _idle), "Тестовый экземпляр")
    preview = session({"действие": "stop"})

    assert session({"подтверждение": preview["подтверждение"]}) == {
        "состояние": "остановлен",
        "готовность": "не проверена",
    }
    assert host.calls == [("stop", _PROCESS)]


def test_control_registry_keeps_confirmations_and_process_state_per_instance():
    primary_host = FakeHost(process=None)
    secondary_host = FakeHost(process=None)
    registry = AsfControlRegistry((
        ("primary", "Основной экземпляр", AsfControlSession(AsfLifecycle(primary_host, _idle), "Основной экземпляр")),
        ("secondary", "Резервный экземпляр", AsfControlSession(AsfLifecycle(secondary_host, _idle), "Резервный экземпляр")),
    ))

    first = registry({"экземпляр": "primary", "действие": "start"})
    second = registry({"экземпляр": "secondary", "действие": "start"})
    assert first["экземпляр"] == "Основной экземпляр"
    assert second["экземпляр"] == "Резервный экземпляр"

    with pytest.raises(ValueError, match="новое подтверждение"):
        registry({"экземпляр": "secondary", "подтверждение": first["подтверждение"]})

    result = registry({"экземпляр": "primary", "подтверждение": first["подтверждение"]})
    assert result["состояние"] == "запущен"
    assert primary_host.calls == [("start", "binary-v1")]
    assert secondary_host.calls == []

    result = registry({"экземпляр": "secondary", "подтверждение": second["подтверждение"]})
    assert result["состояние"] == "запущен"
    assert secondary_host.calls == [("start", "binary-v1")]
    assert registry.список_экземпляров() == (
        {"ид": "primary", "название": "Основной экземпляр"},
        {"ид": "secondary", "название": "Резервный экземпляр"},
    )


def test_control_registry_rejects_duplicate_or_malformed_instance_ids():
    session = AsfControlSession(AsfLifecycle(FakeHost(process=None), _idle), "Экземпляр")
    with pytest.raises(ValueError, match="повторяется"):
        AsfControlRegistry((("primary", "Первый", session), ("primary", "Второй", session)))
    with pytest.raises(ValueError, match="идентификатор"):
        AsfControlRegistry((("../primary", "Первый", session),))
