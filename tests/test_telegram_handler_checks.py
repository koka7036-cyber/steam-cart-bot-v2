import pytest

from telegram_handler_checks import registered_commands, validate_required_handlers


def test_collects_command_filters():
    found = registered_commands([
        {"filters": {"commands": ["help"]}},
        {"filters": {"commands": ["catalog", "purchase_preview"]}},
    ])
    assert found == frozenset({"help", "catalog", "purchase_preview"})


def test_missing_required_command_is_fail_closed():
    with pytest.raises(RuntimeError, match="catalog_add"):
        validate_required_handlers([{"filters": {"commands": ["help"]}}])
