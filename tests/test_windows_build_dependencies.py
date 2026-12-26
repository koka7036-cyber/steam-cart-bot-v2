import importlib.util
from pathlib import Path


def load_check():
    path = Path(__file__).resolve().parents[1] / "scripts" / "check_windows_build_dependencies.py"
    spec = importlib.util.spec_from_file_location("windows_build_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_webview_is_reported(monkeypatch):
    module = load_check()

    def missing(_name):
        raise ModuleNotFoundError("webview")

    monkeypatch.setattr(module.importlib, "import_module", missing)
    assert "ModuleNotFoundError" in module.check_dependencies()[0]


def test_missing_windows_backend_is_reported(monkeypatch):
    module = load_check()
    monkeypatch.setattr(module.importlib, "import_module", lambda _: object())
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _: None)
    assert len(module.check_dependencies()) == 2


def test_available_backends_pass(monkeypatch):
    module = load_check()
    monkeypatch.setattr(module.importlib, "import_module", lambda _: object())
    monkeypatch.setattr(module.importlib.util, "find_spec", lambda _: object())
    assert module.check_dependencies() == []
