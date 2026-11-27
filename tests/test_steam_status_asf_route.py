"""Behavioral read-only coverage for the Steam status menu route."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402


def test_steam_status_menu_uses_read_only_asf_probe(monkeypatch):
    outputs = []
    calls = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {},
    )
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda value: False)
    monkeypatch.setattr(bot, "проверить_доступность_asf", lambda: (True, "ok"))
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    message = SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text="📡 Статус Steam",
        message_id=1,
    )
    bot.handle_all_messages(message)
    assert outputs and "ASF: доступен" in outputs[-1]
    assert "покуп" not in outputs[-1].lower()
