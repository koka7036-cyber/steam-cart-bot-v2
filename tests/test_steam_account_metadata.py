import json
import multiprocessing

import pytest

from services.steam_account_metadata import SteamAccountMetadataStore, КонфликтМетокSteam


def _profiles(*names):
    result = {}
    for name in names:
        serial = sum((index + 1) * ord(char) for index, char in enumerate(name))
        result[name] = {"steam_id": f"7656119{serial:010d}", "asf_bot": f"TestBot-{name}"}
    return result


def _save_metadata_in_process(path, name, group, bindings, started, before_replace, release, results):
    store = SteamAccountMetadataStore(path)
    started.set()

    def pause_before_replace():
        before_replace.set()
        if release is not None and not release.wait(10):
            raise TimeoutError("Тест не освободил первую запись меток.")

    try:
        saved = store.save(name, group, "", bindings, before_replace=pause_before_replace)
    except Exception as error:
        results.put((name, "error", str(error)))
    else:
        results.put((name, "saved", saved))


def test_metadata_preserves_missing_profiles_when_saving_and_clearing(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    store = SteamAccountMetadataStore(path)
    untouched = store.save("missing", "Архив", "Хранитель", _profiles("main", "missing"))
    for group in ("Витрина", ""):
        store.save("main", group, "", _profiles("main"))
        assert "missing" not in store.read(_profiles("main"))
        assert store.read(_profiles("missing")) == {"missing": untouched}
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == 2 and document["legacy"] == {}
    assert len(document["accounts"]) == 1
    assert next(iter(document["accounts"].values())) == {
        "профиль": "missing", **_profiles("missing")["missing"], **untouched,
    }


@pytest.mark.parametrize("aliases", [("a", " a"), (" a", "a "), ("a ", "a")])
def test_metadata_rejects_normalized_aliases_before_rewriting(tmp_path, aliases):
    path = tmp_path / "steam_account_metadata.json"
    store = SteamAccountMetadataStore(path)
    original = json.dumps({"version": 1, "accounts": {
        aliases[0]: {"группа": "", "роль": ""},
        aliases[1]: {"группа": "Склад", "роль": "Фарм"},
    }}).encode()
    path.write_bytes(original)
    with pytest.raises(ValueError):
        store.save("a", "Основной", "Витрина", _profiles("a"))
    assert path.read_bytes() == original


def test_metadata_does_not_replace_an_external_edit_during_save(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    store = SteamAccountMetadataStore(path)
    store.save("main", "Основной", "Хранитель", _profiles("main"))
    latest = {"version": 1, "accounts": {"second": {"группа": "Второй", "роль": "Фарм"}}}
    raw = json.dumps(latest).encode()
    with pytest.raises(КонфликтМетокSteam):
        store.save("main", "Новая", "", _profiles("main"), before_replace=lambda: path.write_bytes(raw))
    assert path.read_bytes() == raw
    assert set(tmp_path.iterdir()) == {path, path.with_name(f".{path.name}.lock")}


def test_metadata_saves_from_two_store_instances_without_losing_updates(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    profiles = _profiles("first", "second")
    context = multiprocessing.get_context("spawn")
    first_started = context.Event()
    first_before_replace = context.Event()
    release_first = context.Event()
    second_started = context.Event()
    second_before_replace = context.Event()
    results = context.Queue()
    first = context.Process(
        target=_save_metadata_in_process,
        args=(str(path), "first", "Первая", profiles,
              first_started, first_before_replace, release_first, results),
    )
    second = context.Process(
        target=_save_metadata_in_process,
        args=(str(path), "second", "Вторая", profiles,
              second_started, second_before_replace, None, results),
    )

    first.start()
    try:
        assert first_started.wait(10)
        assert first_before_replace.wait(10)
        second.start()
        assert second_started.wait(10)
        second_reached_commit_while_first_locked = second_before_replace.wait(1)
    finally:
        release_first.set()
        for process in (first, second):
            if process.pid is not None:
                process.join(timeout=20)
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=5)

    outcomes = {name: (status, saved) for name, status, saved in
                (results.get(timeout=5), results.get(timeout=5))}
    assert not second_reached_commit_while_first_locked
    assert first.exitcode == 0 and second.exitcode == 0
    assert outcomes == {
        "first": ("saved", {"группа": "Первая", "роль": ""}),
        "second": ("saved", {"группа": "Вторая", "роль": ""}),
    }
    store = SteamAccountMetadataStore(path)
    assert store.read(profiles) == {
        "first": {"группа": "Первая", "роль": ""},
        "second": {"группа": "Вторая", "роль": ""},
    }


def test_metadata_store_reads_missing_file_as_empty(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")

    assert store.read(_profiles("main")) == {}


def test_metadata_store_round_trips_russian_group_and_role(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    store = SteamAccountMetadataStore(path)

    saved = store.save("main", "  Основные  ", "  Фарм  ", _profiles("main"))

    assert saved == {"группа": "Основные", "роль": "Фарм"}
    assert store.read(_profiles("main")) == {"main": saved}
    document = json.loads(path.read_text(encoding="utf-8"))
    row = document["accounts"][store._identity(**_profiles("main")["main"])]
    assert document["version"] == 2 and document["legacy"] == {}
    assert row == {"профиль": "main", **_profiles("main")["main"], **saved}


def test_metadata_store_empty_labels_remove_profile_entry(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")
    store.save("main", "Основные", "Фарм", _profiles("main"))

    assert store.save("main", "  ", "", _profiles("main")) == {"группа": "", "роль": ""}
    assert store.read(_profiles("main")) == {}


def test_metadata_store_rejects_profile_not_in_current_accounts(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")

    with pytest.raises(ValueError, match="не найден"):
        store.save("removed", "Основные", "Фарм", _profiles("main"))


@pytest.mark.parametrize(
    ("group", "role"),
    [
        ("я" * 65, "Фарм"), ("Основные", "я" * 49),
        ("main\x00", "Фарм"), ("Основные", "Ф\x7fарм"),
        (chr(0xD800), "Фарм"),
    ],
)
def test_metadata_store_rejects_long_or_control_label(group, role, tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")

    with pytest.raises(ValueError):
        store.save("main", group, role, _profiles("main"))

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("contents", ["{broken", '{"version":1,"version":1,"accounts":{}}'])
def test_metadata_store_does_not_overwrite_malformed_file(contents, tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    path.write_text(contents, encoding="utf-8")
    store = SteamAccountMetadataStore(path)

    with pytest.raises(ValueError):
        store.read(_profiles("main"))
    with pytest.raises(ValueError):
        store.save("main", "Основные", "Фарм", _profiles("main"))

    assert path.read_text(encoding="utf-8") == contents
    assert set(tmp_path.iterdir()) == {path, path.with_name(f".{path.name}.lock")}


def test_metadata_store_writes_atomically_without_touching_account_config(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    config = tmp_path / "steam_accounts.json"
    config.write_text('{"accounts":{"main":{"password":"secret"}}}', encoding="utf-8")
    config_before = config.read_bytes()
    store = SteamAccountMetadataStore(path)

    store.save("main", "Основные", "Резерв", _profiles("main"))

    assert path.is_file()
    assert config.read_bytes() == config_before
    assert "secret" not in path.read_text(encoding="utf-8")
    assert set(tmp_path.iterdir()) == {config, path, path.with_name(f".{path.name}.lock")}


def test_metadata_v1_read_is_unbound_and_never_rewrites_legacy_file(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    original = json.dumps({"version": 1, "accounts": {
        "main": {"группа": "Склад", "роль": "Хранитель"},
    }}, ensure_ascii=False).encode()
    path.write_bytes(original)
    store = SteamAccountMetadataStore(path)

    assert store.read(_profiles("main")) == {
        "main": {
            "группа": "", "роль": "",
            "старые_метки": {"группа": "Склад", "роль": "Хранитель"},
        },
    }
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("*.v1-backup"))


def test_metadata_explicit_v1_upgrade_keeps_legacy_values_and_exact_backup(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    original = json.dumps({"version": 1, "accounts": {
        "main": {"группа": "Склад", "роль": "Хранитель"},
        "offline": {"группа": "Архив", "роль": "Резерв"},
    }}, ensure_ascii=False).encode()
    path.write_bytes(original)
    store = SteamAccountMetadataStore(path)
    bindings = _profiles("main", "offline")

    store.save("main", "Торговые аккаунты", "Витрина", bindings)

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == 2
    identity = store._identity(**bindings["main"])
    assert document["accounts"][identity] == {
        "профиль": "main", **bindings["main"], "группа": "Торговые аккаунты", "роль": "Витрина",
    }
    assert document["legacy"] == {
        "main": {"группа": "Склад", "роль": "Хранитель"},
        "offline": {"группа": "Архив", "роль": "Резерв"},
    }
    assert path.with_name(path.name + ".v1-backup").read_bytes() == original
    assert store.read(bindings)["main"] == {
        "группа": "Торговые аккаунты", "роль": "Витрина",
        "старые_метки": {"группа": "Склад", "роль": "Хранитель"},
    }
    assert store.read(bindings)["offline"]["старые_метки"] == {
        "группа": "Архив", "роль": "Резерв",
    }


def test_metadata_owner_change_does_not_assign_v1_labels_to_new_profile(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    path.write_text(json.dumps({"version": 1, "accounts": {
        "main": {"группа": "Склад", "роль": "Хранитель"},
    }}, ensure_ascii=False), encoding="utf-8")
    store = SteamAccountMetadataStore(path)
    changed = {"main": {"steam_id": "76561198000000999", "asf_bot": "Replacement"}}

    assert store.read(changed)["main"] == {
        "группа": "", "роль": "",
        "старые_метки": {"группа": "Склад", "роль": "Хранитель"},
    }


def test_metadata_explicit_legacy_confirmation_binds_values_to_current_identity(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    path.write_text(json.dumps({"version": 1, "accounts": {
        "main": {"группа": "Склад", "роль": "Хранитель"},
    }}, ensure_ascii=False), encoding="utf-8")
    store = SteamAccountMetadataStore(path)
    bindings = _profiles("main")

    store.save("main", "Склад", "Хранитель", bindings, accept_legacy=True)

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["legacy"] == {}
    identity = store._identity(**bindings["main"])
    assert document["accounts"][identity] == {
        "профиль": "main", **bindings["main"], "группа": "Склад", "роль": "Хранитель",
    }
    assert store.read(bindings) == {
        "main": {"группа": "Склад", "роль": "Хранитель"},
    }


def test_metadata_bound_profile_follows_identity_after_rename(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    store = SteamAccountMetadataStore(path)
    binding = _profiles("old")
    store.save("old", "Основные", "Фарм", binding)
    renamed = {"new": binding["old"]}

    assert store.read(renamed) == {"new": {"группа": "Основные", "роль": "Фарм"}}
    store.save("new", "Основные", "Фарм", renamed)
    document = json.loads(path.read_text(encoding="utf-8"))
    assert list(document["accounts"]) == [store._identity(**binding["old"])]
    assert document["accounts"][store._identity(**binding["old"])]["профиль"] == "new"


def test_metadata_v2_rejects_duplicate_account_identity(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")
    duplicate = {"one": _profiles("one")["one"], "two": _profiles("one")["one"]}

    with pytest.raises(ValueError, match="привязк"):
        store.read(duplicate)


def test_metadata_v1_backup_conflict_prevents_upgrade(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    original = '{"version":1,"accounts":{"main":{"группа":"Склад","роль":""}}}'.encode()
    path.write_bytes(original)
    backup = path.with_name(path.name + ".v1-backup")
    backup.write_bytes(b"other")
    store = SteamAccountMetadataStore(path)

    with pytest.raises(ValueError, match="резерв"):
        store.save("main", "Основные", "", _profiles("main"))

    assert path.read_bytes() == original
    assert backup.read_bytes() == b"other"

def test_legacy_can_be_explicitly_assigned_after_rename_without_automatic_binding(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    old = {"группа": "Архив", "роль": "Фарм"}
    original = json.dumps({"version": 1, "accounts": {"old": old}}, ensure_ascii=False).encode()
    path.write_bytes(original)
    store = SteamAccountMetadataStore(path)
    profiles = _profiles("old", "renamed")

    legacy = store.read_legacy()
    assert legacy == {"old": old}
    legacy["old"]["группа"] = "Изменено в памяти"
    assert store.read_legacy() == {"old": old}
    assert store.read({"renamed": profiles["renamed"]}) == {}
    assert store.read(profiles)["old"] == {"группа": "", "роль": "", "старые_метки": old}
    assert path.read_bytes() == original
    assert not store.legacy_backup_path.exists()

    saved = store.save("renamed", old["группа"], old["роль"], profiles, accept_legacy=True,
                       legacy_name="old", expected_legacy=old)
    assert saved == old
    assert store.read(profiles) == {"renamed": old}
    assert store.read_legacy() == {}
    assert store.legacy_backup_path.read_bytes() == original


def test_legacy_source_changed_or_consumed_rejects_stale_assignment(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    old = {"группа": "Архив", "роль": "Фарм"}
    path.write_text(json.dumps({"version": 1, "accounts": {"old": old}}, ensure_ascii=False), encoding="utf-8")
    store = SteamAccountMetadataStore(path)
    profiles = _profiles("first", "second")
    snapshot = store.read_legacy()["old"]
    store.save("first", "Архив", "Фарм", profiles, accept_legacy=True,
               legacy_name="old", expected_legacy=snapshot)
    before = path.read_bytes()
    with pytest.raises(КонфликтМетокSteam):
        store.save("second", "Архив", "Фарм", profiles, accept_legacy=True,
                   legacy_name="old", expected_legacy=snapshot)
    assert path.read_bytes() == before
    assert store.read(profiles) == {"first": old}


def test_explicit_legacy_source_requires_confirmation_and_snapshot(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    old = {"группа": "Архив", "роль": "Фарм"}
    raw = json.dumps({"version": 1, "accounts": {"old": old}}, ensure_ascii=False).encode()
    path.write_bytes(raw)
    store = SteamAccountMetadataStore(path)
    profiles = _profiles("new")
    for options in (
        {"legacy_name": "old"},
        {"accept_legacy": True, "legacy_name": "old"},
        {"accept_legacy": True, "legacy_name": "old", "expected_legacy": {"группа": "Архив"}},
    ):
        with pytest.raises(ValueError):
            store.save("new", "Архив", "Фарм", profiles, **options)
        assert path.read_bytes() == raw
    with pytest.raises(КонфликтМетокSteam):
        store.save("new", "Архив", "Фарм", profiles, accept_legacy=True,
                   legacy_name="old", expected_legacy={"группа": "Другая", "роль": "Фарм"})
    assert path.read_bytes() == raw
    assert not store.legacy_backup_path.exists()


def test_bound_labels_do_not_follow_reused_name_or_changed_asf(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")
    original = _profiles("original")["original"]
    store.save("original", "Основные", "Фарм", {"original": original})
    replacement = {**original, "asf_bot": "Replacement"}
    assert store.read({"original": replacement}) == {}
    assert store.read({"renamed": original, "original": replacement}) == {
        "renamed": {"группа": "Основные", "роль": "Фарм"},
    }
