from hashlib import sha256

import pytest

from plugin_manager import МенеджерМодулей, прочитать_состояние_модулей
from plugin_registry import ОшибкаМодуля, МанифестМодуля


PACKAGE = b"opaque fake plugin package"


def manifest(name="catalog", version="1.0.0", **changes):
    values = {
        "название": name,
        "версия": version,
        "автор_источник": "local-test-source",
        "контрольная_сумма": sha256(PACKAGE).hexdigest(),
        "совместимая_версия_проекта": ">=2.0",
        "лицензия": "MIT (заявлено поставщиком)",
    }
    values.update(changes)
    return МанифестМодуля(**values)


def manager(path, *, authorize=lambda actor, action, name: True, verify=lambda item, data: True):
    return МенеджерМодулей(path, authorize=authorize, verify_source=verify, clock=lambda: 1000.0)


def test_install_repeat_state_transitions_and_summary_never_exposes_package(tmp_path):
    service = manager(tmp_path / "plugins.sqlite")
    service.установить(manifest(), PACKAGE, actor_id=7)
    service.установить(manifest(), PACKAGE, actor_id=7)

    assert service.список()[0]["версия"] == "1.0.0"
    assert service.список()[0]["включён"] is False
    service.включить("catalog", actor_id=7)
    assert service.список()[0]["код_исполняется"] is False
    service.отключить("catalog", actor_id=7)
    assert service.сводка()["модули"][0]["включён"] is False
    assert PACKAGE.decode() not in repr(service.сводка())
    assert PACKAGE.decode() not in repr(service.аудит())


def test_update_preserves_old_version_and_rollback(tmp_path):
    service = manager(tmp_path / "plugins.sqlite")
    service.установить(manifest(), PACKAGE, actor_id=7)
    newer = b"new opaque package"
    service.обновить(
        manifest(version="2.0.0", контрольная_сумма=sha256(newer).hexdigest()),
        newer,
        actor_id=7,
    )
    assert service.список()[0]["версия"] == "2.0.0"
    assert service.откатить("catalog", actor_id=7) == "1.0.0"
    assert service.список()[0]["версия"] == "1.0.0"


def test_dependencies_prevent_install_and_removal(tmp_path):
    service = manager(tmp_path / "plugins.sqlite")
    with pytest.raises(ОшибкаМодуля, match="завис"):
        service.установить(manifest(name="child", зависимости=("catalog",)), PACKAGE, actor_id=7)
    service.установить(manifest(), PACKAGE, actor_id=7)
    service.установить(manifest(name="child", зависимости=("catalog",)), PACKAGE, actor_id=7)
    with pytest.raises(ОшибкаМодуля, match="завис"):
        service.удалить("catalog", actor_id=7)
    service.удалить("child", actor_id=7)
    service.удалить("catalog", actor_id=7)
    assert service.список() == ()


def test_update_rejects_dependency_cycle_and_removal_is_not_repeatable(tmp_path):
    service = manager(tmp_path / "plugins.sqlite")
    service.установить(manifest(name="base"), PACKAGE, actor_id=7)
    service.установить(manifest(name="child", зависимости=("base",)), PACKAGE, actor_id=7)
    with pytest.raises(ОшибкаМодуля, match="цикл"):
        service.обновить(manifest(name="base", version="2.0.0", зависимости=("child",)), PACKAGE, actor_id=7)
    service.удалить("child", actor_id=7)
    service.удалить("base", actor_id=7)
    with pytest.raises(ОшибкаМодуля, match="не установлен"):
        service.удалить("base", actor_id=7)


def test_rollback_rejects_a_cycle_created_by_later_updates(tmp_path):
    service = manager(tmp_path / "plugins.sqlite")
    service.установить(manifest(name="base"), PACKAGE, actor_id=7)
    service.установить(manifest(name="child", зависимости=("base",)), PACKAGE, actor_id=7)
    service.обновить(manifest(name="child", version="2.0.0"), PACKAGE, actor_id=7)
    service.обновить(manifest(name="base", version="2.0.0", зависимости=("child",)), PACKAGE, actor_id=7)
    with pytest.raises(ОшибкаМодуля, match="цикл"):
        service.откатить("child", actor_id=7, expected_version="2.0.0")
    assert next(item for item in service.список() if item["название"] == "child")["версия"] == "2.0.0"


@pytest.mark.parametrize("callback", [lambda *args: False, lambda *args: None, lambda *args: 1])
def test_authorization_and_source_verification_fail_closed(tmp_path, callback):
    service = МенеджерМодулей(
        tmp_path / "plugins.sqlite",
        authorize=lambda *args: True,
        verify_source=callback,
    )
    with pytest.raises(ОшибкаМодуля):
        service.установить(manifest(), PACKAGE, actor_id=7)

    denied = МенеджерМодулей(
        tmp_path / "denied.sqlite",
        authorize=lambda *args: callback(*args),
        verify_source=lambda *args: True,
    )
    with pytest.raises(ОшибкаМодуля):
        denied.установить(manifest(), PACKAGE, actor_id=7)


def test_rejects_bad_hash_size_actor_and_unknown_schema(tmp_path):
    service = manager(tmp_path / "plugins.sqlite")
    with pytest.raises(ОшибкаМодуля, match="контрольная сумма"):
        service.установить(manifest(контрольная_сумма="0" * 64), PACKAGE, actor_id=7)
    with pytest.raises(ОшибкаМодуля, match="размер"):
        service.установить(manifest(), b"x" * (10 * 1024 * 1024 + 1), actor_id=7)
    with pytest.raises(ОшибкаМодуля, match="администратора"):
        service.установить(manifest(), PACKAGE, actor_id=0)
    with pytest.raises(ОшибкаМодуля, match="лиценз"):
        service.установить(manifest(лицензия="не указана"), PACKAGE, actor_id=7)

    db = tmp_path / "future.sqlite"
    import sqlite3

    with sqlite3.connect(db) as connection:
        connection.execute("PRAGMA user_version=999")
    with pytest.raises(ОшибкаМодуля, match="схем"):
        manager(db)


def test_persists_across_reopen_and_audit_contains_only_fixed_fields(tmp_path):
    db = tmp_path / "plugins.sqlite"
    manager(db).установить(manifest(), PACKAGE, actor_id=7)
    reopened = manager(db)
    assert reopened.список()[0]["название"] == "catalog"
    assert reopened.аудит()[0]["result"] == "успех"
    assert PACKAGE.decode() not in repr(reopened.аудит())


def test_read_only_status_shows_installed_state_without_mutating_database(tmp_path):
    db = tmp_path / "plugins.sqlite"
    service = manager(db)
    service.установить(manifest(), PACKAGE, actor_id=7)
    service.включить("catalog", actor_id=7)
    before = db.read_bytes()

    state = прочитать_состояние_модулей(db)

    assert state["доступность"] == "доступна"
    assert state["модули"] == ({
        "название": "catalog", "версия": "1.0.0", "включён": True,
        "код_исполняется": False, "целостность": "проверена",
    },)
    assert db.read_bytes() == before


def test_read_only_status_does_not_create_missing_database(tmp_path):
    missing = tmp_path / "missing.sqlite"
    assert прочитать_состояние_модулей(missing) == {
        "доступность": "не настроена", "модули": (), "скрыто": 0,
    }
    assert not missing.exists()


def test_read_only_status_hides_corrupted_package_without_repairing_store(tmp_path):
    import sqlite3

    db = tmp_path / "plugins.sqlite"
    manager(db).установить(manifest(), PACKAGE, actor_id=7)
    with sqlite3.connect(db) as connection:
        connection.execute(
            "UPDATE plugin_versions SET package=? WHERE name='catalog'",
            (b"tampered bytes",),
        )
    before = db.read_bytes()

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        прочитать_состояние_модулей(db)

    assert db.read_bytes() == before


def test_read_only_status_caps_visible_packages_and_hashes_one_package_at_a_time(tmp_path):
    db = tmp_path / "plugins.sqlite"
    service = manager(db)
    for index in range(31):
        service.установить(manifest(name=f"catalog-{index}"), PACKAGE, actor_id=7)

    state = прочитать_состояние_модулей(db)

    assert len(state["модули"]) == 30
    assert state["скрыто"] == 1


def test_audit_history_is_bounded_and_keeps_the_most_recent_actions(tmp_path):
    import sqlite3

    db_path = tmp_path / "plugins.sqlite"
    service = manager(db_path)
    service.установить(manifest(), PACKAGE, actor_id=7)

    for index in range(1001):
        if index % 2:
            service.включить("catalog", actor_id=7)
        else:
            service.отключить("catalog", actor_id=7)

    history = service.аудит(limit=1000)
    with sqlite3.connect(db_path) as db:
        stored_count = db.execute("SELECT COUNT(*) FROM plugin_audit").fetchone()[0]

    assert stored_count == 1000
    assert len(history) == 1000
    assert history[0]["action"] == "отключение"
    assert history[-1]["action"] == "включение"
