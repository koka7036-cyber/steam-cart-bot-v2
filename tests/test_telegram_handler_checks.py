import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from telegram_handler_checks import REQUIRED_COMMANDS, registered_commands, validate_required_handlers


def _load_smoke_admin_id_resolver(loader):
    source = Path(__file__).resolve().parents[1] / "scripts" / "verify_telegram_handlers.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_resolve_smoke_admin_id"
    )
    namespace = {
        "bot": SimpleNamespace(DB_FILE="configured-data/vouchers.json", load_json=loader),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), namespace)
    return namespace["_resolve_smoke_admin_id"]


def test_collects_command_filters():
    found = registered_commands([
        {"filters": {"commands": ["help"]}},
        {"filters": {"commands": ["catalog", "purchase_preview"]}},
    ])
    assert found == frozenset({"help", "catalog", "purchase_preview"})
    assert "faq_preview" in REQUIRED_COMMANDS


def test_missing_required_command_is_fail_closed():
    with pytest.raises(RuntimeError, match="catalog_add"):
        validate_required_handlers([{"filters": {"commands": ["help"]}}])


def test_independent_recipient_command_is_required_for_safe_delivery():
    commands = sorted(REQUIRED_COMMANDS - {"fpreceiver"})

    with pytest.raises(RuntimeError, match="fpreceiver"):
        validate_required_handlers([{"filters": {"commands": commands}}])


def test_smoke_admin_id_uses_configured_db_path_and_shared_fail_closed_loader():
    calls = []

    def load_json(path, default):
        calls.append((path, default))
        return default  # duplicate/corrupt config follows bot.load_json fallback

    resolve = _load_smoke_admin_id_resolver(load_json)

    assert resolve("") is None
    assert calls == [("configured-data/vouchers.json", {})]


def test_smoke_admin_id_env_override_is_validated_and_skips_db_read():
    calls = []
    resolve = _load_smoke_admin_id_resolver(lambda *args: calls.append(args))

    assert resolve(" 42 ") == 42
    assert resolve("-42") is None
    assert resolve("true") is None
    assert calls == []
