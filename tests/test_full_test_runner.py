"""Проверки изоляции и отчётности полного прогона без внешней сети."""
import json
from pathlib import Path
import subprocess
import sys

from scripts.full_test import (
    isolated_environment, junit_summary, sdk_skip_modules, skip_is_explained,
)


def test_environment_does_not_inherit_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYEROK_API_KEY", "synthetic-secret")
    monkeypatch.setenv("HTTPS_PROXY", "synthetic-proxy")
    env = isolated_environment(tmp_path)
    assert "PLAYEROK_API_KEY" not in env and "HTTPS_PROXY" not in env
    assert env["CARDBOT_DATA_DIR"] == str(tmp_path / "data")
    assert env["DASHBOARD_BROWSER_TESTS"] == "1"


def test_network_guard_blocks_external_and_allows_loopback(tmp_path):
    env = isolated_environment(tmp_path)
    code = """
import socket
from sitecustomize import ACTIVE
assert ACTIVE
sock = socket.socket()
sock.bind(('127.0.0.1', 0))
sock.listen()
client = socket.create_connection(sock.getsockname(), timeout=2)
client.close()
sock.close()
try:
    socket.getaddrinfo('example.invalid', 443)
except PermissionError:
    pass
else:
    raise AssertionError('external DNS was not blocked')
"""
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "network-denied.log").read_text(encoding="ascii") == "dns\n"


def test_junit_reports_skips_and_rejects_broken_xml(tmp_path):
    path = tmp_path / "report.xml"
    path.write_text('<testsuite><testcase classname="tests.test_playerok_key_client" name="test_key">'
                    '<skipped message="could not import \'PyPlayerokAPI\'"/>'
                    '</testcase></testsuite>', encoding="utf-8")
    summary = junit_summary(path)
    assert summary["total"] == 1
    assert sdk_skip_modules(summary["skips"]) == ["tests/test_playerok_key_client.py"]
    path.write_text("<broken", encoding="utf-8")
    assert "error" in junit_summary(path)


def test_skip_policy_distinguishes_environment_from_missing_browser():
    assert skip_is_explained("tests.test_asf_lifecycle_integration", "официальный ASF")
    assert skip_is_explained("tests.test_dashboard_systemd_unit", "Требуется systemd-analyze на Linux", "win32")
    assert not skip_is_explained("tests.test_dashboard_browser", "Chromium Playwright не установлен", "win32")
    assert not skip_is_explained("tests.test_unknown", "неожиданная причина", "win32")
