"""Focused tests for local catalog quantity controls; no external operations."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_catalog import load_catalog, save_catalog  # noqa: E402
from product_model import Product  # noqa: E402


def _product(quantity=1):
    return Product("p1", "cards", "Card set", "local", "s1", Decimal("5"), Decimal("9"), "RUB", quantity, "manual", "low")


def _message(admin_id=42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="",
        message_id=1,
    )


def _prepare(monkeypatch, tmp_path):
    products_file = tmp_path / "products.json"
    save_catalog(products_file, [_product()])
    monkeypatch.setattr(bot, "PRODUCTS_FILE", str(products_file))
    monkeypatch.setattr(bot, "CATALOG_AUDIT_FILE", str(tmp_path / "catalog_audit.jsonl"))
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return products_file, outputs


def test_quantity_command_updates_only_local_quantity(monkeypatch, tmp_path):
    products_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message()
    message.text = "/catalog_quantity_set p1|7"
    bot.catalog_quantity_set_cmd(message)
    assert load_catalog(products_file)[0].quantity == 7
    assert "установлено: 7" in outputs[-1]


def test_quantity_command_rejects_invalid_value(monkeypatch, tmp_path):
    products_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message()
    message.text = "/catalog_quantity_set p1|-1"
    bot.catalog_quantity_set_cmd(message)
    assert load_catalog(products_file)[0].quantity == 1
    assert "не изменено" in outputs[-1]


def test_quantity_command_rejects_foreign_admin(monkeypatch, tmp_path):
    products_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message(admin_id=99)
    message.text = "/catalog_quantity_set p1|7"
    bot.catalog_quantity_set_cmd(message)
    assert load_catalog(products_file)[0].quantity == 1
    assert outputs == []


def test_quantity_is_saved_when_audit_is_unavailable(monkeypatch, tmp_path):
    products_file, outputs = _prepare(monkeypatch, tmp_path)
    def broken_audit(*args, **kwargs):
        raise OSError("audit unavailable")
    monkeypatch.setattr(bot, "append_catalog_event", broken_audit)
    message = _message()
    message.text = "/catalog_quantity_set p1|4"
    bot.catalog_quantity_set_cmd(message)
    assert load_catalog(products_file)[0].quantity == 4
    assert "установлено: 4" in outputs[-1]
    assert "Журнал каталога недоступен" in outputs[-1]


def test_quantity_reports_save_failure_without_raising(monkeypatch, tmp_path):
    products_file, outputs = _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(bot, "save_catalog", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disk full")))
    message = _message()
    message.text = "/catalog_quantity_set p1|4"
    bot.catalog_quantity_set_cmd(message)
    assert load_catalog(products_file)[0].quantity == 1
    assert "не изменено" in outputs[-1]
