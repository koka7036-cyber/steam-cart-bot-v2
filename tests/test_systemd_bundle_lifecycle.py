"""Проверка комплекта systemd и запуска панели без системных служб."""
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid

import pytest


ROOT = Path(__file__).resolve().parents[1]
UNITS = ROOT / "deploy/systemd"
LINUX = sys.platform == "linux"


@pytest.mark.skipif(not LINUX, reason="Требуется Linux")
def test_systemd_analyzes_dashboard_backup_and_timer(tmp_path):
    if not shutil.which("systemd-analyze"):
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail("На проверочном Linux-сервере отсутствует systemd-analyze")
        pytest.skip("Требуется systemd-analyze")
    credentials = tmp_path / "var/credentials"
    credentials.mkdir(parents=True)
    (credentials / "dashboard-token").write_text("synthetic", encoding="utf-8")
    (credentials / "runtime-backup.cred").write_bytes(b"synthetic")
    units = []
    for name in ("steam-cart-dashboard.service", "steam-cart-runtime-backup.service",
                 "steam-cart-runtime-backup.timer"):
        text = (UNITS / name).read_text(encoding="utf-8")
        text = text.replace("%h/steam-cart-bot-v2/.venv/bin/python", sys.executable)
        text = text.replace("%h/steam-cart-bot-v2", str(tmp_path))
        target = tmp_path / name
        target.write_text(text, encoding="utf-8")
        units.append(str(target))
    result = subprocess.run(["systemd-analyze", "verify", "--man=no", *units],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
    assert "Unknown key" not in result.stderr
    assert "Failed to parse" not in result.stderr


@pytest.mark.skipif(not LINUX, reason="Требуется Linux Unix datagram")
def test_dashboard_process_notifies_ready_and_watchdog(tmp_path):
    data = tmp_path / "synthetic-store"
    data.mkdir()
    token = tmp_path / "token"
    token.write_text("synthetic-test-token-" + "x" * 32, encoding="ascii")
    address = "scm-test-" + uuid.uuid4().hex
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(tmp_path),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "NOTIFY_SOCKET": "@" + address,
        "WATCHDOG_USEC": "2000000",
    }
    if "PYTHONPATH" in os.environ:
        environment["PYTHONPATH"] = os.environ["PYTHONPATH"]
    if "SCB_FULL_TEST_GUARD_LOG" in os.environ:
        environment["SCB_FULL_TEST_GUARD_LOG"] = os.environ["SCB_FULL_TEST_GUARD_LOG"]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.bind("\0" + address)
        receiver.settimeout(1)
        process = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "run_dashboard.py"), "--local",
             "--data-dir", str(data), "--token-file", str(token), "--port", "0", "--no-browser"],
            cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        try:
            messages = set()
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    messages.add(receiver.recv(1024))
                except socket.timeout:
                    continue
                if {b"READY=1", b"WATCHDOG=1"} <= messages:
                    break
            assert {b"READY=1", b"WATCHDOG=1"} <= messages, (
                f"Уведомления не получены, код процесса {process.poll()}, сообщения {messages}"
            )
            process.send_signal(signal.SIGINT)
            assert process.wait(timeout=8) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            process.stderr.close()
