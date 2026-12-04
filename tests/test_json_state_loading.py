import ast
import json
import logging
import os
from pathlib import Path

import pytest


def _load_json_function():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"load_json", "_validate_admin_state"}
    ]
    namespace = {
        "os": os,
        "json": json,
        "logging": logging,
        "DB_FILE": os.path.abspath("__test_unused_vouchers.json"),
        "FP_CONFIG_FILE": os.path.abspath("__test_unused_funpay_config.json"),
        "_register_persisted_secrets": lambda *_args: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["load_json"]


def _load_json_for_update_function():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {
            "load_json_for_update", "_validate_admin_state", "_validate_funpay_config"
        }
    ]
    namespace = {
        "os": os,
        "json": json,
        "logging": logging,
        "DB_FILE": os.path.abspath("__test_unused_vouchers.json"),
        "FP_CONFIG_FILE": os.path.abspath("__test_unused_funpay_config.json"),
        "_register_persisted_secrets": lambda *_args: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["load_json_for_update"]


def test_corrupt_json_returns_default_and_logs_filename(tmp_path, caplog):
    load_json = _load_json_function()
    path = tmp_path / "orders.json"
    path.write_text("{broken", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        result = load_json(str(path), {"orders": {}})

    assert result == {"orders": {}}
    assert "orders.json" in caplog.text
    assert "JSONDecodeError" in caplog.text


def test_duplicate_json_keys_return_default_without_selecting_an_admin_id(tmp_path, caplog):
    load_json = _load_json_function()
    path = tmp_path / "vouchers.json"
    path.write_text('{"admin_id":101,"admin_id":202,"vouchers":{}}', encoding="utf-8")
    default = {"admin_id": None, "vouchers": {}}

    with caplog.at_level(logging.WARNING):
        result = load_json(str(path), default)

    assert result is default
    assert result["admin_id"] is None
    assert "vouchers.json" in caplog.text
    assert "ValueError" in caplog.text


@pytest.mark.parametrize(
    "contents",
    (
        "[]",
        '"invalid-root"',
        "null",
        '{"admin_id":42,"vouchers":[]}',
        '{"admin_id":42,"vouchers":null}',
    ),
)
def test_invalid_admin_state_returns_default_without_rewriting(tmp_path, caplog, contents):
    load_json = _load_json_function()
    path = tmp_path / "vouchers.json"
    path.write_text(contents, encoding="utf-8")
    load_json.__globals__["DB_FILE"] = str(path)
    default = {"admin_id": None, "vouchers": {}}

    with caplog.at_level(logging.WARNING):
        result = load_json(str(path), default)

    assert result is default
    assert "admin_id" not in result or result["admin_id"] is None
    assert "ValueError" in caplog.text
    assert path.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    "contents",
    (
        '{"admin_id":true,"vouchers":{}}',
        '{"admin_id":"42","vouchers":{}}',
        '{"admin_id":0,"vouchers":{}}',
        '{"admin_id":-1,"vouchers":{}}',
        '{"admin_id":9223372036854775808,"vouchers":{}}',
    ),
)
def test_invalid_admin_id_returns_default_without_rewriting(tmp_path, caplog, contents):
    load_json = _load_json_function()
    path = tmp_path / "vouchers.json"
    path.write_text(contents, encoding="utf-8")
    load_json.__globals__["DB_FILE"] = str(path)
    default = {"admin_id": None, "vouchers": {}}

    with caplog.at_level(logging.WARNING):
        result = load_json(str(path), default)

    assert result is default
    assert result["admin_id"] is None
    assert "ValueError" in caplog.text
    assert path.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    "contents,expected_admin_id",
    (
        ('{"admin_id":42,"vouchers":{}}', 42),
        ('{"admin_id":null,"vouchers":{}}', None),
    ),
)
def test_valid_admin_id_values_are_preserved(tmp_path, contents, expected_admin_id):
    load_json = _load_json_function()
    path = tmp_path / "vouchers.json"
    path.write_text(contents, encoding="utf-8")
    load_json.__globals__["DB_FILE"] = str(path)

    result = load_json(str(path), {"admin_id": None, "vouchers": {}})

    assert result == {"admin_id": expected_admin_id, "vouchers": {}}


def test_missing_json_returns_default_without_warning(tmp_path, caplog):
    load_json = _load_json_function()

    with caplog.at_level(logging.WARNING):
        result = load_json(str(tmp_path / "missing.json"), [])

    assert result == []
    assert not caplog.records


def test_strict_update_load_rejects_corrupt_file_without_overwriting_it(tmp_path):
    load_json_for_update = _load_json_for_update_function()
    path = tmp_path / "vouchers.json"
    original = b'{"vouchers":{"kept":'
    path.write_bytes(original)

    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_json_for_update(str(path), {"admin_id": None, "vouchers": {}})

    assert path.read_bytes() == original


def test_strict_update_load_rejects_duplicate_keys_without_overwriting_it(tmp_path):
    load_json_for_update = _load_json_for_update_function()
    path = tmp_path / "vouchers.json"
    original = b'{"vouchers":{"PIN":{"delivery_state":"sending"},"PIN":{"used":false}}}'
    path.write_bytes(original)

    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_json_for_update(str(path), {"admin_id": None, "vouchers": {}})

    assert path.read_bytes() == original


def test_strict_update_load_uses_default_only_when_state_file_is_absent(tmp_path):
    load_json_for_update = _load_json_for_update_function()
    default = {"admin_id": None, "vouchers": {}}

    assert load_json_for_update(str(tmp_path / "missing.json"), default) is default


@pytest.mark.parametrize(
    "contents",
    (
        '{"admin_id":true,"vouchers":{}}',
        '{"admin_id":42,"vouchers":[]}',
    ),
)
def test_strict_admin_state_update_rejects_invalid_schema_without_overwrite(tmp_path, contents):
    load_json_for_update = _load_json_for_update_function()
    path = tmp_path / "vouchers.json"
    path.write_text(contents, encoding="utf-8")
    load_json_for_update.__globals__["DB_FILE"] = str(path)

    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_json_for_update(str(path), {"admin_id": None, "vouchers": {}})

    assert path.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    "contents",
    (
        "[]",
        '{"golden_key":null}',
        '{"golden_key":[]}',
        '{"golden_key":42}',
        '{"seen_msgs":[]}',
        '{"seen_msgs":{"123":false}}',
        '{"seen_input_events":[]}',
        '{"seen_input_events":{"123":null}}',
    ),
)
def test_strict_funpay_config_update_rejects_invalid_schema_without_overwrite(tmp_path, contents):
    load_json_for_update = _load_json_for_update_function()
    path = tmp_path / "funpay_config.json"
    path.write_text(contents, encoding="utf-8")
    load_json_for_update.__globals__["FP_CONFIG_FILE"] = str(path)

    with pytest.raises(ValueError, match="refusing to overwrite"):
        load_json_for_update(str(path), {})

    assert path.read_text(encoding="utf-8") == contents


def _load_funpay_config_migration():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "migrate_funpay_delivery_config"
    )
    namespace = {
        "load_json_for_update": lambda _path, default: default,
        "save_json": lambda *_args: None,
    }
    def update_funpay_config(mutator):
        config = namespace["load_json_for_update"]("funpay_config.json", {})
        if not isinstance(config, dict):
            raise ValueError("FunPay config must be a JSON object; update refused.")
        should_save = mutator(config)
        if should_save is not False:
            namespace["save_json"]("funpay_config.json", config)
        return config

    namespace["update_funpay_config"] = update_funpay_config
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["migrate_funpay_delivery_config"], namespace


@pytest.mark.parametrize("invalid_config", ([], "invalid"))
def test_funpay_config_migration_refuses_non_object_state_without_write(invalid_config):
    migrate, namespace = _load_funpay_config_migration()
    namespace["load_json_for_update"] = lambda *_args: invalid_config
    namespace["save_json"] = lambda *_args: pytest.fail("must not write malformed config")

    with pytest.raises(ValueError, match="FunPay config must be a JSON object"):
        migrate()


@pytest.mark.parametrize("workflow_version", ("invalid", [], float("inf")))
def test_funpay_config_migration_refuses_invalid_version_without_write(workflow_version):
    migrate, namespace = _load_funpay_config_migration()
    config = {"funpay_workflow_version": workflow_version, "golden_key": "synthetic"}
    namespace["load_json_for_update"] = lambda *_args: config
    namespace["save_json"] = lambda *_args: pytest.fail("must not write invalid workflow version")

    with pytest.raises(ValueError, match="workflow version is invalid"):
        migrate()

    assert config == {"funpay_workflow_version": workflow_version, "golden_key": "synthetic"}


def test_funpay_config_migration_preserves_existing_safe_off_setting():
    migrate, namespace = _load_funpay_config_migration()
    config = {"auto_delivery_funpay": False, "golden_key": "synthetic"}
    saves = []
    namespace["load_json_for_update"] = lambda *_args: config
    namespace["save_json"] = lambda _path, value: saves.append(value.copy())

    migrate()

    assert config["auto_delivery_funpay"] is False
    assert config["funpay_workflow_version"] == 4
    assert saves == [config]
