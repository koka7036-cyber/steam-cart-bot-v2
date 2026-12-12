"""Failure-injection tests for the shared atomic JSON state writer."""
import ast
import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from runtime.store_operation_gate import StoreOperationGate


ROOT = Path(__file__).resolve().parents[1]


def _load_save_json(namespace_overrides=None):
    source = (ROOT / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    definitions = {
        node.name: node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_register_persisted_secrets", "save_json"}
    }
    helper = definitions["_register_persisted_secrets"]
    function = definitions["save_json"]
    namespace = {
        "os": os,
        "json": json,
        "_store_operation_gate": StoreOperationGate(),
        "register_secret": lambda *_args: None,
        "FP_CONFIG_FILE": "unused-funpay-config.json",
        "SESSION_FILE": "unused-steam-session.json",
        "load_json_for_update": lambda *_args: None,
    }
    import tempfile

    namespace["tempfile"] = tempfile
    namespace.update(namespace_overrides or {})
    exec(compile(ast.Module(body=[helper, function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["save_json"]


def test_json_state_writer_preserves_old_file_when_replace_fails(tmp_path):
    path = tmp_path / "funpay_orders.json"
    original = b'{"orders":{"keep":true}}'
    path.write_bytes(original)

    def fail_replace(*_args):
        raise PermissionError("synthetic replace failure")

    os_proxy = SimpleNamespace(
        abspath=os.path.abspath,
        path=os.path,
        fdopen=os.fdopen,
        fsync=os.fsync,
        replace=fail_replace,
        unlink=os.unlink,
    )
    save_json = _load_save_json({"os": os_proxy})

    with pytest.raises(PermissionError, match="synthetic replace failure"):
        save_json(path, {"orders": {"new": True}})

    assert path.read_bytes() == original
    assert list(tmp_path.glob(".cardbot-*.tmp")) == []


def test_json_state_writer_cleans_temp_file_when_serialization_fails(tmp_path):
    path = tmp_path / "funpay_orders.json"
    original = b'{"orders":{"keep":true}}'
    path.write_bytes(original)
    save_json = _load_save_json()

    with pytest.raises(TypeError):
        save_json(path, {"orders": {"not_json": object()}})

    assert path.read_bytes() == original
    assert list(tmp_path.glob(".cardbot-*.tmp")) == []


def test_json_state_writer_refuses_to_replace_funpay_config_when_strict_read_fails(tmp_path):
    path = tmp_path / "funpay_config.json"
    original = b'{"golden_key": ["ambiguous"]}'
    path.write_bytes(original)

    def reject_existing_config(*_args):
        raise ValueError("synthetic strict config validation failure")

    save_json = _load_save_json({
        "FP_CONFIG_FILE": str(path),
        "load_json_for_update": reject_existing_config,
    })

    with pytest.raises(ValueError, match="strict config validation failure"):
        save_json(path, {"golden_key": "replacement"})

    assert path.read_bytes() == original
    assert list(tmp_path.glob(".cardbot-*.tmp")) == []


def _load_funpay_config_updater(initial_config):
    from runtime.store_operation_gate import StoreOperationGate

    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8"))
    definitions = {
        node.name: node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"update_funpay_config", "_validate_funpay_config"}
    }
    persisted = dict(initial_config)
    saves = []

    def load_latest(_path, _default):
        return dict(persisted)

    def save_latest(_path, config):
        persisted.clear()
        persisted.update(config)
        saves.append(dict(config))

    namespace = {
        "_store_operation_gate": StoreOperationGate(),
        "funpay_config_lock": threading.RLock(),
        "load_json_for_update": load_latest,
        "_validate_funpay_config": None,
        "save_json": save_latest,
        "FP_CONFIG_FILE": "funpay_config.json",
    }
    exec(compile(ast.Module(body=[definitions["_validate_funpay_config"], definitions["update_funpay_config"]], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["update_funpay_config"], persisted, saves


def test_funpay_background_update_preserves_latest_delivery_toggle():
    update, persisted, saves = _load_funpay_config_updater({
        "auto_delivery_funpay": False,
        "golden_key": "synthetic",
        "seen_msgs": {"old": "sha256:old"},
    })

    update(lambda config: config.update({"last_raise_attempt_ts": 123}))

    assert persisted["auto_delivery_funpay"] is False
    assert persisted["seen_msgs"] == {"old": "sha256:old"}
    assert persisted["last_raise_attempt_ts"] == 123
    assert len(saves) == 1


def test_funpay_config_updater_rejects_invalid_current_state_without_save():
    update, _persisted, saves = _load_funpay_config_updater({
        "auto_delivery_funpay": True,
        "seen_msgs": [],
    })

    with pytest.raises(ValueError, match="invalid seen_msgs"):
        update(lambda config: config.update({"last_raise_attempt_ts": 123}))

    assert saves == []
