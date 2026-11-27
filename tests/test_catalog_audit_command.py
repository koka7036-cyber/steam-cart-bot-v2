"""Behavioral tests for the local catalog audit Telegram command."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private"), from_user=SimpleNamespace(id=admin_id), text="/catalog_audit", message_id=1)


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return outputs


def test_catalog_audit_command_reports_empty_log(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog_events", lambda path, limit: ())
    bot.catalog_audit_cmd(_message())
    assert outputs and "Журнал пуст" in outputs[-1]
    assert "локальные изменения метаданных" in outputs[-1]


def test_catalog_audit_command_renders_local_events(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog_events", lambda path, limit: ({"event": "quantity_set", "product_id": "cards", "details": {"quantity": 3}},))
    bot.catalog_audit_cmd(_message())
    assert outputs and "quantity_set" in outputs[-1] and "cards" in outputs[-1] and "количество=3" in outputs[-1]


def test_catalog_audit_command_fails_closed_on_corrupt_log(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog_events", lambda path, limit: (_ for _ in ()).throw(ValueError("bad")))
    bot.catalog_audit_cmd(_message())
    assert outputs and "Журнал каталога повреждён" in outputs[-1]


def test_catalog_audit_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog_events", lambda path, limit: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.catalog_audit_cmd(_message(admin_id=99))
    assert outputs == []
