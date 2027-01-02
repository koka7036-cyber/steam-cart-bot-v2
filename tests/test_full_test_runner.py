"""Проверки изоляции и отчётности полного прогона без внешней сети."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import full_test
from scripts.full_test_progress import safe_nodeid
from scripts.full_test import (
    isolated_environment, junit_summary, resolve_sdk_skips, sdk_skip_modules, skip_is_explained,
)


def test_entry_point_prints_russian_with_legacy_redirected_encoding():
    env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
    result = subprocess.run([sys.executable, str(Path(full_test.__file__)), "--help"],
                            env=env, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "Полный прогон" in result.stdout.decode("utf-8")


def test_environment_does_not_inherit_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYEROK_API_KEY", "synthetic-secret")
    monkeypatch.setenv("HTTPS_PROXY", "synthetic-proxy")
    monkeypatch.setenv("ProgramData", str(tmp_path / "system-data"))
    env = isolated_environment(tmp_path)
    assert "PLAYEROK_API_KEY" not in env and "HTTPS_PROXY" not in env
    assert env["CARDBOT_DATA_DIR"] == str(tmp_path / "data")
    assert env["DASHBOARD_BROWSER_TESTS"] == "1"
    assert env["SCB_TEST_BROWSER"] == "chromium"
    assert env["ProgramData"] == str(tmp_path / "system-data")
    if os.name == "nt":
        assert env["OS"] == "Windows_NT"


def test_environment_canonicalizes_profile_and_only_recognizes_hosted_windows(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path.parent)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "github-hosted")
    env = isolated_environment(Path(tmp_path.name))
    assert env["CARDBOT_DATA_DIR"] == str(tmp_path.resolve() / "data")
    assert (env.get("GITHUB_ACTIONS") == "true") is (os.name == "nt")
    monkeypatch.setenv("RUNNER_ENVIRONMENT", "self-hosted")
    env = isolated_environment(tmp_path)
    assert "GITHUB_ACTIONS" not in env and "RUNNER_ENVIRONMENT" not in env


def test_installer_uses_short_temp_without_changing_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(full_test.tempfile, "gettempdir", lambda: str(tmp_path / "short"))
    env = isolated_environment(tmp_path / "isolated")
    installer_env = full_test.windows_installer_environment(env)
    assert all(installer_env[key] == str(tmp_path / "short") for key in ("TEMP", "TMP", "TMPDIR"))
    assert installer_env["CARDBOT_DATA_DIR"] == env["CARDBOT_DATA_DIR"]
    assert env["TEMP"] != installer_env["TEMP"]


def test_failed_pytest_diagnostics_omit_raw_output_and_paths(tmp_path):
    log = tmp_path / "pytest.log"
    log.write_text('tests\\test_example.py .... [ 12%]\nsecret-token=private\n'
                   'Timeout (0:02:00)!\n'
                   '  File "C:\\Users\\private\\socket.py", line 42 in read\n'
                   '  secret source text\n', encoding="utf-8")
    result = full_test.pytest_failure_diagnostics(log)
    assert result == {"last_module": "tests/test_example.py", "timeout": True,
                      "frames": [{"file": "socket.py", "line": 42, "function": "read"}]}
    assert "private" not in json.dumps(result) and "secret" not in json.dumps(result)


def test_progress_drops_parameters_and_rejects_paths():
    assert safe_nodeid("tests/test_example.py::TestClass::test_case[private-value]") == (
        "tests/test_example.py::TestClass::test_case")
    assert safe_nodeid("tests/../private.py::test_case") is None
    assert safe_nodeid("C:/private.py::test_case") is None
    assert safe_nodeid("tests/test_example.py::test_проверка[секрет]") == "tests/test_example.py::test_проверка"


def test_progress_plugin_records_real_pytest_entry(tmp_path):
    progress = tmp_path / "progress.txt"
    env = dict(os.environ, SCB_PYTEST_PROGRESS=str(progress))
    result = subprocess.run([sys.executable, "-m", "pytest", "-p", "scripts.full_test_progress",
                             "tests/test_full_test_runner.py::test_progress_drops_parameters_and_rejects_paths", "-q"],
                            env=env, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert progress.read_text(encoding="utf-8") == (
        "tests/test_full_test_runner.py::test_progress_drops_parameters_and_rejects_paths")


def test_direct_script_import_can_report_failed_pytest(tmp_path):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import full_test; "
            "from pathlib import Path; print(full_test.pytest_failure_diagnostics(Path(sys.argv[2]))['last_module'])")
    log = tmp_path / "pytest.log"
    log.write_text("tests/test_example.py .... [ 12%]\\n", encoding="utf-8")
    result = subprocess.run([sys.executable, "-I", "-c", code, str(Path(full_test.__file__).parent), str(log)],
                            capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert b"tests/test_example.py" in result.stdout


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
    assert skip_is_explained(
        "tests.test_seller_backup_replay::test_restore_refuses_link_in_destination_parent",
        "Ссылки на каталоги недоступны: нет прав или поддержки", "win32")
    assert not skip_is_explained(
        "tests.test_seller_backup_replay::test_restore_refuses_link_in_destination_parent",
        "Ссылки на каталоги недоступны: нет прав или поддержки", "linux")
    assert skip_is_explained("tests.test_asf_lifecycle_integration::test_two_empty_asf_profiles_start_and_stop",
                             "Нужна явно указанная официальная сборка ASF для изолированной проверки Windows")
    assert not skip_is_explained("tests.test_asf_lifecycle_integration", "неожиданная причина")
    assert skip_is_explained("tests.test_dashboard_systemd_unit", "Требуется systemd-analyze на Linux", "win32")
    assert not skip_is_explained("tests.test_dashboard_browser", "Chromium Playwright не установлен", "win32")
    assert not skip_is_explained("tests.test_unknown", "неожиданная причина", "win32")
    assert not skip_is_explained("tests.test_unknown", "Permission denied", "win32")
    assert not skip_is_explained("tests.test_unknown", "Требуется systemd-analyze на Linux", "win32")
    assert skip_is_explained("tests.test_runtime_backup_restored::test_links",
                             "Файловая система не поддерживает жёсткие ссылки", "win32")
    assert not skip_is_explained("tests.test_runtime_backup_restored::test_links",
                                 "Permission denied", "win32")


@pytest.mark.parametrize(("module", "test", "reason"), [
    ("test_asf_log_diagnostics", "test_log_symlink_is_rejected",
     "Windows не разрешил создать тестовую символическую ссылку: OSError"),
    ("test_asf_log_diagnostics", "test_parent_directory_symlink_is_rejected",
     "Windows не разрешил создать тестовую ссылку каталога: OSError"),
    ("test_asf_log_diagnostics", "test_file_replaced_by_symlink_between_check_and_open_is_rejected",
     "Windows не разрешил гонку со ссылкой: OSError"),
    ("test_runtime_backup", "test_coordinated_store_backup_rejects_uncovered_directory_link",
     "directory symlinks are unavailable: OSError"),
    ("test_runtime_backup", "test_restore_refuses_dangling_destination_symlink",
     "directory symlinks are unavailable: OSError"),
    ("test_runtime_backup", "test_restore_refuses_backup_file_symlink",
     "file symlinks are unavailable: OSError"),
])
def test_windows_symlink_skip_requires_exact_test_and_reason(module, test, reason):
    case = f"tests.{module}::{test}"
    assert skip_is_explained(case, reason, "win32")
    assert not skip_is_explained(case, reason, "linux")
    assert not skip_is_explained(case, reason.replace("OSError", "RuntimeError"), "win32")
    assert not skip_is_explained(f"tests.{module}::test_other", reason, "win32")
    assert not skip_is_explained(f"tests.test_other::{test}", reason, "win32")


def test_sdk_skip_requires_successful_execution_of_same_module():
    skip = {"test": "tests.test_playerok_key_client::test_read", "reason": "could not import 'PyPlayerokAPI'",
            "explained": False}
    summary = {"skips": [skip]}
    sdk = {"total": 2, "passed_modules": ["test_other"], "passed_cases": [], "skips": []}
    resolve_sdk_skips(summary, sdk, 0)
    assert not skip["explained"]
    sdk["passed_modules"].append("test_playerok_key_client")
    sdk["skips"].append({"test": "tests.test_playerok_key_client::test_x", "reason": "other"})
    resolve_sdk_skips(summary, sdk, 0)
    assert not skip["explained"]
    sdk["skips"].clear()
    sdk["passed_cases"] = ["tests.test_playerok_key_client::test_other"]
    resolve_sdk_skips(summary, sdk, 0)
    assert not skip["explained"]
    sdk["passed_cases"] = [skip["test"]]
    resolve_sdk_skips(summary, sdk, 1)
    assert not skip["explained"]
    resolve_sdk_skips(summary, sdk, 0)
    assert skip["explained"] and skip["resolved_by"] == "sdk-pytest"


def test_collection_skip_requires_a_passing_module_without_other_skips(tmp_path):
    xml = tmp_path / "report.xml"
    xml.write_text('<testsuite><testcase classname="" name="tests.test_playerok_key_client">'
                   '<skipped message="collection skipped">Skipped: could not import '
                   "'PyPlayerokAPI'</skipped></testcase></testsuite>", encoding="utf-8")
    summary = junit_summary(xml)
    skip = summary["skips"][0]
    assert skip["collection"] and sdk_skip_modules([skip]) == ["tests/test_playerok_key_client.py"]
    sdk = {"total": 1, "passed_modules": ["test_playerok_key_client"], "passed_cases": [], "skips": []}
    resolve_sdk_skips(summary, sdk, 0)
    assert skip["resolved_by"] == "sdk-pytest"


def test_sdk_failure_elsewhere_does_not_hide_verified_cases_or_mask_failed_modules(tmp_path):
    xml = tmp_path / "sdk.xml"
    xml.write_text('<testsuite>'
                   '<testcase classname="tests.test_playerok_ok" name="test_read"/>'
                   '<testcase classname="tests.test_playerok_mixed" name="test_read"/>'
                   '<testcase classname="tests.test_playerok_mixed" name="test_failure"><failure/></testcase>'
                   '</testsuite>', encoding="utf-8")
    sdk = junit_summary(xml)
    skips = [
        {"test": "tests.test_playerok_ok::test_read", "reason": "could not import 'PyPlayerokAPI'",
         "explained": False},
        {"test": "tests.test_playerok_mixed", "reason": "could not import 'PyPlayerokAPI'",
         "explained": False, "collection": True},
    ]
    resolve_sdk_skips({"skips": skips}, sdk, 1)
    assert skips[0]["explained"] and not skips[1]["explained"]
    assert sdk["failures"] == 1


def test_xfail_is_never_an_explained_skip(tmp_path):
    path = tmp_path / "report.xml"
    path.write_text('<testsuite><testcase classname="tests.test_dashboard_systemd_unit" name="test_x">'
                    '<skipped type="pytest.xfail" message="Требуется systemd-analyze на Linux"/>'
                    '</testcase></testsuite>', encoding="utf-8")
    assert not junit_summary(path)["skips"][0]["explained"]


def test_python_only_never_reports_full_success(tmp_path, monkeypatch):
    def fake_step(name, command, env, output, timeout):
        if name in ("pytest", "sdk-pytest"):
            xml = output / ("pytest.xml" if name == "pytest" else "sdk-pytest.xml")
            xml.write_text('<testsuite><testcase classname="tests.test_example" name="test_ok"/>'
                           '</testsuite>', encoding="utf-8")
        return {"name": name, "exit_code": 0}

    monkeypatch.setattr(full_test, "run_step", fake_step)
    result = full_test.main(["--sdk-python", sys.executable, "--python-only",
                             "--output", str(tmp_path / "report")])
    assert result == 2
    report = json.loads((tmp_path / "report/report.json").read_text(encoding="utf-8"))
    assert report["status"] == "incomplete" and not report["windows_installed_checked"]
    assert report["pytest"]["passed"] == 1
    assert "passed_cases" not in report["pytest"] and "passed_modules" not in report["sdk_pytest"]


@pytest.mark.parametrize("failed_step", ["preflight", "sdk-preflight"])
def test_preflight_failure_stops_before_tests(tmp_path, monkeypatch, failed_step):
    executed = []

    def fake_step(name, command, env, output, timeout):
        executed.append(name)
        return {"name": name, "exit_code": int(name == failed_step)}

    monkeypatch.setattr(full_test, "run_step", fake_step)
    assert full_test.main(["--sdk-python", sys.executable, "--python-only",
                           "--output", str(tmp_path / "report")]) == 1
    assert executed == ["preflight", "sdk-preflight"]
    report = json.loads((tmp_path / "report/report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"


def test_invalid_installer_hash_never_starts_tests(tmp_path, monkeypatch):
    installer = tmp_path / "synthetic.exe"
    installer.write_bytes(b"synthetic")
    monkeypatch.setattr(full_test, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(full_test, "run_step", lambda *args: pytest.fail("Tests must not start"))
    with pytest.raises(SystemExit) as error:
        full_test.main(["--sdk-python", sys.executable, "--windows-installer", str(installer),
                        "--expected-exe-sha256", "0" * 64, "--expected-installer-sha256", "0" * 64])
    assert error.value.code == 2


@pytest.mark.parametrize("expected", [None, "not-a-hash", "0" * 64])
def test_previous_installer_requires_matching_sha_before_any_step(tmp_path, monkeypatch, expected):
    current = tmp_path / "current.exe"
    previous = tmp_path / "previous.exe"
    current.write_bytes(b"current")
    previous.write_bytes(b"previous")
    monkeypatch.setattr(full_test, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(full_test, "run_step", lambda *args: pytest.fail("Tests must not start"))
    args = ["--sdk-python", sys.executable, "--windows-installer", str(current),
            "--previous-installer", str(previous), "--expected-exe-sha256", "0" * 64,
            "--expected-installer-sha256", full_test.file_sha256(current)]
    if expected:
        args.extend(["--expected-previous-installer-sha256", expected])
    with pytest.raises(SystemExit) as error:
        full_test.main(args)
    assert error.value.code == 2


@pytest.mark.parametrize(("previous_content", "expected_code"), [(None, 2), (b"current", 2), (b"old", 0)])
def test_full_windows_acceptance_requires_distinct_verified_previous(tmp_path, monkeypatch,
                                                                    previous_content, expected_code):
    current = tmp_path / "current.exe"
    current.write_bytes(b"current")
    monkeypatch.setattr(full_test, "os", SimpleNamespace(name="nt", environ=os.environ, pathsep=os.pathsep))
    monkeypatch.setattr(full_test.shutil, "which", lambda _: "powershell")

    def fake_step(name, command, env, output, timeout):
        if name in ("pytest", "sdk-pytest"):
            xml = output / ("pytest.xml" if name == "pytest" else "sdk-pytest.xml")
            xml.write_text('<testsuite><testcase classname="tests.test_example" name="test_ok"/>'
                           '</testsuite>', encoding="utf-8")
        return {"name": name, "exit_code": 0}

    monkeypatch.setattr(full_test, "run_step", fake_step)
    args = ["--sdk-python", sys.executable, "--windows-installer", str(current),
            "--expected-exe-sha256", "0" * 64, "--expected-installer-sha256", full_test.file_sha256(current),
            "--output", str(tmp_path / "report")]
    if previous_content is not None:
        previous = tmp_path / "previous.exe"
        previous.write_bytes(previous_content)
        args.extend(["--previous-installer", str(previous), "--expected-previous-installer-sha256",
                     full_test.file_sha256(previous)])
    assert full_test.main(args) == expected_code
    report = json.loads((tmp_path / "report/report.json").read_text(encoding="utf-8"))
    assert report["windows_installed_checked"]
    assert report["distinct_previous_installer"] == (expected_code == 0)
    assert report["status"] == ("passed" if expected_code == 0 else "incomplete")
