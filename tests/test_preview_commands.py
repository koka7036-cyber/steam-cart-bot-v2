"""Behavioral tests for read-only purchase and replenishment previews."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_model import Product  # noqa: E402


def _message(admin_id=42, text=""):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text=text,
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


def test_purchase_preview_command_is_dry_run(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_purchase_candidates", lambda path: [])
    bot.purchase_preview_cmd(_message(text="/purchase_preview"))
    assert outputs and "Read-only" in outputs[-1]
    assert "запросы к FunPay/Steam не выполнялись" in outputs[-1]


def test_purchase_preview_command_fails_closed_on_corrupt_candidates(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_purchase_candidates", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.purchase_preview_cmd(_message(text="/purchase_preview"))
    assert outputs and "План заблокирован" in outputs[-1]
    assert "покупка и импорт не выполнялись" in outputs[-1]


def test_purchase_preview_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_purchase_candidates", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.purchase_preview_cmd(_message(admin_id=99, text="/purchase_preview"))
    assert outputs == []


def test_replenishment_preview_command_is_dry_run(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = Product("cards", "cards", "Cards", "local", "source", Decimal("10"), Decimal("20"), "RUB", 2, "manual", "low")
    monkeypatch.setattr(bot, "load_catalog", lambda path: (product,))
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {"cards": {"minimum_quantity": 5, "target_quantity": 10, "maximum_quantity": 20}}})
    bot.replenishment_preview_cmd(_message(text="/replenishment_preview"))
    assert outputs and "dry_run" in outputs[-1]
    assert "заказ, оплата" in outputs[-1]


def test_replenishment_preview_command_fails_closed_on_invalid_data(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.replenishment_preview_cmd(_message(text="/replenishment_preview"))
    assert outputs and "Предпросмотр заблокирован" in outputs[-1]


def test_replenishment_preview_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.replenishment_preview_cmd(_message(admin_id=99, text="/replenishment_preview"))
    assert outputs == []
