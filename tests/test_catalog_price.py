"""Focused tests for local catalog price edits; no marketplace operation."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from catalog_audit import load_catalog_events  # noqa: E402
from product_catalog import load_catalog, save_catalog  # noqa: E402
from product_model import Product  # noqa: E402


def _product():
    return Product("p1", "cards", "Card set", "local", "s1", Decimal("5"), Decimal("9"), "RUB", 2, "manual", "low")


def _message(admin_id=42):
    return SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private"), from_user=SimpleNamespace(id=admin_id), text="", message_id=1)


def _prepare(monkeypatch, tmp_path):
    products_file = tmp_path / "products.json"
    audit_file = tmp_path / "audit.jsonl"
    save_catalog(products_file, [_product()])
    monkeypatch.setattr(bot, "PRODUCTS_FILE", str(products_file))
    monkeypatch.setattr(bot, "CATALOG_AUDIT_FILE", str(audit_file))
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return products_file, audit_file, outputs


def test_price_command_changes_only_local_prices(monkeypatch, tmp_path):
    products_file, audit_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message(); message.text = "/catalog_price_set p1|4.50|12.00"
    bot.catalog_price_set_cmd(message)
    saved = load_catalog(products_file)[0]
    assert saved.purchase_price == Decimal("4.50")
    assert saved.sale_price == Decimal("12.00")
    assert "FunPay/Playerok не изменялись" in outputs[-1]
    assert load_catalog_events(audit_file)[-1]["event"] == "price_set"


def test_price_command_rejects_negative_price(monkeypatch, tmp_path):
    products_file, audit_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message(); message.text = "/catalog_price_set p1|-1|12"
    bot.catalog_price_set_cmd(message)
    saved = load_catalog(products_file)[0]
    assert saved.purchase_price == Decimal("5")
    assert saved.sale_price == Decimal("9")
    assert "не изменены" in outputs[-1]
    assert load_catalog_events(audit_file) == ()


def test_price_command_rejects_missing_product(monkeypatch, tmp_path):
    products_file, audit_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message(); message.text = "/catalog_price_set missing|1|2"
    bot.catalog_price_set_cmd(message)
    assert load_catalog(products_file)[0].sale_price == Decimal("9")
    assert "не изменены" in outputs[-1]


def test_price_command_is_admin_only(monkeypatch, tmp_path):
    products_file, audit_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message(admin_id=99); message.text = "/catalog_price_set p1|1|2"
    bot.catalog_price_set_cmd(message)
    assert load_catalog(products_file)[0].purchase_price == Decimal("5")
    assert outputs == []


def test_price_command_warns_when_sale_is_below_purchase(monkeypatch, tmp_path):
    products_file, audit_file, outputs = _prepare(monkeypatch, tmp_path)
    message = _message(); message.text = "/catalog_price_set p1|10|8"
    bot.catalog_price_set_cmd(message)
    assert load_catalog(products_file)[0].sale_price == Decimal("8")
    assert "Продажная цена ниже закупочной" in outputs[-1]


def test_price_command_reports_save_failure_without_raising(monkeypatch, tmp_path):
    products_file, audit_file, outputs = _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(bot, "save_catalog", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disk full")))
    message = _message(); message.text = "/catalog_price_set p1|4.50|12.00"
    bot.catalog_price_set_cmd(message)
    saved = load_catalog(products_file)[0]
    assert saved.purchase_price == Decimal("5")
    assert saved.sale_price == Decimal("9")
    assert "не изменены" in outputs[-1]
    assert load_catalog_events(audit_file) == ()
