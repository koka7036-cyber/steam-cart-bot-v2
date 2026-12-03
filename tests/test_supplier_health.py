from __future__ import annotations

import pytest

from supplier_health import компонент_состояния_поставщика, записать_результат_каталога
from system_status import Состояние


def test_missing_supplier_health_is_unknown_without_creating_a_file(tmp_path):
    path = tmp_path / "supplier_health.json"

    component = компонент_состояния_поставщика(path, сейчас=1000)

    assert component.состояние is Состояние.НЕИЗВЕСТНО
    assert "ещё не выполнялась" in component.подробности
    assert not path.exists()


def test_recent_success_is_reported_as_last_observation(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=True, длительность_мс=73, время=900)

    component = компонент_состояния_поставщика(path, сейчас=1000)

    assert component.состояние is Состояние.ОК
    assert component.задержка_мс == 73
    assert "прошёл 1 мин. назад" in component.подробности
    assert "панель не выполняет запросы" in component.подробности


def test_old_success_becomes_unknown_warning_instead_of_current_health(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=True, длительность_мс=25, время=1)

    component = компонент_состояния_поставщика(path, сейчас=2000)

    assert component.состояние is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert "наблюдение устарело" in component.подробности


def test_recent_failure_uses_safe_generic_error(tmp_path):
    path = tmp_path / "supplier_health.json"
    записать_результат_каталога(path, успех=False, длительность_мс=1000, время=950)

    component = компонент_состояния_поставщика(path, сейчас=1000)

    assert component.состояние is Состояние.ОШИБКА
    assert component.ошибка == "Последний запрос каталога поставщика завершился ошибкой."
    assert "панель не выполняет запросы" in component.подробности


@pytest.mark.parametrize(
    "contents",
    (
        '{"version":1,"version":1,"checked_at":900,"success":true,"duration_ms":5}',
        '{"version":1,"checked_at":900,"success":true,"duration_ms":5,"token":"private"}',
        '{"version":true,"checked_at":900,"success":true,"duration_ms":5}',
        '{"version":1,"checked_at":900,"success":1,"duration_ms":5}',
        '{"version":1,"checked_at":900,"success":true,"duration_ms":true}',
    ),
)
def test_corrupt_or_unexpected_supplier_health_state_fails_closed(tmp_path, contents):
    path = tmp_path / "supplier_health.json"
    path.write_text(contents, encoding="utf-8")

    component = компонент_состояния_поставщика(path, сейчас=1000)

    assert component.состояние is Состояние.ОШИБКА
    assert "private" not in component.ошибка


def test_oversized_supplier_health_state_fails_closed(tmp_path):
    import supplier_health

    path = tmp_path / "supplier_health.json"
    path.write_bytes(b" " * (supplier_health._MAX_STATE_BYTES + 1))

    component = компонент_состояния_поставщика(path, сейчас=1000)

    assert component.состояние is Состояние.ОШИБКА


@pytest.mark.parametrize("value", (True, -1, 120_001, 1.5))
def test_invalid_catalog_duration_is_rejected_without_write(tmp_path, value):
    path = tmp_path / "supplier_health.json"

    with pytest.raises(ValueError):
        записать_результат_каталога(path, успех=True, длительность_мс=value)

    assert not path.exists()
