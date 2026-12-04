import json
import pytest

from supplier_http import (
    HTTPНастройкиПоставщика,
    HTTPПоставщикТолькоЧтение,
    LittleFoxCatalogAdapter,
    настройки_из_окружения,
    список_настроек_из_окружения,
)
from log_redaction import redact_text


def test_supplier_settings_are_loaded_from_environment(monkeypatch):
    monkeypatch.setenv("X_NAME", "api")
    monkeypatch.setenv("X_CATALOG_URL", "https://example.invalid/catalog")
    monkeypatch.setenv("X_TOKEN", "runtime-secret")
    settings = настройки_из_окружения("X_")
    assert settings.имя == "api"
    assert settings.url_каталога.endswith("catalog")
    assert settings.токен == "runtime-secret"


def test_partial_supplier_environment_is_rejected(monkeypatch):
    monkeypatch.setenv("X_NAME", "api")
    monkeypatch.delenv("X_CATALOG_URL", raising=False)
    with pytest.raises(ValueError):
        настройки_из_окружения("X_")


def test_provider_registry_loads_multiple_read_only_configurations(monkeypatch):
    monkeypatch.setenv(
        "X_PROVIDERS_JSON",
        '[{"name":"LittleFox","catalog_url":"https://api.example.test/catalog",'
        '"token":"private-token","adapter":"littlefox"},'
        '{"name":"Generic","catalog_url":"https://generic.example.test/catalog"}]',
    )

    settings = список_настроек_из_окружения("X_")

    assert len(settings) == 2
    assert settings[0].имя == "LittleFox"
    assert settings[0].тип_адаптера == "littlefox"
    assert settings[0].токен == "private-token"
    assert "private-token" not in repr(settings[0])
    assert "private-token" not in redact_text("provider echoed private-token")
    assert settings[1].имя == "Generic"
    assert settings[1].тип_адаптера == "default"
    assert настройки_из_окружения("X_") == settings[0]


@pytest.mark.parametrize(
    "payload",
    (
        '{"bad":"shape"}',
        '[{"name":"A","catalog_url":"https://a.example.test/c","token":"x","extra":1}]',
        '[{"name":"A","catalog_url":"https://a.example.test/c"},'
        '{"name":"a","catalog_url":"https://a.example.test/c?token=other"}]',
        '[{"name":"A","catalog_url":"https://a.example.test/c","adapter":"unknown"}]',
        '[{"name":"A","catalog_url":"http://a.example.test/c"}]',
        '[{"name":"A","catalog_url":"https://a.example.test/c","token":"x"},'
        '{"name":"A","catalog_url":"https://a.example.test/c","token":"y"}]',
        '[{"name":"A","name":"B","catalog_url":"https://a.example.test/c"}]',
        '[{"name":"A","catalog_url":"https://a.example.test/c","timeout":NaN}]',
        '[{"name":"A","catalog_url":"https://a.example.test/c","token":"x\\r\\nInjected: yes"}]',
    ),
)
def test_provider_registry_rejects_invalid_or_ambiguous_configurations(monkeypatch, payload):
    monkeypatch.setenv("X_PROVIDERS_JSON", payload)

    with pytest.raises(ValueError):
        список_настроек_из_окружения("X_")


def test_provider_registry_preserves_legacy_single_provider_environment(monkeypatch):
    monkeypatch.delenv("SUPPLIER_PROVIDERS_JSON", raising=False)
    monkeypatch.setenv("SUPPLIER_NAME", "legacy")
    monkeypatch.setenv("SUPPLIER_CATALOG_URL", "https://legacy.example.test/catalog")

    settings = список_настроек_из_окружения()

    assert len(settings) == 1
    assert settings[0].имя == "legacy"
    assert настройки_из_окружения() == settings[0]


def test_registry_selects_littlefox_read_only_adapter_without_network_call():
    settings = HTTPНастройкиПоставщика(
        "LittleFox", "https://littlefox-api.ru/api/v1/products", тип_адаптера="littlefox",
    )

    client = HTTPПоставщикТолькоЧтение(settings, get=lambda *_args, **_kwargs: None)

    assert isinstance(client._adapter, LittleFoxCatalogAdapter)


def test_provider_registry_limits_number_of_entries(monkeypatch):
    providers = [
        {"name": f"provider-{index}", "catalog_url": f"https://p{index}.example.test/catalog"}
        for index in range(33)
    ]
    monkeypatch.setenv("X_PROVIDERS_JSON", json.dumps(providers))

    with pytest.raises(ValueError, match="1 до 32"):
        список_настроек_из_окружения("X_")


def test_provider_registry_rejects_timeout_integer_too_large_for_float(monkeypatch):
    payload = json.dumps([{
        "name": "A",
        "catalog_url": "https://a.example.test/c",
        "timeout": 10**400,
    }])
    monkeypatch.setenv("X_PROVIDERS_JSON", payload)

    with pytest.raises(ValueError):
        список_настроек_из_окружения("X_")
