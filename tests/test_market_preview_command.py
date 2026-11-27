"""Behavioral tests for the local market preview Telegram command."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private"), from_user=SimpleNamespace(id=admin_id), text="/market_preview", message_id=1)


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return outputs


def test_market_preview_command_renders_saved_history(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "build_market_preview", lambda products, path: "📊 Сохранённая история; Read-only")
    bot.market_preview_cmd(_message())
    assert outputs and "Сохранённая история" in outputs[-1] and "Read-only" in outputs[-1]


def test_market_preview_command_reports_missing_history(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "build_market_preview", lambda products, path: "📊 Нет снимков рынка; Read-only")
    bot.market_preview_cmd(_message())
    assert outputs and "Нет снимков рынка" in outputs[-1]


def test_market_preview_command_fails_closed_on_corrupt_history(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.market_preview_cmd(_message())
    assert outputs and "Рыночная история заблокирована" in outputs[-1]


def test_market_preview_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.market_preview_cmd(_message(admin_id=99))
    assert outputs == []
