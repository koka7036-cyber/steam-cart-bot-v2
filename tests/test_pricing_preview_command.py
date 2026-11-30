"""Telegram pricing preview tests; no marketplace changes."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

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
    assert "результат: прибыль до комиссий" in outputs[-1].lower()
    assert "комиссии площадки и другие расходы не включены" in outputs[-1]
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


@pytest.mark.parametrize(
    "sale_price,expected_label,expected_profit",
    (
        ("0", "убыток до комиссий", "-5"),
        ("4", "убыток до комиссий", "-1"),
        ("5", "безубыточно до комиссий", "0"),
        ("6", "прибыль до комиссий", "1"),
    ),
)
def test_pricing_preview_labels_loss_break_even_and_profit(monkeypatch, sale_price, expected_label, expected_profit):
    product = Product(
        "p1", "cards", "Card set", "local", "s1", Decimal("5"),
        Decimal(sale_price), "RUB", 2, "manual", "low",
    )
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(
        bot,
        "save_catalog",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("preview must not save catalog")),
    )
    monkeypatch.setattr(
        bot,
        "send_trade_offer",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("preview must not send offers")),
    )
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat_id, text, **_kwargs: outputs.append(str(text)))

    bot.pricing_preview_cmd(_message())

    assert f"результат: {expected_label} {expected_profit}" in outputs[-1].lower()
    assert "цены и лоты не изменялись" in outputs[-1].lower()


def test_pricing_dry_run_uses_explicit_inputs_without_mutating_catalog(monkeypatch):
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    audit_events = []
    monkeypatch.setattr(
        bot,
        "_append_catalog_audit",
        lambda *args: (audit_events.append(args) or True),
    )
    def forbidden_write(*_args, **_kwargs):
        raise AssertionError("pricing dry-run must not mutate catalog, ledger, or send a Steam offer")

    monkeypatch.setattr(bot, "save_catalog", forbidden_write)
    monkeypatch.setattr(bot, "save_json", forbidden_write)
    monkeypatch.setattr(bot, "send_trade_offer", forbidden_write)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    message = _message()
    message.text = "/pricing_dry_run 100 0.10 0.20 120"
    bot.pricing_dry_run_cmd(message)
    assert "DRY RUN" in outputs[-1]
    assert "142.857" in outputs[-1]
    assert "каталог и лоты не изменялись" in outputs[-1]
    assert "записано в локальный журнал" in outputs[-1]
    assert len(audit_events) == 1
    event, product_id, actor_id, details = audit_events[0]
    assert (event, product_id, actor_id) == ("pricing_dry_run", "manual-input", 42)
    assert details["inputs"] == {
        "cost": "100", "fee_fraction": "0.10", "target_margin": "0.20", "base_price": "120",
    }
    assert details["status"] == "dry_run"
    assert details["proposed_price"].startswith("142.857")


def test_pricing_dry_run_reports_audit_persistence_failure_without_live_changes(monkeypatch):
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args: False)
    monkeypatch.setattr(
        bot,
        "save_catalog",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("dry-run must not save catalog")),
    )
    monkeypatch.setattr(
        bot,
        "send_trade_offer",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("dry-run must not send offers")),
    )
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat, text, **_kwargs: outputs.append(str(text)))
    message = _message()
    message.text = "/pricing_dry_run 100 0.10 0.20 120"

    bot.pricing_dry_run_cmd(message)

    assert "рассчитано, но не сохранено в журнале" in outputs[-1]
    assert "DRY RUN" in outputs[-1]


def test_pricing_dry_run_rejects_invalid_margin_and_non_admin(monkeypatch):
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    message = _message()
    message.text = "/pricing_dry_run 100 0.1 1 150"
    bot.pricing_dry_run_cmd(message)
    assert "заблокирован" in outputs[-1]
    before = len(outputs)
    bot.pricing_dry_run_cmd(_message(admin_id=99))
    assert len(outputs) == before
