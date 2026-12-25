"""Behavioral tests for the read-only financial preview Telegram command."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parents[1] / "tests" / ".runtime-test"))

import bot  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private"), from_user=SimpleNamespace(id=admin_id), text="/financial_preview", message_id=1)


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot, "load_financial_expenses", lambda path: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return outputs


def test_financial_preview_command_renders_explicit_report(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: ({"confirmed": True},))
    monkeypatch.setattr(bot, "build_financial_preview", lambda records: "💼 Выручка: <b>100</b>; Read-only")
    bot.financial_preview_cmd(_message())
    assert outputs and "Выручка" in outputs[-1] and "Read-only" in outputs[-1]


def test_financial_preview_command_fails_closed_on_corrupt_file(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.financial_preview_cmd(_message())
    assert outputs and "Финансовый отчёт заблокирован" in outputs[-1]


def test_financial_preview_command_handles_empty_records(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: ())
    monkeypatch.setattr(bot, "build_financial_preview", lambda records: "💼 Нет подтверждённых записей; расчёт неполный. Read-only")
    bot.financial_preview_cmd(_message())
    assert outputs and "Нет подтверждённых записей" in outputs[-1]


def test_financial_preview_command_includes_store_expenses(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: ({
        "confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
        "refunds": "0", "expenses": "3", "currency": "RUB",
    },))
    monkeypatch.setattr(bot, "load_financial_expenses", lambda path: {
        "version": 1, "scope": "unallocated", "complete": True, "currency": "RUB",
        "entries": [{"id": "test", "confirmed": True, "amount": "7", "occurred_at": "2026-01-01T00:00:00Z"}],
    })
    bot.financial_preview_cmd(_message())
    assert "Чистая прибыль магазина — 30 RUB" in outputs[-1]


def test_financial_preview_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.financial_preview_cmd(_message(admin_id=99))
    assert outputs == []

def test_financial_preview_command_selects_currency_without_combining(monkeypatch):
    outputs = _prepare(monkeypatch)
    row = {"confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
           "refunds": "0", "expenses": "0", "currency": "RUB"}
    monkeypatch.setattr(bot, "load_financial_records", lambda path: (row, {**row, "currency": "USD", "revenue": "20"}))
    message = _message()
    message.text += " USD"
    bot.financial_preview_cmd(message)
    assert "Валюта отчёта: <b>USD</b>" in outputs[-1]
    assert "Выручка: <b>20</b>" in outputs[-1]
    assert "Выручка: <b>100</b>" not in outputs[-1]
    assert "Чистая прибыль магазина —" not in outputs[-1]


def test_financial_preview_command_rejects_invalid_currency(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    message = _message()
    message.text += " USD RUB"
    bot.financial_preview_cmd(message)
    assert "Формат:" in outputs[-1]

def test_financial_preview_command_rejects_unknown_currency(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: (
        {"confirmed": True, "revenue": "10", "cost": "1", "commission": "0", "currency": "RUB"},))
    message = _message()
    message.text += " EUR"
    bot.financial_preview_cmd(message)
    assert "Валюта отсутствует" in outputs[-1]


def test_financial_preview_command_normalizes_selected_currency(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_financial_records", lambda path: (
        {"confirmed": True, "revenue": "10", "cost": "1", "commission": "0", "currency": " usd "},))
    message = _message()
    message.text += " usd"
    bot.financial_preview_cmd(message)
    assert "Валюта отчёта: <b>USD</b>" in outputs[-1]
    assert "Выручка: <b>10</b>" in outputs[-1]
