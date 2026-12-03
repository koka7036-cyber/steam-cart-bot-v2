from __future__ import annotations

import pytest
from types import SimpleNamespace

from supplier_health import (
    компонент_состояния_поставщика,
    отпечаток_конфигурации_поставщика,
    записать_результат_каталога,
)
from system_status import Состояние

FINGERPRINT = "a" * 64


def test_missing_supplier_health_is_unknown_without_creating_a_file(tmp_path):
    path = tmp_path / "supplier_health.json"

    component = компонент_состояния_поставщика(path, provider_fingerprint=None, сейчас=1000)

    assert component.состояние is Состояние.НЕИЗВЕСТНО
    assert "Поставщик не настроен" in component.подробности
    assert not path.exists()


def test_recent_success_is_reported_as_last_observation(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=True, длительность_мс=73, provider_fingerprint=FINGERPRINT, время=900)

    component = компонент_состояния_поставщика(path, provider_fingerprint=FINGERPRINT, сейчас=1000)

    assert component.состояние is Состояние.ОК
    assert component.задержка_мс == 73
    assert "прошёл 1 мин. назад" in component.подробности
    assert "панель не выполняет запросы" in component.подробности


def test_legacy_observation_requires_recheck_instead_of_being_treated_as_corrupt(tmp_path):
    path = tmp_path / "supplier_health.json"
    path.write_text(
        '{"version":1,"checked_at":900,"success":true,"duration_ms":73}',
        encoding="utf-8",
    )

    component = компонент_состояния_поставщика(path, provider_fingerprint=FINGERPRINT, сейчас=1000)

    assert component.состояние is Состояние.НЕИЗВЕСТНО
    assert "явную проверку каталога" in component.подробности


def test_old_success_becomes_unknown_warning_instead_of_current_health(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=True, длительность_мс=25, provider_fingerprint=FINGERPRINT, время=1)

    component = компонент_состояния_поставщика(path, provider_fingerprint=FINGERPRINT, сейчас=2000)

    assert component.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert "наблюдение устарело" in component.подробности


def test_recent_failure_uses_safe_generic_error(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=False, длительность_мс=1000, provider_fingerprint=FINGERPRINT, время=950)

    component = компонент_состояния_поставщика(path, provider_fingerprint=FINGERPRINT, сейчас=1000)

    assert component.состояние is Состояние.ОШИБКА
    assert component.ошибка == "Последний запрос каталога поставщика завершился ошибкой."
    assert "панель не выполняет запросы" in component.подробности


@pytest.mark.parametrize(
    "contents",
    (
        '{"version":2,"version":2,"checked_at":900,"success":true,"duration_ms":5,"provider_fingerprint":"' + FINGERPRINT + '"}',
        '{"version":2,"checked_at":900,"success":true,"duration_ms":5,"provider_fingerprint":"' + FINGERPRINT + '","token":"private"}',
        '{"version":true,"checked_at":900,"success":true,"duration_ms":5,"provider_fingerprint":"' + FINGERPRINT + '"}',
        '{"version":2,"checked_at":900,"success":1,"duration_ms":5,"provider_fingerprint":"' + FINGERPRINT + '"}',
        '{"version":2,"checked_at":900,"success":true,"duration_ms":true,"provider_fingerprint":"' + FINGERPRINT + '"}',
        '{"version":2,"checked_at":900,"success":true,"duration_ms":5,"provider_fingerprint":"invalid"}',
    ),
)
def test_corrupt_or_unexpected_supplier_health_state_fails_closed(tmp_path, contents):
    path = tmp_path / "supplier_health.json"
    path.write_text(contents, encoding="utf-8")

    component = компонент_состояния_поставщика(path, provider_fingerprint=FINGERPRINT, сейчас=1000)

    assert component.состояние is Состояние.ОШИБКА
    assert "private" not in component.ошибка


def test_oversized_supplier_health_state_fails_closed(tmp_path):
    import supplier_health

    path = tmp_path / "supplier_health.json"
    path.write_bytes(b" " * (supplier_health._MAX_STATE_BYTES + 1))

    component = компонент_состояния_поставщика(path, provider_fingerprint=FINGERPRINT, сейчас=1000)

    assert component.состояние is Состояние.ОШИБКА


@pytest.mark.parametrize("value", (True, -1, 120_001, 1.5))
def test_invalid_catalog_duration_is_rejected_without_write(tmp_path, value):
    path = tmp_path / "supplier_health.json"

    with pytest.raises(ValueError):
        записать_результат_каталога(path, успех=True, длительность_мс=value, provider_fingerprint=FINGERPRINT)

    assert not path.exists()


def test_observation_is_unknown_for_a_different_provider_configuration(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=True, длительность_мс=15, provider_fingerprint=FINGERPRINT, время=990)

    component = компонент_состояния_поставщика(path, provider_fingerprint="b" * 64, сейчас=1000)

    assert component.состояние is Состояние.НЕИЗВЕСТНО
    assert "другой конфигурации" in component.подробности


def test_provider_fingerprint_tracks_endpoint_but_ignores_query_and_credentials():
    first = отпечаток_конфигурации_поставщика(
        SimpleNamespace(имя="Supplier", url_каталога="https://user:pass@example.test/v1?token=secret")
    )
    same_endpoint = отпечаток_конфигурации_поставщика(
        SimpleNamespace(имя="supplier", url_каталога="https://example.test/v1?key=another")
    )
    changed_path = отпечаток_конфигурации_поставщика(
        SimpleNamespace(имя="supplier", url_каталога="https://example.test/v2?key=another")
    )
    changed_host = отпечаток_конфигурации_поставщика(
        SimpleNamespace(имя="supplier", url_каталога="https://other.example.test/v1")
    )

    assert first == same_endpoint
    assert first != changed_path
    assert first != changed_host
    assert len(first) == 64
