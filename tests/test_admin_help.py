from pathlib import Path
import ast
import re

from admin_help import build_admin_help_text


def _registered_commands():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    commands = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if decorator.func.attr != "message_handler":
                continue
            for keyword in decorator.keywords:
                if keyword.arg != "commands" or not isinstance(keyword.value, ast.List):
                    continue
                commands.extend(part.value for part in keyword.value.elts if isinstance(part, ast.Constant))
    return set(commands)


def test_help_lists_core_safe_commands():
    text = build_admin_help_text()
    assert "/catalog_update" in text
    assert "/replenishment_preview" in text
    assert "/supplier_compare" in text
    assert "/purchase_preview" in text
    assert "/pricing_scenario" in text
    assert "/automation_status" in text
    assert "/fpreceiver" in text
    assert "Фоновые предупреждения показывают локальный каталог" in text
    assert "/catalog_remove id — удалить запись каталога только при локальном количестве 0" in text


def test_help_explicitly_limits_real_operations():
    text = build_admin_help_text()
    assert "только для чтения" in text
    assert "отдельного разрешения" in text
    assert "не отправляется" in text


def test_every_command_shown_by_help_has_a_registered_handler():
    shown = set(re.findall(r"(?m)^(/[a-z_]+)", build_admin_help_text()))
    registered = _registered_commands()
    assert {command.lstrip("/") for command in shown} <= registered
    assert {"catalog_add", "catalog_update", "purchase_preview", "faq_preview", "help"} <= registered
