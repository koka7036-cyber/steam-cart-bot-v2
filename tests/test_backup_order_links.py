"""Сверка явных ссылок FunPay между журналом и снимком ядра."""
import json

import pytest

import runtime_backup as backup
from services.funpay_core_reservation_bridge import связать_резерв_funpay_с_ядром
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа

PHRASE = "synthetic-cross-store-backup-passphrase-0123456789"
STEAM = "76561198000000001"
ASSETS = [str(n) for n in range(100, 105)]


@pytest.fixture
def store_data(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    with SQLiteТорговоеХранилище(root / "trading_core.sqlite3") as core:
        core.добавить_единицы("p", [f"steam-card:v1:{STEAM}:{a}" for a in ASSETS])
        record = {"key": "fp-order-ABCD", "funpay_order_number": "ABCD",
                  "status": "reserved", "sets_total": 1,
                  "reservation": {"steamid64": STEAM, "asset_ids": ASSETS.copy()}}
        order = Заказ("FunPay", "ABCD", "p", 1, СостояниеЗаказа.ОПЛАЧЕН, "FunPay:ABCD")
        связать_резерв_funpay_с_ядром(order=order, funpay_record=record, store=core,
                                   persist_reservation_link=lambda id: record.update(core_reservation_id=id))
    return root, record


def write_ledger(root, records):
    (root / "funpay_orders.json").write_text(json.dumps({"orders": records}), encoding="utf-8")


def test_linked_backup_round_trip(store_data, tmp_path):
    root, record = store_data
    write_ledger(root, {record["key"]: record})
    archive = tmp_path / "store.scbkp"
    backup.create_backup(root, archive, PHRASE)
    assert backup.verify_backup(archive, PHRASE)["files"] == 2
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PHRASE)
    assert json.loads((restored / "funpay_orders.json").read_text())["orders"]["fp-order-ABCD"] == record


@pytest.mark.parametrize("damage", ["missing_core", "wrong_link", "wrong_order", "quantity",
                                    "owner", "asset", "duplicate", "wrong_key", "hidden_assets"])
def test_corrupt_cross_file_links_rejected_at_create_verify_and_restore(store_data, tmp_path, damage):
    root, record = store_data
    records = {record["key"]: record}
    if damage == "missing_core":
        (root / "trading_core.sqlite3").unlink()
    elif damage == "wrong_link":
        record["core_reservation_id"] = "missing"
    elif damage == "wrong_order":
        record["funpay_order_number"] = "EFGH"
        record["key"] = "fp-order-EFGH"
    elif damage == "quantity":
        record["sets_total"] = 2
    elif damage == "owner":
        record["reservation"]["steamid64"] = "76561198000000002"
    elif damage == "asset":
        record["reservation"]["asset_ids"][0] = "999"
    elif damage == "wrong_key":
        records = {"wrong": record}
    elif damage == "hidden_assets":
        record["status"] = "review"
        record["reservation"]["asset_ids"][0] = "999"
    else:
        records["duplicate"] = record.copy()
    write_ledger(root, records)
    archive = tmp_path / "bad.scbkp"
    with pytest.raises(backup.RuntimeBackupError, match="Связи заказов"):
        backup.create_backup(root, archive, PHRASE)
    assert not archive.exists()
    files = [(p.name, p.read_bytes()) for p in root.iterdir() if p.is_file()]
    backup._publish_archive(archive, PHRASE, backup._archive_contents(files))
    with pytest.raises(backup.RuntimeBackupError, match="Связи заказов"):
        backup.verify_backup(archive, PHRASE)
    destination = tmp_path / "restored"
    with pytest.raises(backup.RuntimeBackupError, match="Связи заказов"):
        backup.restore_backup(archive, destination, PHRASE)
    assert not destination.exists()


def test_legacy_unlinked_orders_remain_compatible(tmp_path):
    root = tmp_path / "legacy"
    root.mkdir()
    write_ledger(root, {"old": {"status": "reserved"}})
    archive = tmp_path / "legacy.scbkp"
    backup.create_backup(root, archive, PHRASE)
    assert backup.verify_backup(archive, PHRASE)["files"] == 1


def test_updater_includes_link_validator():
    from pathlib import Path
    updater = (Path(__file__).resolve().parents[1] / "update_bot.ps1").read_text(encoding="utf-8-sig")
    assert "'services/backup_order_links.py'" in updater


@pytest.mark.parametrize("broken", [False, True])
def test_coordinated_store_snapshot_checks_links(store_data, tmp_path, broken):
    from contextlib import nullcontext
    root, record = store_data
    for name in ("playerok_orders.json", "vouchers.json"):
        (root / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    if broken:
        record["core_reservation_id"] = "missing"
    write_ledger(root, {record["key"]: record})
    archive = tmp_path / "coordinated.scbkp"
    if broken:
        with pytest.raises(backup.RuntimeBackupError, match="Связи заказов"):
            backup.create_coordinated_store_backup(root, archive, PHRASE, nullcontext)
        assert not archive.exists()
    else:
        backup.create_coordinated_store_backup(root, archive, PHRASE, nullcontext)
        assert backup.verify_backup(archive, PHRASE)["files"] == 4


@pytest.mark.parametrize("damage", [None, "missing", "different_deal"])
def test_playerok_core_identity_in_backup(tmp_path, damage):
    from playerok_orders import normalize_orders_for_reading

    root = tmp_path / "store"
    root.mkdir()
    with SQLiteТорговоеХранилище(root / "trading_core.sqlite3") as core:
        order = Заказ("Playerok", "deal-1", "product", 2, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
        assert core.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    ledger = normalize_orders_for_reading({"orders": {
        "deal-1": {"deal_id": "deal-1", "item_id": "listing-1",
                   "platform_status": "paid", "fulfillment_status": "needs_review"},
    }})
    if damage == "missing":
        ledger["orders"].clear()
    elif damage == "different_deal":
        ledger["orders"]["deal-1"]["deal_id"] = "deal-2"
    (root / "playerok_orders.json").write_text(json.dumps(ledger), encoding="utf-8")
    archive = tmp_path / "store.scbkp"
    if damage is None:
        backup.create_backup(root, archive, PHRASE)
        backup.restore_backup(archive, tmp_path / "restored", PHRASE)
        return
    with pytest.raises(backup.RuntimeBackupError, match="Playerok|Playerok order"):
        backup.create_backup(root, archive, PHRASE)
    assert not archive.exists()
    files = [(path.name, path.read_bytes()) for path in root.iterdir() if path.is_file()]
    backup._publish_archive(archive, PHRASE, backup._archive_contents(files))
    with pytest.raises(backup.RuntimeBackupError, match="Playerok|Playerok order"):
        backup.verify_backup(archive, PHRASE)
    restored = tmp_path / "restored"
    with pytest.raises(backup.RuntimeBackupError, match="Playerok|Playerok order"):
        backup.restore_backup(archive, restored, PHRASE)
    assert not restored.exists()
