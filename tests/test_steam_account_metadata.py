import json

import pytest

from services.steam_account_metadata import SteamAccountMetadataStore


def test_metadata_store_reads_missing_file_as_empty(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")

    assert store.read(["main"]) == {}


def test_metadata_store_round_trips_russian_group_and_role(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    store = SteamAccountMetadataStore(path)

    saved = store.save("main", "  Основные  ", "  Фарм  ", ["main"])

    assert saved == {"группа": "Основные", "роль": "Фарм"}
    assert store.read(["main"]) == {"main": saved}
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "accounts": {"main": {"группа": "Основные", "роль": "Фарм"}},
    }


def test_metadata_store_empty_labels_remove_profile_entry(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")
    store.save("main", "Основные", "Фарм", ["main"])

    assert store.save("main", "  ", "", ["main"]) == {"группа": "", "роль": ""}
    assert store.read(["main"]) == {}


def test_metadata_store_rejects_profile_not_in_current_accounts(tmp_path):
    store = SteamAccountMetadataStore(tmp_path / "steam_account_metadata.json")

    with pytest.raises(ValueError, match="не найден"):
        store.save("removed", "Основные", "Фарм", ["main"])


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
        store.save("main", group, role, ["main"])

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("contents", ["{broken", '{"version":1,"version":1,"accounts":{}}'])
def test_metadata_store_does_not_overwrite_malformed_file(contents, tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    path.write_text(contents, encoding="utf-8")
    store = SteamAccountMetadataStore(path)

    with pytest.raises(ValueError):
        store.read(["main"])
    with pytest.raises(ValueError):
        store.save("main", "Основные", "Фарм", ["main"])

    assert path.read_text(encoding="utf-8") == contents
    assert list(tmp_path.iterdir()) == [path]


def test_metadata_store_writes_atomically_without_touching_account_config(tmp_path):
    path = tmp_path / "steam_account_metadata.json"
    config = tmp_path / "steam_accounts.json"
    config.write_text('{"accounts":{"main":{"password":"secret"}}}', encoding="utf-8")
    config_before = config.read_bytes()
    store = SteamAccountMetadataStore(path)

    store.save("main", "Основные", "Резерв", ["main"])

    assert path.is_file()
    assert config.read_bytes() == config_before
    assert "secret" not in path.read_text(encoding="utf-8")
    assert list(tmp_path.iterdir()) == [config, path]\n