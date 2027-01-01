"""Проверки изоляции учётных данных без доступа к системному хранилищу."""
import subprocess
import sys

from scripts.full_test import GUARD, isolated_environment


def test_full_test_credentials_are_synthetic_and_legacy_paths_restricted(tmp_path):
    root = tmp_path / "isolated"
    env = isolated_environment(root)
    code = r'''
import os, sys
from pathlib import Path
from sitecustomize import ACTIVE, CREDENTIALS_ACTIVE
assert ACTIVE and CREDENTIALS_ACTIVE
from services import windows_connection_secrets as connections
from services import playerok_credentials as playerok
from services.funpay_listing_reader import _read_key
assert connections.read_connection_secret("playerok") == ""
connections.create_connection_secret("playerok", "synthetic-only")
assert connections.read_connection_secret("playerok") == "synthetic-only"
assert playerok._windows_key() == "synthetic-only"
try:
    connections.create_connection_secret("playerok", "different")
except ValueError:
    pass
else:
    raise AssertionError("Existing synthetic record was overwritten")
try:
    connections._api()
except PermissionError:
    pass
else:
    raise AssertionError("Native API was accessible")
for event in ("ctypes.dlsym", "ctypes.dlsym/handle"):
    try:
        sys.audit(event, None, "CredReadW")
    except PermissionError:
        pass
    else:
        raise AssertionError("Native credential symbol was accessible")
try:
    import win32cred
except ImportError:
    pass
else:
    raise AssertionError("Win32 credential module was accessible")
base = Path(os.environ["SCB_FULL_TEST_GUARD_LOG"]).parent
inside = base / "funpay_config.json"
inside.write_text('{"golden_key":"synthetic-only"}', encoding="utf-8")
assert _read_key(inside) == "synthetic-only"
try:
    _read_key(base.parent / "outside.json")
except PermissionError:
    pass
else:
    raise AssertionError("Outside legacy path was accessible")
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_full_test_supplier_backend_never_uses_win_vault(tmp_path):
    env = isolated_environment(tmp_path)
    code = r'''
from services import supplier_delivery_vault as vault
original = vault.sys.platform
try:
    vault.sys.platform = "win32"
    backend = vault._создать_windows_credential_backend()
    assert backend.get_credential("synthetic", "key") is None
    backend.set_password("synthetic", "key", "value")
    assert backend.get_credential("synthetic", "key").password == "value"
    backend.delete_password("synthetic", "key")
    assert backend.get_credential("synthetic", "key") is None
finally:
    vault.sys.platform = original
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_guard_initialization_failure_exits_before_test_code(tmp_path):
    guard = tmp_path / "broken-guard"
    guard.mkdir()
    (guard / "sitecustomize.py").write_bytes((GUARD / "sitecustomize.py").read_bytes())
    (guard / "credential_guard.py").write_text(
        'def install_credentials_guard(root):\n    raise RuntimeError("synthetic failure")\n',
        encoding="utf-8",
    )
    env = isolated_environment(tmp_path / "profile")
    env["PYTHONPATH"] = str(guard)
    result = subprocess.run([sys.executable, "-c", "print('test code ran')"],
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 78
    assert "test code ran" not in result.stdout
