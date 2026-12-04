"""Isolated Telegram-handler tests for catalog wizard persistence failures."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from catalog_wizard import CatalogWizardDraft
from product_model import Product


def _finished_draft() -> CatalogWizardDraft:
    draft = CatalogWizardDraft()
    for value in (
        "id-1", "digital", "Name", "local", "source-1", "5", "9", "rub", "2", "manual",
    ):
        _prompt, product = draft.advance(value)
        assert product is None
    return draft


def _message(value: str = "low"):
    return SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text=value,
        message_id=1,
    )


@pytest.mark.parametrize("failure", ("storage", "duplicate"))
def test_final_wizard_failure_discards_completed_draft_without_claiming_success(monkeypatch, failure):
    draft = _finished_draft()
    drafts = {42: draft}
    outputs = []
    audit = []
    save_calls = []
    existing = Product(
        "id-1", "digital", "Existing", "local", "source-1",
        Decimal("5"), Decimal("9"), "RUB", 2, "manual", "low",
    )
    monkeypatch.setattr(bot, "catalog_wizard_drafts", drafts)
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (existing,) if failure == "duplicate" else ())

    def save(_path, _products):
        save_calls.append(True)
        if failure == "storage":
            raise OSError("synthetic disk failure")

    monkeypatch.setattr(bot, "save_catalog", save)
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *args: audit.append(args) or True)
    monkeypatch.setattr(bot, "save_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not write runtime ledgers")))
    monkeypatch.setattr(bot, "send_trade_offer", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not send a Steam offer")))
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat_id, text, **_kwargs: outputs.append(str(text)))

    bot.handle_all_messages(_message())

    assert 42 not in drafts
    assert save_calls == ([True] if failure == "storage" else [])
    assert audit == []
    assert outputs and "черновик сброшен" in outputs[-1].lower()
    assert "добавлен в локальный каталог" not in outputs[-1]


@pytest.mark.parametrize(
    ("chat_id", "chat_type", "sender_id"),
    ((-10042, "group", 42), (99, "private", 99)),
)
def test_catalog_wizard_draft_is_not_advanced_from_group_or_non_admin_chat(
    monkeypatch, chat_id, chat_type, sender_id
):
    draft = CatalogWizardDraft()
    outputs = []
    monkeypatch.setattr(bot, "catalog_wizard_drafts", {42: draft})
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat_id, text, **_kwargs: outputs.append(str(text)))
    message = SimpleNamespace(
        chat=SimpleNamespace(id=chat_id, type=chat_type),
        from_user=SimpleNamespace(id=sender_id),
        text="unexpected wizard input",
        message_id=1,
    )

    bot.handle_all_messages(message)

    assert draft.values == {}
    assert outputs == []
