import pytest

from supplier_http import настройки_из_окружения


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
