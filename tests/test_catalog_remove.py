"""Focused tests for fail-closed local catalog removal."""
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


def _message(admin_id=42):
    return SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private"), from_user=SimpleNamespace(id=admin_id), text="/catalog_remove p1", message_id=1)


def test_remove_reports_save_failure_without_losing_catalog(monkeypatch, tmp_path):
    products_file = tmp_path / "products.json"
    save_catalog(products_file, [Product("p1", "cards", "Card set", "local", "s1", Decimal("5"), Decimal("9"), "RUB", 0, "manual", "low")])
    monkeypatch.setattr(bot, "PRODUCTS_FILE", str(products_file))
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    monkeypatch.setattr(bot, "save_catalog", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disk full")))
    bot.catalog_remove_cmd(_message())
    assert load_catalog(products_file)[0].product_id == "p1"
    assert outputs and "Товар не удалён" in outputs[-1]


def test_remove_is_admin_only(monkeypatch, tmp_path):
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    bot.catalog_remove_cmd(_message(admin_id=99))
    assert outputs == []


def test_remove_refuses_product_with_available_quantity(monkeypatch, tmp_path):
    products_file = tmp_path / "products.json"
    product = Product("p1", "cards", "Card set", "local", "s1", Decimal("5"), Decimal("9"), "RUB", 2, "manual", "low")
    save_catalog(products_file, [product])
    monkeypatch.setattr(bot, "PRODUCTS_FILE", str(products_file))
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "save_catalog", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("catalog must not be written")))
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat_id, text, *args, **kwargs: outputs.append(str(text)))

    bot.catalog_remove_cmd(_message())

    assert load_catalog(products_file) == (product,)
    assert outputs and "количество в 0" in outputs[-1]
