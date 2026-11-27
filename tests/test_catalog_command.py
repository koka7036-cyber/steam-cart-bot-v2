"""Behavioral tests for the read-only Telegram catalog command."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_model import Product  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="/catalog",
        message_id=1,
    )


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return outputs


def test_catalog_command_reports_empty_local_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    bot.catalog_cmd(_message())
    assert outputs and "Каталог пуст" in outputs[-1]
    assert "Закупки и изменение склада не выполнялись" in outputs[-1]


def test_catalog_command_fails_closed_on_corrupt_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.catalog_cmd(_message())
    assert outputs and "Каталог повреждён" in outputs[-1]
    assert "Изменения не выполнялись" in outputs[-1]


def test_catalog_command_renders_local_product_without_external_changes(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = Product("cards", "cards", "Steam Cards", "local", "source", Decimal("10"), Decimal("20"), "RUB", 3, "manual", "low")
    monkeypatch.setattr(bot, "load_catalog", lambda path: (product,))
    bot.catalog_cmd(_message())
    assert outputs and "Steam Cards" in outputs[-1] and "cards" in outputs[-1]
    assert "реальный склад и цены не изменялись" in outputs[-1]


def test_catalog_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.catalog_cmd(_message(admin_id=99))
    assert outputs == []
