"""Проверки загрузки безопасного списка поставщиков из окружения."""

import json

import pytest

from supplier_http import настройки_поставщиков_из_окружения


def test_provider_registry_loads_multiple_settings_and_monitor_opt_in(monkeypatch):
    monkeypatch.setenv(
        "SUPPLIER_PROVIDERS_JSON",
        json.dumps([
            {"name": "one", "catalog_url": "https://one.example.test/catalog", "token": "secret-one"},
            {
                "name": "two",
                "catalog_url": "https://two.example.test/catalog",
                "monitor_interval_seconds": 900,
            },
        ]),
    )

    providers = настройки_поставщиков_из_окружения()

    assert [item.имя for item in providers] == ["one", "two"]
    assert providers[0].токен == "secret-one"
    assert providers[0].monitor_interval_seconds is None
    assert providers[1].monitor_interval_seconds == 900
    assert "secret-one" not in repr(providers[0])


@pytest.mark.parametrize("payload", [
    "{}",
    "[{}]",
    "[{\"name\":\"one\",\"catalog_url\":\"http://one.example.test/catalog\"}]",
    "[{\"name\":\"one\",\"catalog_url\":\"https://one.example.test/catalog\",\"monitor_interval_seconds\":899}]",
])
def test_provider_registry_rejects_malformed_or_unsafe_entries(monkeypatch, payload):
    monkeypatch.setenv("SUPPLIER_PROVIDERS_JSON", payload)

    with pytest.raises(ValueError):
        настройки_поставщиков_из_окружения()


def test_provider_registry_rejects_duplicate_providers(monkeypatch):
    entry = {"name": "same", "catalog_url": "https://same.example.test/catalog"}
    monkeypatch.setenv("SUPPLIER_PROVIDERS_JSON", json.dumps([entry, entry]))

    with pytest.raises(ValueError, match="дублироваться"):
        настройки_поставщиков_из_окружения()


def test_provider_registry_rejects_oversized_json(monkeypatch):
    payload = json.dumps({"name": "one", "catalog_url": "https://one.example.test/catalog"})
    monkeypatch.setenv("SUPPLIER_PROVIDERS_JSON", "[" + payload + "]" + " " * 20_000)

    with pytest.raises(ValueError, match="размер"):
        настройки_поставщиков_из_окружения()


def test_provider_registry_rejects_oversized_or_multiline_secrets(monkeypatch):
    monkeypatch.setenv(
        "SUPPLIER_PROVIDERS_JSON",
        json.dumps([{
            "name": "one",
            "catalog_url": "https://one.example.test/catalog",
            "token": "secret\nheader",
        }]),
    )

    with pytest.raises(ValueError):
        настройки_поставщиков_из_окружения()


def test_provider_registry_rejects_unrepresentably_large_timeout(monkeypatch):
    monkeypatch.setenv(
        "SUPPLIER_PROVIDERS_JSON",
        json.dumps([{
            "name": "one",
            "catalog_url": "https://one.example.test/catalog",
            "timeout_seconds": 10 ** 400,
        }]),
    )

    with pytest.raises(ValueError):
        настройки_поставщиков_из_окружения()


def test_provider_registry_converts_excessive_json_nesting_to_safe_configuration_error(monkeypatch):
    monkeypatch.setenv("SUPPLIER_PROVIDERS_JSON", "[" * 8000 + "0" + "]" * 8000)

    with pytest.raises(ValueError, match="повреждён"):
        настройки_поставщиков_из_окружения()


def test_provider_registry_preserves_legacy_single_provider_environment(monkeypatch):
    monkeypatch.delenv("SUPPLIER_PROVIDERS_JSON", raising=False)
    monkeypatch.setenv("SUPPLIER_NAME", "legacy")
    monkeypatch.setenv("SUPPLIER_CATALOG_URL", "https://legacy.example.test/catalog")

    providers = настройки_поставщиков_из_окружения()

    assert len(providers) == 1
    assert providers[0].имя == "legacy"


def test_provider_registry_rejects_ambiguous_legacy_and_json_configuration(monkeypatch):
    monkeypatch.setenv(
        "SUPPLIER_PROVIDERS_JSON",
        "[{\"name\":\"one\",\"catalog_url\":\"https://one.example.test/catalog\"}]",
    )
    monkeypatch.setenv("SUPPLIER_NAME", "legacy")
    monkeypatch.setenv("SUPPLIER_CATALOG_URL", "https://legacy.example.test/catalog")

    with pytest.raises(ValueError, match="одновременно"):
        настройки_поставщиков_из_окружения()
