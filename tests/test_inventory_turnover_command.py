"""Проверки защищённой команды оборачиваемости без запуска Telegram."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parents[1] / "tests" / ".runtime-test"))

import bot  # noqa: E402


def message(text="/inventory_turnover", chat_id=42, user_id=42, chat_type="private"):
    return SimpleNamespace(text=text, chat=SimpleNamespace(id=chat_id, type=chat_type),
                           from_user=SimpleNamespace(id=user_id))


def prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(bot, "load_json", lambda *_: {"admin_id": 42})
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, **kwargs: outputs.append((chat_id, text)))
    return outputs


def test_command_uses_shared_calculation(monkeypatch):
    outputs = prepare(monkeypatch)
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    source = {"version": 1, "scope": "store", "valuation": "cost", "sales_complete": True,
              "currency": "RUB", "coverage_start": (today - timedelta(days=30)).isoformat(),
              "coverage_end": yesterday.isoformat(),
              "values": [{"date": (today - timedelta(days=i)).isoformat(), "confirmed": True, "amount": "100"}
                         for i in range(1, 31)]}
    sales = ({"confirmed": True, "cost": "50", "currency": "RUB",
              "occurred_at": yesterday.isoformat() + "T12:00:00Z"},)
    monkeypatch.setattr(bot, "load_turnover_inputs", lambda _: (sales, source))
    bot.inventory_turnover_cmd(message("/inventory_turnover 30d"))
    assert outputs[0][0] == 42
    assert "Оборотов за период — 0.5000" in outputs[0][1]
    assert "Дней в запасе при таком темпе — 60.00" in outputs[0][1]


def test_command_rejects_non_admin_and_invalid_period_before_reading(monkeypatch):
    outputs = prepare(monkeypatch)
    def forbidden(_):
        raise AssertionError("Чтение запрещено")
    monkeypatch.setattr(bot, "load_turnover_inputs", forbidden)
    for msg in (message(chat_id=99), message(user_id=99), message(chat_type="group")):
        bot.inventory_turnover_cmd(msg)
    assert not outputs
    bot.inventory_turnover_cmd(message("/inventory_turnover all"))
    assert "Укажите период" in outputs[0][1]


def test_command_reports_missing_and_corrupt_sources(monkeypatch):
    outputs = prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_turnover_inputs", lambda _: None)
    bot.inventory_turnover_cmd(message())
    assert "отсутствует" in outputs[-1][1]
    def corrupted(_):
        raise ValueError("corrupted")
    monkeypatch.setattr(bot, "load_turnover_inputs", corrupted)
    bot.inventory_turnover_cmd(message())
    assert "требуют проверки" in outputs[-1][1]
