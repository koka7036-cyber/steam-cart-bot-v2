import ast
import ctypes
from ctypes import wintypes
import multiprocessing
import os
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from runtime_paths import resolve_runtime_paths, runtime_instance_mutex_name


def test_runtime_paths_are_based_on_script_not_current_directory(tmp_path, monkeypatch):
    project = tmp_path / "folder with spaces" / "bot"
    project.mkdir(parents=True)
    script = project / "bot.py"
    script.write_text("# test fixture", encoding="utf-8")
    elsewhere = tmp_path / "unrelated-working-directory"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    base_dir, data_dir = resolve_runtime_paths(script)

    assert base_dir == project.resolve()
    assert data_dir == project.resolve()
    assert (data_dir / "vouchers.json").parent == project.resolve()


def test_moving_complete_folder_keeps_default_data_location(tmp_path):
    original = tmp_path / "before move" / "bot"
    original.mkdir(parents=True)
    script = original / "bot.py"
    script.write_text("# test fixture", encoding="utf-8")
    (original / "vouchers.json").write_text("[]", encoding="utf-8")

    moved = tmp_path / "after move" / "bot"
    moved.parent.mkdir(parents=True)
    original.rename(moved)

    base_dir, data_dir = resolve_runtime_paths(moved / "bot.py")

    assert base_dir == moved.resolve()
    assert data_dir == moved.resolve()
    assert (data_dir / "vouchers.json").read_text(encoding="utf-8") == "[]"


def test_configured_data_directory_is_respected(tmp_path):
    project = tmp_path / "bot"
    project.mkdir()
    configured = tmp_path / "separate data" / "cardbot"

    base_dir, data_dir = resolve_runtime_paths(project / "bot.py", configured)

    assert base_dir == project.resolve()
    assert data_dir == configured.resolve()
    assert data_dir.is_dir()


def test_runtime_instance_mutex_is_machine_wide_and_scoped_to_data_directory(tmp_path):
    runtime = tmp_path / "shared runtime"
    equivalent_runtime = runtime / "." / "data"
    runtime.mkdir()
    (runtime / "data").mkdir()
    separate_runtime = tmp_path / "other runtime"

    mutex_name = runtime_instance_mutex_name(runtime / "data")

    assert mutex_name.startswith("Global\\CardBotPythonTelegramPolling-")
    assert mutex_name == runtime_instance_mutex_name(equivalent_runtime)
    assert mutex_name != runtime_instance_mutex_name(separate_runtime)

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8-sig"
    )
    module = ast.parse(source)
    acquire = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "acquire_python_instance_mutex"
    )
    calls = [
        node for node in ast.walk(acquire)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "runtime_instance_mutex_name"
    ]
    assert len(calls) == 1
    assert calls[0].args[0].id == "DATA_DIR"
    startup_index = next(
        index for index, node in enumerate(module.body)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_instance_mutex" for target in node.targets)
    )
    startup_try_index = next(
        index for index in range(startup_index + 1, len(module.body))
        if isinstance(module.body[index], ast.Try)
    )
    startup = compile(
        ast.Module(body=module.body[startup_index:startup_try_index + 1], type_ignores=[]),
        "bot.py",
        "exec",
    )
    events = []
    worker = Mock()
    worker.start.side_effect = lambda: events.append("start")
    worker.is_alive.return_value = False
    thread_factory = Mock(return_value=worker)
    handle = object()
    acquire_mutex = Mock(side_effect=lambda: events.append("acquire") or handle)
    namespace = {
        "SHARED_DATA_LOCK": __import__("contextlib").nullcontext(),
        "os": SimpleNamespace(path=SimpleNamespace(lexists=lambda path: True)),
        "DB_FILE": "vouchers.json",
        "FP_ORDERS_FILE": "funpay_orders.json",
        "acquire_python_instance_mutex": acquire_mutex,
        "threading": SimpleNamespace(Event=Mock(), Thread=thread_factory),
        "funpay_background_worker": Mock(),
        "start_playerok_monitor": Mock(),
        "bot": SimpleNamespace(infinity_polling=Mock(), get_me=lambda: SimpleNamespace(username="mock")),
        "restart_requested": False,
        "stop_accepting_delivery_transports": Mock(),
        "wait_for_delivery_transports": Mock(),
        "release_python_instance_mutex": Mock(),
        "logging": Mock(),
    }

    exec(startup, namespace)

    assert events == ["acquire", "start"]
    thread_factory.assert_called_once_with(
        target=namespace["funpay_background_worker"], daemon=True
    )
    namespace["release_python_instance_mutex"].assert_called_once_with(handle)

    events.clear()
    thread_factory.reset_mock()
    acquire_mutex.side_effect = lambda: events.append("acquire") or None
    with pytest.raises(SystemExit) as exc_info:
        exec(startup, namespace)
    assert exc_info.value.code == 23
    assert events == ["acquire"]
    thread_factory.assert_not_called()


def _isolated_instance_mutex_functions():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8-sig"
    )
    module = ast.parse(source)
    functions = [
        node for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {
            "acquire_python_instance_mutex",
            "release_python_instance_mutex",
        }
    ]
    namespace = {
        "DATA_DIR": "C:\\CardBotTestData",
        "runtime_instance_mutex_name": lambda path: (
            "Global\\CardBotPythonTelegramPolling-test"
        ),
    }
    exec(
        compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"),
        namespace,
    )
    return namespace


class _ApiFunction:
    def __init__(self, callback):
        self.callback = callback

    def __call__(self, *args):
        return self.callback(*args)


def _mock_windows_api(monkeypatch, *, create_result, create_error=0, release_result=True):
    error_code = [0]
    calls = []

    def create_mutex(_security, initial_owner, name):
        calls.append(("create", initial_owner, name))
        error_code[0] = create_error
        return create_result

    def release_mutex(handle):
        calls.append(("release", handle))
        error_code[0] = 5 if not release_result else 0
        return release_result

    def close_handle(handle):
        calls.append(("close", handle))
        return True

    kernel32 = type(
        "Kernel32",
        (),
        {
            "CreateMutexW": _ApiFunction(create_mutex),
            "ReleaseMutex": _ApiFunction(release_mutex),
            "CloseHandle": _ApiFunction(close_handle),
        },
    )()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_args, **_kwargs: kernel32, raising=False)
    monkeypatch.setattr(ctypes, "set_last_error", lambda value: error_code.__setitem__(0, value), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: error_code[0], raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda code: OSError(code, "mock Windows error"), raising=False)
    return calls


def test_instance_mutex_creation_fails_closed_for_access_denied_and_other_errors(monkeypatch):
    functions = _isolated_instance_mutex_functions()
    for error_code in (5, 6):
        calls = _mock_windows_api(
            monkeypatch, create_result=None, create_error=error_code
        )

        with pytest.raises(OSError) as exc_info:
            functions["acquire_python_instance_mutex"]()

        assert exc_info.value.errno == error_code
        assert [call[0] for call in calls] == ["create"]


def test_existing_instance_mutex_handle_is_closed_and_rejected(monkeypatch):
    functions = _isolated_instance_mutex_functions()
    calls = _mock_windows_api(
        monkeypatch, create_result=1234, create_error=183
    )

    assert functions["acquire_python_instance_mutex"]() is None
    assert [call[0] for call in calls] == ["create", "close"]


def test_instance_mutex_is_released_before_its_handle_is_closed(monkeypatch):
    functions = _isolated_instance_mutex_functions()
    calls = _mock_windows_api(monkeypatch, create_result=1234)

    functions["release_python_instance_mutex"](1234)

    assert calls == [("release", 1234), ("close", 1234)]


def test_instance_mutex_release_failure_still_closes_handle_and_surfaces_error(monkeypatch):
    functions = _isolated_instance_mutex_functions()
    calls = _mock_windows_api(
        monkeypatch, create_result=1234, release_result=False
    )

    with pytest.raises(OSError) as exc_info:
        functions["release_python_instance_mutex"](1234)

    assert exc_info.value.errno == 5
    assert [call[0] for call in calls] == ["release", "close"]


def _native_global_mutex_worker(name, ready, release, result_queue):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    create_mutex.restype = wintypes.HANDLE
    release_mutex = kernel32.ReleaseMutex
    release_mutex.argtypes = [wintypes.HANDLE]
    release_mutex.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    ctypes.set_last_error(0)
    handle = create_mutex(None, True, name)
    error_code = ctypes.get_last_error()
    result_queue.put(("created" if handle and error_code != 183 else "exists", error_code))
    ready.set()
    if handle:
        release.wait(10)
        if error_code != 183:
            release_mutex(handle)
        close_handle(handle)


@pytest.mark.skipif(os.name != "nt", reason="Native named mutex test requires Windows.")
def test_two_processes_contend_for_one_global_windows_mutex():
    context = multiprocessing.get_context("spawn")
    name = f"Global\\CardBotMutexRegression-{uuid.uuid4().hex}"
    first_ready = context.Event()
    second_ready = context.Event()
    release_first = context.Event()
    release_second = context.Event()
    release_second.set()
    results = context.Queue()
    first = context.Process(
        target=_native_global_mutex_worker,
        args=(name, first_ready, release_first, results),
    )
    second = context.Process(
        target=_native_global_mutex_worker,
        args=(name, second_ready, release_second, results),
    )
    first.start()
    try:
        assert first_ready.wait(10)
        assert results.get(timeout=3)[0] == "created"
        second.start()
        assert second_ready.wait(10)
        second_result = results.get(timeout=3)
        assert second_result == ("exists", 183)
    finally:
        release_first.set()
        first.join(10)
        if first.is_alive():
            first.terminate()
            first.join()
        if second.pid is not None:
            second.join(10)
            if second.is_alive():
                second.terminate()
                second.join()


@pytest.mark.skipif(os.name != "nt", reason="Native named mutex test requires Windows.")
def test_windows_releases_instance_mutex_after_owner_process_terminates():
    context = multiprocessing.get_context("spawn")
    name = f"Global\\CardBotMutexCrashRegression-{uuid.uuid4().hex}"
    ready = context.Event()
    release = context.Event()
    results = context.Queue()
    owner = context.Process(
        target=_native_global_mutex_worker,
        args=(name, ready, release, results),
    )
    owner.start()
    try:
        assert ready.wait(10)
        assert results.get(timeout=3)[0] == "created"
        owner.terminate()
        owner.join(10)
        assert not owner.is_alive()

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_mutex = kernel32.CreateMutexW
        create_mutex.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        create_mutex.restype = wintypes.HANDLE
        release_mutex = kernel32.ReleaseMutex
        release_mutex.argtypes = [wintypes.HANDLE]
        release_mutex.restype = wintypes.BOOL
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [wintypes.HANDLE]
        close_handle.restype = wintypes.BOOL

        ctypes.set_last_error(0)
        handle = create_mutex(None, True, name)
        error_code = ctypes.get_last_error()
        assert handle
        assert error_code != 183
        assert release_mutex(handle)
        assert close_handle(handle)
    finally:
        if owner.is_alive():
            owner.terminate()
            owner.join()
