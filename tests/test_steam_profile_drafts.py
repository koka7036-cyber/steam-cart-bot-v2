"""Защищённые черновики профилей Steam без изменения действующих аккаунтов."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import threading

import pytest

from services.steam_profile_drafts import (
    DraftConflict, DraftInputError, DraftStorageError, SteamProfileDraftStore,
)


def account(number):
    return {"steam_id": str(76561198000000000 + number), "asf_bot": f"Farm{number}"}


def packet(*numbers):
    return json.dumps({"accounts": {f"Profile{n}": account(n) for n in numbers}}).encode()


def add(store, *numbers):
    return store.import_selected(packet(*numbers), list(range(len(numbers))), store.snapshot()["версия"], None)


def test_lifecycle_and_does_not_change_live_configuration(tmp_path):
    live = tmp_path / "steam_accounts.json"
    original = packet(1)
    live.write_bytes(original)
    store = SteamProfileDraftStore(tmp_path)
    initial = store.snapshot()
    assert initial["профили"] == []
    assert len(initial["версия"]) == 64
    assert not (tmp_path / "var").exists()
    added = store.import_selected(packet(2, 3), [1], initial["версия"], json.loads(original))
    assert added["профили"] == [{
        "имя": "Profile3", **account(3), "display_name": "Profile3", "группа": "", "роль": "",
    }]
    changed = store.set_labels("Profile3", "Основная", "Фарм", added["версия"])
    assert changed["профили"][0]["группа"] == "Основная"
    assert SteamProfileDraftStore(tmp_path).snapshot() == changed
    with pytest.raises(DraftConflict):
        store.remove(["Profile3"], added["версия"])
    removed = store.remove(["Profile3"], changed["версия"])
    assert removed["профили"] == []
    assert live.read_bytes() == original
    assert {p.name for p in (tmp_path / "var").iterdir()} == {
        "steam-profile-drafts.json", ".steam-profile-drafts.json.lock",
    }


def test_conflicts_with_live_and_drafts_leave_store_unchanged(tmp_path):
    store = SteamProfileDraftStore(tmp_path)
    initial = store.snapshot()
    with pytest.raises(DraftConflict):
        store.import_selected(packet(1), [0], initial["версия"], json.loads(packet(1)))
    added = add(store, 2)
    for candidate in (
        {"accounts": {"PROFILE2": account(3)}},
        {"accounts": {"Other": {**account(3), "steam_id": account(2)["steam_id"]}}},
        {"accounts": {"Other": {**account(3), "asf_bot": "fARM2"}}},
    ):
        with pytest.raises(DraftConflict):
            store.import_selected(json.dumps(candidate).encode(), [0], added["версия"], None)
        assert store.snapshot() == added


@pytest.mark.parametrize("selection", [[], [0, 0], [-1], [1], [True], ["0"], None])
def test_bad_selections_are_rejected(tmp_path, selection):
    store = SteamProfileDraftStore(tmp_path)
    initial = store.snapshot()
    with pytest.raises(DraftInputError):
        store.import_selected(packet(1), selection, initial["версия"], None)
    assert store.snapshot() == initial


@pytest.mark.parametrize("raw", [
    b"not-json", b'{"accounts":{"a":{"steam_id":"1","asf_bot":"a","cookie":"private"}}}',
    b'{"accounts":{},"accounts":{}}', b"x" * 65537,
    json.dumps({"accounts": {"a": {**account(1), "display_name": "token=private"}}}).encode(),
], ids=lambda raw: f'bytes-{len(raw)}')
def test_rejects_bad_or_secret_payloads_without_echo(tmp_path, raw):
    store = SteamProfileDraftStore(tmp_path)
    with pytest.raises(DraftInputError) as error:
        store.import_selected(raw, [0], store.snapshot()["версия"], None)
    assert "private" not in str(error.value)
    assert store.snapshot()["профили"] == []


def test_rejects_duplicate_rows_and_invalid_live_source(tmp_path):
    store = SteamProfileDraftStore(tmp_path)
    version = store.snapshot()["версия"]
    duplicate = json.dumps({"accounts": {"a": account(1), "b": account(1)}}).encode()
    with pytest.raises(DraftConflict):
        store.import_selected(duplicate, [0], version, None)
    with pytest.raises(DraftStorageError):
        store.import_selected(packet(1), [0], version, {"accounts": {"broken": {}}})


def test_invalid_labels_and_unknown_names_do_not_change_store(tmp_path):
    store = SteamProfileDraftStore(tmp_path)
    added = add(store, 1)
    for value in ("https://example.test", "api_key", "x" * 65, "a\u200b"):
        with pytest.raises(DraftInputError):
            store.set_labels("Profile1", value, "", added["версия"])
    with pytest.raises(DraftConflict):
        store.set_labels("Missing", "", "", added["версия"])
    with pytest.raises(DraftConflict):
        store.remove(["Missing"], added["версия"])
    assert store.snapshot() == added


@pytest.mark.parametrize("raw", [
    b"null", b'{"version":1,"version":1,"profiles":[]}',
    b'{"version":true,"profiles":[]}', b"x" * 65537,
    b'{"version":1,"profiles":[{"cookie":"secret"}]}',
], ids=lambda raw: f'bytes-{len(raw)}')
def test_corrupt_storage_fails_closed(tmp_path, raw):
    directory = tmp_path / "var"
    directory.mkdir()
    path = directory / "steam-profile-drafts.json"
    path.write_bytes(raw)
    store = SteamProfileDraftStore(tmp_path)
    with pytest.raises(DraftStorageError):
        store.snapshot()
    assert path.read_bytes() == raw


def test_hardlinked_file_and_directory_are_not_followed(tmp_path):
    store = SteamProfileDraftStore(tmp_path)
    add(store, 1)
    path = tmp_path / "var" / "steam-profile-drafts.json"
    alias = tmp_path / "alias"
    try:
        os.link(path, alias)
    except OSError:
        pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    with pytest.raises(DraftStorageError):
        store.snapshot()
    assert alias.read_bytes() == path.read_bytes()


def test_symlink_directory_is_rejected(tmp_path):
    root, other = tmp_path / "project", tmp_path / "other"
    root.mkdir()
    other.mkdir()
    try:
        (root / "var").symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("Нет разрешения на создание символической ссылки")
    with pytest.raises(DraftStorageError):
        SteamProfileDraftStore(root).snapshot()
    assert list(other.iterdir()) == []


def test_concurrent_writers_use_compare_and_swap(tmp_path):
    stores = [SteamProfileDraftStore(tmp_path), SteamProfileDraftStore(tmp_path)]
    version = stores[0].snapshot()["версия"]
    barrier = threading.Barrier(2, timeout=15)

    def write(n):
        barrier.wait()
        try:
            stores[n].import_selected(packet(n + 1), [0], version, None)
            return "saved"
        except DraftConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            results = sorted(pool.map(write, (0, 1)))
        finally:
            barrier.abort()
    assert results == ["conflict", "saved"]
    assert len(stores[0].snapshot()["профили"]) == 1


def test_failed_replace_preserves_previous_data(tmp_path, monkeypatch):
    store = SteamProfileDraftStore(tmp_path)
    added = add(store, 1)

    def fail(*args):
        raise OSError("test")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(DraftStorageError):
        store.set_labels("Profile1", "Группа", "", added["версия"])
    assert store.snapshot() == added
    assert not list((tmp_path / "var").glob("*.tmp"))
