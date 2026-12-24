"""Изолированные проверки проектного реестра удалённых ASF."""
import json
import multiprocessing
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from services.asf_remote_store import ConflictRemoteAsfStore, RemoteAsfStore


def entry(identifier="east", bot="Storage"):
    return {
        "id": identifier,
        "название": "Сервер " + identifier,
        "адрес": "https://" + identifier + ".example.test/Api/Command",
        "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD",
        "боты": [bot],
    }


def _save_in_process(root, revision, identifier, barrier, results):
    store = RemoteAsfStore(root)
    barrier.wait(timeout=15)
    try:
        store.save([entry(identifier, identifier)], revision)
        results.put("saved")
    except ConflictRemoteAsfStore:
        results.put("conflict")


def test_empty_store_does_not_create_files_and_save_is_project_local(tmp_path):
    store = RemoteAsfStore(tmp_path, environment={"ASF_REMOTE_EAST_PASSWORD": "fake-secret"})
    empty = store.snapshot()
    assert empty["экземпляры"] == []
    assert len(empty["версия"]) == 64
    assert store.list_public() == () and store.client_for_bot("Storage") is None
    assert not (tmp_path / "var").exists()
    saved = store.save([entry()], empty["версия"])
    folder = tmp_path / "var" / "asf-remote"
    assert (folder / "README.md").is_file()
    assert (folder / ".instances.lock").is_file()
    raw = (folder / "instances.json").read_text(encoding="utf-8")
    assert "fake-secret" not in raw
    assert json.loads(raw)["экземпляры"] == [entry()]
    assert store.snapshot() == saved
    assert store.list_public() == ({"id": "east", "название": "Сервер east", "боты": ("Storage",)},)
    assert store.client_for_bot("storage") is not None
    assert store.client_for_bot("Other") is None
    assert "fake-secret" not in repr(saved)


def test_changes_are_visible_to_other_store_and_stale_write_is_rejected(tmp_path):
    first, second = RemoteAsfStore(tmp_path), RemoteAsfStore(tmp_path)
    old = first.snapshot()
    new = second.save([entry()], old["версия"])
    assert first.snapshot() == new
    with pytest.raises(ConflictRemoteAsfStore):
        first.save([], old["версия"])
    assert first.snapshot() == new
    empty = first.save([], new["версия"])
    assert second.snapshot() == empty
    assert second.list_public() == ()


@pytest.mark.parametrize("instances", [
    None, {}, [entry(), entry()], [dict(entry(), password="secret")],
    [dict(entry(), адрес="http://example.test/Api/Command")],
    [dict(entry(), переменная_пароля="plain-password")],
    [dict(entry(), боты=["Storage", "storage"])],
])
def test_invalid_input_never_writes(tmp_path, instances):
    store = RemoteAsfStore(tmp_path)
    with pytest.raises(ValueError):
        store.save(instances, store.snapshot()["версия"])
    assert not (tmp_path / "var").exists()


def test_preserves_existing_readme_and_refuses_corrupt_data(tmp_path):
    store = RemoteAsfStore(tmp_path)
    initial = store.snapshot()
    saved = store.save([entry()], initial["версия"])
    folder = tmp_path / "var" / "asf-remote"
    (folder / "README.md").write_text("local notes", encoding="utf-8")
    store.save([], saved["версия"])
    assert (folder / "README.md").read_text(encoding="utf-8") == "local notes"
    (folder / "instances.json").write_text('{"экземпляры":[],"экземпляры":[]}', encoding="utf-8")
    with pytest.raises(ValueError):
        store.snapshot()
    with pytest.raises(ValueError):
        store.save([], initial["версия"])


@pytest.mark.parametrize("name", ["instances.json", ".instances.lock", "README.md"])
def test_rejects_file_symlinks(tmp_path, name):
    folder = tmp_path / "var" / "asf-remote"
    folder.mkdir(parents=True)
    target = tmp_path / "outside"
    target.write_text("unchanged", encoding="utf-8")
    try:
        (folder / name).symlink_to(target)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно.")
    store = RemoteAsfStore(tmp_path)
    with pytest.raises(ValueError):
        store.save([], store.snapshot()["версия"])
    assert target.read_text(encoding="utf-8") == "unchanged"


def test_rejects_directory_symlink(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "var").mkdir()
    try:
        (tmp_path / "var" / "asf-remote").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно.")
    with pytest.raises(ValueError):
        RemoteAsfStore(tmp_path).snapshot()
    assert list(outside.iterdir()) == []


def test_replace_failure_preserves_previous_data_and_removes_own_temporary(tmp_path, monkeypatch):
    store = RemoteAsfStore(tmp_path)
    saved = store.save([entry()], store.snapshot()["версия"])

    def fail_replace(*args):
        raise OSError("synthetic failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(ValueError):
        store.save([], saved["версия"])
    assert store.snapshot() == saved
    assert not list((tmp_path / "var" / "asf-remote").glob(".instances-*.tmp"))


def test_concurrent_threads_do_not_overwrite(tmp_path):
    revision = RemoteAsfStore(tmp_path).snapshot()["версия"]

    def save(identifier):
        try:
            RemoteAsfStore(tmp_path).save([entry(identifier, identifier)], revision)
            return "saved"
        except ConflictRemoteAsfStore:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, ["east", "west"])) == ["conflict", "saved"]


def test_concurrent_processes_do_not_overwrite(tmp_path):
    revision = RemoteAsfStore(tmp_path).snapshot()["версия"]
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    processes = [
        context.Process(target=_save_in_process, args=(str(tmp_path), revision, name, barrier, results))
        for name in ("east", "west")
    ]
    try:
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=25)
        assert all(process.exitcode == 0 for process in processes)
        assert sorted(results.get(timeout=2) for _ in processes) == ["conflict", "saved"]
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        results.close()


def test_rejects_hardlinked_config(tmp_path):
    folder = tmp_path / "var" / "asf-remote"
    folder.mkdir(parents=True)
    target = tmp_path / "outside.json"
    target.write_text('{"экземпляры":[]}', encoding="utf-8")
    try:
        os.link(target, folder / "instances.json")
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны.")
    with pytest.raises(ValueError):
        RemoteAsfStore(tmp_path).snapshot()
    assert target.read_text(encoding="utf-8") == '{"экземпляры":[]}'


def test_remote_validation_rejects_repeated_path_and_environment_fragments(tmp_path):
    store = RemoteAsfStore(tmp_path)
    revision = store.snapshot()["версия"]
    base = entry("east", "Восток")
    for field, value in (
        ("адрес", "https://asf.example.test/" + "-/" * 500 + "../Api/Command"),
        ("адрес", "https://asf.example.test/" + "-/" * 500 + "/Api/Command"),
        ("переменная_пароля", "ASF_REMOTE_" * 12 + "_PASSWORD"),
        ("переменная_пароля", "ASF_REMOTE__PASSWORD"),
    ):
        with pytest.raises(ValueError):
            store.save([{**base, field: value}], revision)
    assert store.snapshot()["версия"] == revision
