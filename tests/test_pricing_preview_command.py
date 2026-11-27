"""Telegram pricing preview tests; no marketplace changes."""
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
    return SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private"), from_user=SimpleNamespace(id=admin_id))


def test_pricing_preview_shows_product_id(monkeypatch):
    product = Product("p1", "cards", "Card set", "local", "s1", Decimal("5"), Decimal("9"), "RUB", 2, "manual", "low")
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    bot.pricing_preview_cmd(_message())
    assert "<code>p1</code>" in outputs[-1]
    assert "цены и лоты не изменялись" in outputs[-1]


def test_pricing_preview_is_admin_only(monkeypatch):
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    bot.pricing_preview_cmd(_message(admin_id=99))
    assert outputs == []


def test_pricing_preview_fails_closed_on_invalid_catalog(monkeypatch):
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_ for _ in ()).throw(ValueError("bad")))
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    bot.pricing_preview_cmd(_message())
    assert outputs and "Расчёт заблокирован" in outputs[-1]
    assert "цены и лоты" not in outputs[-1].lower()
