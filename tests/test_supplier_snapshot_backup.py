"""Восстановление закреплённых снимков поставщиков из зашифрованных копий."""
import json
from contextlib import nullcontext

import pytest

import runtime_backup
from services import listing_backup
from services.gengine_snapshot_library import GEngineSnapshotLibrary
from services.gengine_sources import GEngineSources, snapshot_revision, source_name
from services.littlefox_snapshots import LittleFoxSnapshotLibrary, LittleFoxSources, littlefox_source_name
from services.supplier_snapshot_backup import snapshot_member, validate_snapshot_links
from services.sqlite_trading_store import SQLiteТорговоеХранилище


PHRASE = "synthetic-test-passphrase-with-32-characters"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "bot.py").touch()
    g = root / "var" / "gengine-snapshots"
    l = root / "var" / "littlefox-snapshots"
    g.mkdir(parents=True)
    l.mkdir()
    g.joinpath("catalog.json").write_text(json.dumps({"total": 1, "offset": 0, "limit": 100,
        "items": [{"id": 1, "name": "Ключ", "denominations": [{"id": 2, "amount": "10",
        "unit": "USD", "activation_required": False, "listings": [{"id": 3, "price": "12.5",
        "stock": 5}]}]}]}, ensure_ascii=False), encoding="utf-8")
    l.joinpath("catalog.json").write_text(json.dumps({"ok": True, "data": {"page": 1, "limit": 100,
        "total": 1, "pages": 1, "has_more": False, "items": [{"id": 123, "name": "Ключ",
        "price": "12.50", "currency": "RUB", "stock": 5, "stock_unlimited": False}]}},
        ensure_ascii=False), encoding="utf-8")
    l.joinpath("not-registered.json").write_text('{"private":"not-for-backup"}', encoding="utf-8")
    for lib, store in ((GEngineSnapshotLibrary(root), GEngineSources),
                       (LittleFoxSnapshotLibrary(root), LittleFoxSources)):
        sources = store(lib, root)
        sources.change("register", "catalog.json", sources.status()["revision"], currency="RUB",
                       digest=snapshot_revision(lib.read("catalog.json")), confirm=True)
    return root


def test_listing_backup_restores_sources_and_only_registered_files(project, tmp_path):
    with listing_backup.capture(project) as entries:
        files = dict(entries)
    assert set(files) == {"var/gengine-sources.sqlite3", "var/littlefox-sources.sqlite3",
                          "var/gengine-snapshots/catalog.json", "var/littlefox-snapshots/catalog.json"}
    validate_snapshot_links(files)
    damaged = dict(files)
    damaged["var/littlefox-snapshots/catalog.json"] += b" "
    with pytest.raises(ValueError):
        validate_snapshot_links(damaged)
    missing = dict(files)
    del missing["var/littlefox-snapshots/catalog.json"]
    with pytest.raises(ValueError):
        validate_snapshot_links(missing)
    orphan = dict(files)
    del orphan["var/littlefox-sources.sqlite3"]
    with pytest.raises(ValueError):
        validate_snapshot_links(orphan)
    archive = tmp_path / "listing.scbkp"
    listing_backup.create(project, archive, PHRASE)
    restored = tmp_path / "restored"
    listing_backup.restore(archive, restored, PHRASE)
    (restored / "bot.py").touch()
    assert GEngineSources(GEngineSnapshotLibrary(restored), restored).read(source_name("catalog.json"))
    assert LittleFoxSources(LittleFoxSnapshotLibrary(restored), restored).read(littlefox_source_name("catalog.json"))
    assert not (restored / "var/littlefox-snapshots/not-registered.json").exists()


def test_combined_backup_restores_registered_snapshots(project, tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (runtime / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(runtime / "trading_core.sqlite3")
    archive = tmp_path / "store.scbkp"
    runtime_backup.create_coordinated_store_backup(runtime, archive, PHRASE, nullcontext, project_dir=project)
    restored = tmp_path / "restored"
    runtime_backup.restore_backup(archive, restored, PHRASE)
    assert (restored / "var/gengine-snapshots/catalog.json").is_file()
    assert (restored / "var/littlefox-snapshots/catalog.json").is_file()
    assert runtime_backup.verify_backup(archive, PHRASE)["files"] > 4


def test_changed_snapshot_refuses_backup(project, tmp_path):
    path = project / "var/littlefox-snapshots/catalog.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.create(project, tmp_path / "bad.scbkp", PHRASE)
    assert not (tmp_path / "bad.scbkp").exists()


@pytest.mark.parametrize("path", ["var/littlefox-snapshots/../x.json", "var/littlefox-snapshots/CON.json",
                                  "var/other/a.json", "var/gengine-snapshots/a.json/extra"])
def test_member_paths_are_restricted(path):
    assert snapshot_member(path) is None
