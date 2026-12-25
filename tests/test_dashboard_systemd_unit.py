"""Проверки шаблона службы без установки и запуска systemd."""
import configparser
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


UNIT = Path(__file__).resolve().parents[1] / "deploy/systemd/steam-cart-dashboard.service"


def test_unit_starts_only_headless_dashboard_with_credential():
    config = configparser.ConfigParser(interpolation=None)
    config.read(UNIT, encoding="utf-8")
    service = config["Service"]
    command = service["ExecStart"]
    assert "run_dashboard.py --local" in command
    assert "--require-port" in command and "--no-browser" in command
    assert "--token-file %d/steam-cart-dashboard-token" in command
    assert "steam-cart-dashboard-token:" in service["LoadCredential"]
    assert service["ProtectSystem"] == "strict"
    assert service["NoNewPrivileges"] == "yes"
    assert service["PrivateUsers"] == "yes"
    assert service["Type"] == "notify" and service["NotifyAccess"] == "main"
    assert service["WatchdogSec"] == "30s" and service["LimitCORE"] == "0"
    assert "bot.py" not in command and "--asf-instances" not in command
    assert "Environment" not in service or "TOKEN" not in service["Environment"].upper()


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("systemd-analyze"),
                    reason="Требуется systemd-analyze на Linux")
def test_systemd_parser_accepts_unit(tmp_path):
    text = UNIT.read_text(encoding="utf-8")
    text = text.replace("%h/steam-cart-bot-v2/.venv/bin/python", sys.executable)
    text = text.replace("WorkingDirectory=%h/steam-cart-bot-v2", f"WorkingDirectory={tmp_path}")
    unit = tmp_path / UNIT.name
    unit.write_text(text, encoding="utf-8")
    result = subprocess.run(["systemd-analyze", "verify", str(unit)], capture_output=True,
                            text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
