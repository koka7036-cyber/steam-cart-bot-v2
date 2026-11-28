import ast
import json
import logging
import os
from pathlib import Path


def _load_json_function():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "load_json")
    namespace = {"os": os, "json": json, "logging": logging}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["load_json"]


def test_corrupt_json_returns_default_and_logs_filename(tmp_path, caplog):
    load_json = _load_json_function()
    path = tmp_path / "orders.json"
    path.write_text("{broken", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        result = load_json(str(path), {"orders": {}})

    assert result == {"orders": {}}
    assert "orders.json" in caplog.text
    assert "JSONDecodeError" in caplog.text


def test_missing_json_returns_default_without_warning(tmp_path, caplog):
    load_json = _load_json_function()

    with caplog.at_level(logging.WARNING):
        result = load_json(str(tmp_path / "missing.json"), [])

    assert result == []
    assert not caplog.records
