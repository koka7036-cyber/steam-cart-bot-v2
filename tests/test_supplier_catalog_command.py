"""Focused read-only Telegram tests for the external supplier catalog command."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from supplier_model import СостояниеКаталога, ТоварПоставщика  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="/supplier_catalog",
        message_id=1,
    )


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return outputs


def test_supplier_catalog_unconfigured_is_explicit_and_network_free(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: None)
    bot.supplier_catalog_cmd(_message())
    assert outputs and "не настроен" in outputs[-1]


def test_supplier_catalog_reports_supplier_error_without_import(monkeypatch):
    outputs = _prepare(monkeypatch)
    settings = SimpleNamespace(имя="api")
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda received: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(состояние=СостояниеКаталога.ОШИБКА, товары=(), ошибка="RuntimeError")
        ),
    )
    bot.supplier_catalog_cmd(_message())
    assert outputs and "недоступен" in outputs[-1]
    assert "закупки и импорт не выполнялись" in outputs[-1]


def test_supplier_catalog_renders_success_without_mutating_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    settings = SimpleNamespace(имя="api")
    item = ТоварПоставщика("api", "p1", "Card", "10", "rub", 2)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda received: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(состояние=СостояниеКаталога.УСПЕХ, товары=(item,), ошибка="")
        ),
    )
    monkeypatch.setattr(
        bot,
        "save_catalog",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("supplier catalog must not import")
        ),
    )
    bot.supplier_catalog_cmd(_message())
    assert outputs and "Card" in outputs[-1] and "p1" in outputs[-1]
    assert "Данные не импортированы" in outputs[-1]


def test_supplier_catalog_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: (_ for _ in ()).throw(AssertionError("must not be called")))
    bot.supplier_catalog_cmd(_message(admin_id=99))
    assert outputs == []
