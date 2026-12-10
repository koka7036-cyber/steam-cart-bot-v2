import hashlib
import os
import subprocess
import sys
import time

import pytest

from services import asf_windows_host
from services.asf_windows_host import WindowsAsfProcessHost, request_console_shutdown


@pytest.mark.skipif(os.name != "nt", reason="Нужна файловая система Windows")
def test_host_rejects_replaced_binary_and_unowned_process(tmp_path, monkeypatch):
    executable = tmp_path / "ArchiSteamFarm.exe"
    executable.write_bytes(b"synthetic executable")
    host = WindowsAsfProcessHost(executable, tmp_path, hashlib.sha256(executable.read_bytes()).hexdigest())
    monkeypatch.setattr(asf_windows_host, "read_asf_installations", lambda _path: {
        "проверено": True, "установки": [{"состояние": "запущен"}],
    })
    with pytest.raises(RuntimeError, match="незарегистрированного процесса"):
        host.inspect()
    executable.write_bytes(b"changed")
    with pytest.raises(ValueError, match="зарегистрированной сборкой"):
        host.inspect()


@pytest.mark.skipif(os.name != "nt", reason="Нужна консоль Windows")
def test_shutdown_sends_cancel_only_to_isolated_console_child(tmp_path):
    ready = tmp_path / "ready"
    worker = subprocess.Popen(
        [sys.executable, "-c",
         "import pathlib,signal,sys,time; "
         "signal.signal(signal.SIGINT, lambda *_: sys.exit(0)); "
         "pathlib.Path(sys.argv[1]).touch(); "
         "exec('while True: time.sleep(0.05)')", str(ready)],
        creationflags=subprocess.CREATE_NEW_CONSOLE,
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
