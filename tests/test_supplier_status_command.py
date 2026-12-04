"""Behavioral tests for the admin-only supplier settings status command."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from supplier_http import HTTPНастройкиПоставщика  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="/suppliers",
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


def test_supplier_status_reports_unconfigured_without_network(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: None)
    bot.suppliers_status_cmd(_message())
    assert outputs and "не настроен" in outputs[-1]
    assert "Токен: задан" not in outputs[-1]


def test_supplier_status_redacts_token_in_configured_settings(monkeypatch):
    outputs = _prepare(monkeypatch)
    settings = HTTPНастройкиПоставщика("api", "https://example.invalid/catalog?key=private", "private-token")
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    bot.suppliers_status_cmd(_message())
    assert outputs and "Токен: задан" in outputs[-1]
    assert "private-token" not in outputs[-1]
    assert "key=private" not in outputs[-1]


def test_supplier_status_lists_multiple_configurations_without_exposing_tokens(monkeypatch):
    import json

    outputs = _prepare(monkeypatch)
    monkeypatch.setenv(
        "SUPPLIER_PROVIDERS_JSON",
        json.dumps([
            {"name": "one", "catalog_url": "https://one.example.test/catalog", "token": "token-one"},
            {
                "name": "two",
                "catalog_url": "https://two.example.test/catalog",
                "monitor_interval_seconds": 900,
            },
        ]),
    )

    bot.suppliers_status_cmd(_message())

    assert outputs and "Поставщик 1" in outputs[-1] and "Поставщик 2" in outputs[-1]
    assert "token-one" not in outputs[-1]
    assert "Фоновая проверка: выключена" in outputs[-1]
    assert "каждые 15 мин." in outputs[-1]


def test_supplier_status_reports_invalid_configuration_without_network(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: (_ for _ in ()).throw(ValueError("private-token")))
    bot.suppliers_status_cmd(_message())
    assert outputs and "Конфигурация поставщика заблокирована: ValueError" in outputs[-1]
    assert "private-token" not in outputs[-1]


def test_supplier_status_is_read_only_and_never_creates_http_client(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = {
        "SUPPLIER_NAME": "synthetic-provider",
        "SUPPLIER_CATALOG_URL": "https://example.invalid/catalog?key=synthetic",
        "SUPPLIER_TOKEN": "synthetic-token",
        "SUPPLIER_TIMEOUT": "7",
    }
    for key, value in original.items():
        monkeypatch.setenv(key, value)

    def forbidden_http_client(*_args, **_kwargs):
        raise AssertionError("status command must not create a supplier HTTP client")

    monkeypatch.setattr(bot, "HTTPПоставщикТолькоЧтение", forbidden_http_client)
    bot.suppliers_status_cmd(_message())

    assert outputs and "Поставщик (read-only)" in outputs[-1]
    assert "synthetic-token" not in outputs[-1]
    assert {key: os.environ.get(key) for key in original} == original


def test_supplier_status_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.suppliers_status_cmd(_message(admin_id=99))
    assert outputs == []
