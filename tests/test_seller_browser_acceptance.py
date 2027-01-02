import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

import pytest

from scripts.check_installed_seller_browser import application
from services.seller_browser_acceptance import validate_base


def test_browser_profile_requires_temp_marker_and_plain_paths(tmp_path):
    with pytest.raises((ValueError, OSError)):
        validate_base(tmp_path)
    with tempfile.TemporaryDirectory(prefix="scm-browser-check-",
            dir=Path(tempfile.gettempdir()).resolve(strict=True)) as temporary:
        base = Path(temporary)
        with pytest.raises((ValueError, OSError)):
            validate_base(base)
        marker = base / ".synthetic-check"
        marker.write_text("wrong", encoding="utf-8")
        with pytest.raises(ValueError):
            validate_base(base)
        marker.write_text("scm-browser-acceptance-v1", encoding="utf-8")
        assert validate_base(base) == base
        (base / "stop").touch()
        with pytest.raises(ValueError):
            validate_base(base)


def test_browser_entry_rejects_non_synthetic_actions_and_requires_token():
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_app.py")]
    with tempfile.TemporaryDirectory(prefix="scm-browser-check-",
            dir=Path(tempfile.gettempdir()).resolve(strict=True)) as temporary:
        base = Path(temporary)
        (base / ".synthetic-check").write_text("scm-browser-acceptance-v1", encoding="utf-8")
        with application(command, base) as (port, token):
            origin = f"http://127.0.0.1:{port}"

            def post(action, *, authorized=True, **extra):
                headers = {"Content-Type": "application/json", "Origin": origin}
                if authorized:
                    headers["Authorization"] = "Bearer " + token
                req = urllib.request.Request(origin + "/api/workspace",
                    data=json.dumps(dict(action=action, **extra)).encode(), headers=headers)
                try:
                    with urllib.request.urlopen(req, timeout=10) as response:
                        return response.status
                except urllib.error.HTTPError as error:
                    return error.code

            assert post("studio_status", authorized=False) == 401
            assert post("studio_status") == 200
            assert post("plugin_health", id="littlefox", authorized=False) == 401
            assert post("plugin_health", id="littlefox") == 200
            assert post("plugin_health", id="telegram") == 403
            assert post("plugin_health", id="littlefox", confirm=True) == 403
            for action in ("secret", "check", "operations_start", "supplier_read", "start_telegram"):
                assert post(action) == 403
            assert post("sandbox_queue", step="unknown") == 403
            assert post("sandbox_queue", step="seed") == 200


def test_isolated_supplier_plugin_health_never_reads_keys_or_network(monkeypatch):
    from types import SimpleNamespace
    from services.seller_plugin_service import SellerPluginService

    def forbidden(*args, **kwargs):
        pytest.fail("Изолированная проверка не должна читать ключи или обращаться к поставщику.")

    monkeypatch.setattr("services.seller_workspace.read_connection_secret", forbidden)
    monkeypatch.setattr("services.supplier_readonly.read_supplier", forbidden)
    service = SellerPluginService.__new__(SellerPluginService)
    service.workspace = SimpleNamespace(isolated=True, secret=forbidden, operations=forbidden)
    assert service._supplier_probe("littlefox") is False
    assert service._supplier_probe("gengine") is False


def test_browser_entry_rejects_extra_arguments(tmp_path):
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_app.py")]
    for args in (["--seller-browser-check", str(tmp_path), "--local"],
                 ["--local", "--seller-browser-check", str(tmp_path)]):
        result = subprocess.run(command + args, capture_output=True, timeout=15)
        assert result.returncode == 2


def test_browser_profile_rejects_hardlinks():
    with tempfile.TemporaryDirectory(prefix="scm-browser-check-",
            dir=Path(tempfile.gettempdir()).resolve(strict=True)) as temporary:
        base = Path(temporary)
        (base / ".synthetic-check").write_text("scm-browser-acceptance-v1", encoding="utf-8")
        original = base / "original"
        original.write_text("synthetic", encoding="utf-8")
        try:
            os.link(original, base / "linked")
        except OSError:
            pytest.skip("Файловая система не поддерживает жёсткие ссылки.")
        with pytest.raises(ValueError):
            validate_base(base)
