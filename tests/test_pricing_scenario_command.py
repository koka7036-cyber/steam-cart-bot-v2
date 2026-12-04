"""Telegram scenario pricing preview uses the shared read-only calculator."""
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


def _message(admin_id=42, text=""):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text=text,
    )


def _product():
    return Product("p1", "cards", "Набор <карточек>", "local", "s1", Decimal("5"), Decimal("9"), "RUB", 2, "manual", "low")


def _row():
    return {
        "товар_id": "p1",
        "название": "Набор <карточек>",
        "валюта": "RUB",
        "цена_сейчас": "9.00",
        "себестоимость_сценария": "5.00",
        "минимальная_цена": "6.00",
        "минимум_рынка": "10.00",
        "валюта_рынка": "RUB",
        "предложенная_цена": "11.00",
        "прибыль_после_комиссии": "5.00",
        "изменение_процентов": "22.22",
        "статус": "dry_run",
        "причина": "Расчёт выполнен; изменение требует ручной проверки.",
        "снимок_utc": "2026-12-03T00:00:00Z",
    }


def _snapshot(mode="safe"):
    return {
        "лимит": 5,
        "обрезано": False,
        "режим": mode,
        "целевая_маржа": "0.15",
        "комиссия_продажи": "0.05",
        "комиссия_поставщика": "0.25",
        "лимит_изменения_процентов": "20",
        "товары": [_row()],
    }


def _setup(monkeypatch, provider=None):
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_product(),))
    if provider is not None:
        monkeypatch.setattr(bot, "build_pricing_dashboard_snapshot", provider)
    outputs = []
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat_id, text, **_kwargs: outputs.append(str(text)))
    return outputs


def test_scenario_command_uses_shared_builder_and_shows_russian_dry_run(monkeypatch):
    calls = []
    outputs = _setup(monkeypatch, lambda *args, **kwargs: (calls.append((args, kwargs)) or _snapshot()))
    message = _message(text="/pricing_scenario безопасный 0.15 0.05 0.25 20")

    bot.pricing_scenario_cmd(message)

    assert calls == [(((_product(),), bot.MARKET_HISTORY_FILE), {
        "mode": "safe", "margin": "0.15", "sale_fee": "0.05", "supplier_fee": "0.25",
        "max_change_percent": "20", "limit": 5,
    })]
    assert "DRY RUN" in outputs[-1]
    assert "безопасный" in outputs[-1].lower()
    assert "&lt;карточек&gt;" in outputs[-1]
    assert "11.00 RUB" in outputs[-1]
    assert "цены, лоты и данные не изменялись" in outputs[-1].lower()


def test_scenario_command_supports_competitive_mode_and_bounded_limit(monkeypatch):
    calls = []
    outputs = _setup(monkeypatch, lambda *args, **kwargs: (calls.append(kwargs) or _snapshot("competitive")))
    message = _message(text="/pricing_scenario competitive 0.15 0.05 0.25 20 8")

    bot.pricing_scenario_cmd(message)

    assert calls[0]["mode"] == "competitive"
    assert calls[0]["limit"] == 8
    assert "конкурентный" in outputs[-1].lower()
    assert "минимум рынка: 10.00 RUB" in outputs[-1]
    assert "2026-12-03T00:00:00Z" in outputs[-1]


@pytest.mark.parametrize("text", (
    "/pricing_scenario",
    "/pricing_scenario unknown 0.15 0.05 0.25 20",
    "/pricing_scenario safe 0.8 0.3 0.25 20",
    "/pricing_scenario safe 0.15 0.05 -1 20",
    "/pricing_scenario safe 0.15 0.05 0.25 101",
    "/pricing_scenario safe 0.15 0.05 0.25 20 11",
))
def test_scenario_command_rejects_bad_inputs_before_calculating(monkeypatch, text):
    outputs = _setup(monkeypatch, lambda *_args, **_kwargs: pytest.fail("invalid inputs must not call pricing builder"))

    bot.pricing_scenario_cmd(_message(text=text))

    assert "формат" in outputs[-1].lower() or "некоррект" in outputs[-1].lower()


def test_scenario_command_is_admin_only_and_has_no_persistent_or_external_side_effects(monkeypatch):
    outputs = _setup(monkeypatch, lambda *_args, **_kwargs: _snapshot())
    def forbidden(*_args, **_kwargs):
        raise AssertionError("scenario preview must not persist, audit or call trading APIs")

    monkeypatch.setattr(bot, "save_catalog", forbidden)
    monkeypatch.setattr(bot, "save_json", forbidden)
    monkeypatch.setattr(bot, "_append_catalog_audit", forbidden)
    monkeypatch.setattr(bot, "send_trade_offer", forbidden)

    bot.pricing_scenario_cmd(_message(admin_id=7, text="/pricing_scenario safe 0.15 0.05 0.25 20"))
    assert outputs == []
    group_message = _message(text="/pricing_scenario safe 0.15 0.05 0.25 20")
    group_message.chat.type = "group"
    bot.pricing_scenario_cmd(group_message)
    assert outputs == []

    bot.pricing_scenario_cmd(_message(text="/pricing_scenario safe 0.15 0.05 0.25 20"))
    assert "DRY RUN" in outputs[-1]


def test_scenario_button_is_in_tools_menu_and_opens_command_help(monkeypatch):
    outputs = _setup(monkeypatch)
    bot.admin_menu_state[42] = "tools"

    keyboard = bot.build_admin_keyboard()
    buttons = [button["text"] for row in keyboard.keyboard for button in row]
    assert "💹 Сценарий цены" in buttons

    bot.handle_all_messages(_message(text="💹 Сценарий цены"))
    assert "/pricing_scenario safe|competitive" in outputs[-1]


def test_scenario_command_truncates_at_row_boundaries_with_valid_html(monkeypatch):
    payload = _snapshot()
    payload["лимит"] = 10
    payload["товары"] = [
        {
            **_row(),
            "название": "<" * 200,
            "товар_id": "<" * 128,
            "статус": "остановить",
            "предложенная_цена": None,
            "причина": "<" * 128,
        }
        for _ in range(10)
    ]
    outputs = _setup(monkeypatch, lambda *_args, **_kwargs: payload)

    bot.pricing_scenario_cmd(_message(text="/pricing_scenario safe 0.15 0.05 0.25 20 10"))

    report = outputs[-1]
    assert len(report) <= 3500
    assert "список сокращён" in report
    assert report.count("<b>") == report.count("</b>")
    assert report.count("<code>") == report.count("</code>")
    assert report.endswith("Цены, лоты и данные не изменялись.")
