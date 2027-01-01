import hashlib
import os
import subprocess
import sys
import time

import pytest

from services import asf_windows_host
from services.asf_windows_host import WindowsAsfProcessHost, request_console_shutdown


def _hosted_windows_runner(environment):
    return (environment.get("GITHUB_ACTIONS") == "true"
            and environment.get("RUNNER_ENVIRONMENT") == "github-hosted")


@pytest.mark.parametrize(("environment", "hosted"), [
    ({}, False),
    ({"GITHUB_ACTIONS": "true"}, False),
    ({"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "self-hosted"}, False),
    ({"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted"}, True),
])
def test_console_skip_requires_confirmed_hosted_runner(environment, hosted):
    assert _hosted_windows_runner(environment) is hosted


def test_asf_child_environment_keeps_runtime_paths_and_drops_store_secrets():
    environment = asf_windows_host._environment_for_asf({
        "SystemRoot": r"C:\Windows",
        "Path": r"C:\Windows\System32",
        "DOTNET_ROOT": r"C:\Program Files\dotnet",
        "LOCALAPPDATA": r"C:\Users\test\AppData\Local",
        "APPDATA": r"C:\Users\test\AppData\Roaming",
        "TG_TOKEN": "synthetic-telegram-token",
        "STEAM_PASSWORD": "synthetic-steam-password",
        "PLAYEROK_TOKEN": "synthetic-playerok-token",
        "SUPPLIER_GENGINE_TOKEN": "synthetic-supplier-token",
        "ASF_IPC_PROFILE_MAIN_PASSWORD": "synthetic-asf-password",
        "AZURE_CLIENT_SECRET": "synthetic-cloud-secret",
        "SCM_UPDATE_PRIVATE_KEY": "synthetic-signing-key",
        "STEAM_CART_DATA_DIR": r"C:\CardBot",
    })

    assert environment == {
        "SystemRoot": r"C:\Windows",
        "Path": r"C:\Windows\System32",
        "DOTNET_ROOT": r"C:\Program Files\dotnet",
        "LOCALAPPDATA": r"C:\Users\test\AppData\Local",
        "APPDATA": r"C:\Users\test\AppData\Roaming",
    }


def test_process_detection_distinguishes_work_directories_for_same_or_other_binary(tmp_path):
    binary = tmp_path / "ArchiSteamFarm.exe"
    other_binary = tmp_path / "other.exe"
    binary.touch()
    other_binary.touch()
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    for executable in (binary, other_binary):
        rows = [{"path": str(executable), "command": "synthetic"}]
        args = lambda _command: [str(executable), "--path", str(first)]
        asf_windows_host._check_other_instances(rows, second, args)
        with pytest.raises(RuntimeError, match="уже работает"):
            asf_windows_host._check_other_instances(rows, first, args)


@pytest.mark.parametrize("arguments", [[], ["exe"], ["exe", "--path", "relative"],
                                       ["exe", "--other", "relative"]])
def test_process_detection_rejects_ambiguous_arguments(tmp_path, arguments):
    binary = tmp_path / "ArchiSteamFarm.exe"
    binary.touch()
    with pytest.raises(RuntimeError, match="не определён однозначно"):
        asf_windows_host._check_other_instances(
            [{"path": str(binary), "command": "synthetic"}], tmp_path, lambda _: arguments,
        )


def test_process_detection_rejects_hidden_process_path(tmp_path):
    with pytest.raises(RuntimeError, match="Путь работающего процесса"):
        asf_windows_host._check_other_instances([{"path": None, "command": None}], tmp_path, list)


def test_process_detection_rejects_missing_command_or_mismatched_executable(tmp_path):
    binary = tmp_path / "ArchiSteamFarm.exe"
    other = tmp_path / "other.exe"
    binary.touch()
    other.touch()
    with pytest.raises(RuntimeError, match="Аргументы.*не определены"):
        asf_windows_host._check_other_instances([{"path": str(binary), "command": None}], tmp_path, list)
    with pytest.raises(RuntimeError, match="не подтверждён"):
        asf_windows_host._check_other_instances(
            [{"path": str(binary), "command": "synthetic"}], tmp_path,
            lambda _: [str(other), "--path", str(tmp_path)],
        )


@pytest.mark.skipif(os.name != "nt", reason="Нужен Windows CommandLineToArgvW")
def test_windows_argument_parser_handles_quoted_paths():
    command = '"C:\\Program Files\\ArchiSteamFarm.exe" --path "C:\\ASF profiles\\one"'
    assert asf_windows_host._windows_arguments(command) == [
        r"C:\Program Files\ArchiSteamFarm.exe", "--path", r"C:\ASF profiles\one",
    ]


@pytest.mark.skipif(os.name != "nt", reason="Нужна файловая система Windows")
def test_host_rejects_replaced_binary_and_unowned_process(tmp_path, monkeypatch):
    executable = tmp_path / "ArchiSteamFarm.exe"
    executable.write_bytes(b"synthetic executable")
    host = WindowsAsfProcessHost(executable, tmp_path, hashlib.sha256(executable.read_bytes()).hexdigest())
    def unknown_process(_path):
        raise RuntimeError("Не удалось проверить процессы ASF.")

    monkeypatch.setattr(asf_windows_host, "_check_running_instances", unknown_process)
    with pytest.raises(RuntimeError, match="проверить процессы"):
        host.inspect()
    executable.write_bytes(b"changed")
    with pytest.raises(ValueError, match="зарегистрированной сборкой"):
        host.inspect()


@pytest.mark.skipif(os.name != "nt", reason="Нужна файловая система Windows")
def test_host_starts_asf_in_a_visible_separate_console(tmp_path, monkeypatch):
    executable = tmp_path / "ArchiSteamFarm.exe"
    executable.write_bytes(b"synthetic executable")
    profile = tmp_path / "profile"
    profile.mkdir()
    binary_id = hashlib.sha256(executable.read_bytes()).hexdigest()
    host = WindowsAsfProcessHost(executable, profile, binary_id)
    monkeypatch.setattr(asf_windows_host, "_check_running_instances", lambda _path: None)
    captured = {}

    class FakeChild:
        pid = 43210

        def poll(self):
            return None

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return FakeChild()

    monkeypatch.setattr(asf_windows_host.subprocess, "Popen", fake_popen)
    host.start(binary_id)

    assert captured["command"] == [str(executable), "--path", str(profile)]
    assert captured["kwargs"]["cwd"] == profile
    assert captured["kwargs"]["creationflags"] == subprocess.CREATE_NEW_CONSOLE
    assert captured["kwargs"]["env"] == asf_windows_host._environment_for_asf()
    assert "startupinfo" not in captured["kwargs"]


@pytest.mark.skipif(os.name != "nt", reason="Нужна консоль Windows")
@pytest.mark.skipif(
    _hosted_windows_runner(os.environ),
    reason="Hosted runner не поддерживает стабильный отдельный Windows-console shutdown; контракт проверяется fake-тестом.",
)
def test_shutdown_sends_cancel_only_to_isolated_console_child(tmp_path):
    ready = tmp_path / "ready"
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    worker = subprocess.Popen(
        # Windows venv запускает базовый Python через отдельный процесс-обёртку.
        # Для проверки состава консоли нужен один собственный процесс.
        [getattr(sys, "_base_executable", sys.executable), "-c",
         "import pathlib,signal,sys,time; "
         "signal.signal(signal.SIGINT, lambda *_: sys.exit(0)); "
         "pathlib.Path(sys.argv[1]).touch(); "
         "exec('while True: time.sleep(0.05)')", str(ready)],
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=startup,
    )
    try:
        deadline = time.monotonic() + 8
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready.exists()
        request_console_shutdown(worker, timeout=10)
        assert worker.returncode == 0
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=5)


def test_shutdown_targets_only_owned_console_child(monkeypatch):
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    captured = {}

    class FakeChild:
        pid = 43210
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, *, timeout):
            captured["wait_timeout"] = timeout
            self.returncode = 0
            return self.returncode

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    child = FakeChild()

    request_console_shutdown(child, timeout=7)

    assert child.returncode == 0
    assert captured["wait_timeout"] == 7
    assert captured["command"][-2:] == ["-Command", asf_windows_host._SIGNAL]
    assert captured["kwargs"]["env"]["STEAM_CART_ASF_OWNED_PID"] == str(child.pid)
    assert "TG_TOKEN" not in captured["kwargs"]["env"]
    assert captured["kwargs"]["check"] is True
    assert captured["kwargs"]["timeout"] == 7


def test_shutdown_accepts_clean_child_exit_if_console_helper_reports_error(monkeypatch):
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)

    class CleanlyStoppedChild:
        pid = 43210
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, *, timeout):
            assert timeout == 7
            self.returncode = 0
            return self.returncode

    def failed_helper(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, "powershell")

    monkeypatch.setattr(subprocess, "run", failed_helper)
    child = CleanlyStoppedChild()

    request_console_shutdown(child, timeout=7)

    assert child.returncode == 0


def test_shutdown_rejects_nonzero_child_exit_if_console_helper_reports_error(monkeypatch):
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)

    class FailedChild:
        pid = 43210
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, *, timeout):
            assert timeout == 7
            self.returncode = 1
            return self.returncode

    def failed_helper(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, "powershell")

    monkeypatch.setattr(subprocess, "run", failed_helper)

    with pytest.raises(RuntimeError, match="не подтверждена"):
        request_console_shutdown(FailedChild(), timeout=7)
