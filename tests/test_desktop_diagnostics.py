"""Проверки диагностики без запуска окна и торговых сервисов."""
from contextlib import contextmanager
from types import SimpleNamespace
import sys

import pytest

import desktop_app
import desktop_diagnostics as diagnostics


@pytest.mark.parametrize("value,expected", [
    ("123.0.1.2", (123, 0, 1, 2)), ("0.0.0.0", None),
    ("", None), ("secret", None), (None, None), ("1.2.3", None),
])
def test_version_accepts_only_valid_runtime_versions(value, expected):
    assert diagnostics._version(value) == expected


def test_registry_checks_machine_and_user_without_exposing_invalid_values(monkeypatch):
    entries = []
    @contextmanager
    def open_key(hive, path, _reserved, view):
        entries.append((hive, path, view))
        yield hive

    registry = SimpleNamespace(
        HKEY_LOCAL_MACHINE=1, HKEY_CURRENT_USER=2, KEY_WOW64_64KEY=64,
        KEY_WOW64_32KEY=32, KEY_READ=1, REG_SZ=3, OpenKey=open_key,
        QueryValueEx=lambda key, _: (("123.1.2.3" if key == 1 else "secret"), 3),
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(diagnostics, "os", SimpleNamespace(name="nt"))
    assert diagnostics.webview_versions() == ("123.1.2.3",)
    assert len(entries) == 3
    assert entries[0][1].startswith("SOFTWARE\\WOW6432Node\\")
    assert entries[-1][0] == 2


def test_registry_access_denied_is_unknown(monkeypatch):
    def denied(*_args):
        raise PermissionError("private")

    registry = SimpleNamespace(
        HKEY_LOCAL_MACHINE=1, HKEY_CURRENT_USER=2, KEY_WOW64_64KEY=64,
        KEY_WOW64_32KEY=32, KEY_READ=1, REG_SZ=3, OpenKey=denied,
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(diagnostics, "os", SimpleNamespace(name="nt"))
    assert diagnostics.webview_versions() is None


def test_report_is_unique_project_local_and_does_not_start_services(tmp_path, monkeypatch, capsys):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(diagnostics, "webview_versions", lambda: ("123.1.2.3",))
    monkeypatch.setattr(diagnostics, "find_spec", lambda _: object())
    monkeypatch.setattr(desktop_app, "создать_демо_сервер", lambda **_: pytest.fail("server started"))
    monkeypatch.setattr(desktop_app, "создать_локальный_сервер", lambda *_a, **_kw: pytest.fail("local started"))
    for _ in range(2):
        assert desktop_app.main(["--diagnose-startup", "--project-dir", str(project)]) == 0
    reports = list((project / "var/desktop-runtime/demo/logs").glob("startup-*.txt"))
    assert len(reports) == 2
    assert all("123.1.2.3" in p.read_text(encoding="utf-8") for p in reports)
    assert "Диагностика сохранена" in capsys.readouterr().out


def test_missing_components_and_invalid_project_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics, "webview_versions", lambda: ())
    monkeypatch.setattr(diagnostics, "find_spec", lambda _: None)
    checks = diagnostics.collect_startup_diagnostics(tmp_path / "missing")
    assert [status for _, status, _ in checks] == ["Ошибка", "Ошибка", "Внимание"]
    with pytest.raises(ValueError):
        diagnostics.write_startup_diagnostics(tmp_path / "missing")


@pytest.mark.parametrize("extra", [["--local"], ["--smoke-check"], ["--asf-sha256", "x"]])
def test_diagnostics_rejects_mixed_modes(tmp_path, extra):
    with pytest.raises(SystemExit) as exc:
        desktop_app.main(["--diagnose-startup", "--project-dir", str(tmp_path), *extra])
    assert exc.value.code != 0

def test_quiet_diagnostics_writes_report_without_dialog(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(diagnostics, "webview_versions", lambda: ("123.1.2.3",))
    monkeypatch.setattr(diagnostics, "find_spec", lambda _: object())
    monkeypatch.setattr(desktop_app, "_показать_ошибку", lambda _: pytest.fail("dialog opened"))
    assert desktop_app.main(["--diagnose-startup", "--diagnostics-quiet", "--project-dir", str(tmp_path)]) == 0
    assert not capsys.readouterr().out
    assert len(list((tmp_path / "var/desktop-runtime/demo/logs").glob("startup-*.txt"))) == 1
    with pytest.raises(SystemExit):
        desktop_app.main(["--diagnostics-quiet"])
