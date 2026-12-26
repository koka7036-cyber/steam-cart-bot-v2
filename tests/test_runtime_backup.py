from __future__ import annotations

import ast
from contextlib import closing, contextmanager, nullcontext
from io import BytesIO
import json
import hashlib
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import warnings
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

import runtime_backup as backup
from services.sqlite_trading_store import SQLiteТорговоеХранилище, ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ
from services.trading_core import Заказ, СостояниеЗаказа


PASSPHRASE = "synthetic-test-backup-passphrase-0123456789"
RECOVERY_PASSPHRASE = "synthetic-independent-recovery-passphrase-0123456789"


@pytest.mark.parametrize("change", ["rewrite", "create", "remove"])
def test_coordinated_backup_rejects_external_json_changes_after_read(tmp_path, monkeypatch, change):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    read_file = backup._read_stable_file

    def read_then_change(path):
        data = read_file(path)
        if path.name == "funpay_orders.json":
            if change == "rewrite":
                path.write_text('{"changed":true}', encoding="utf-8")
            elif change == "create":
                (source / "products.json").write_text("[]", encoding="utf-8")
            else:
                path.unlink()
        return data

    monkeypatch.setattr(backup, "_read_stable_file", read_then_change)
    archive = tmp_path / "store.scbkp"
    with pytest.raises(backup.RuntimeBackupError, match="изменились"):
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert not archive.exists()


def test_coordinated_backup_rejects_external_sqlite_wal_commit(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    database = source / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database)
    copy_sqlite = backup._copy_sqlite_bytes
    with closing(sqlite3.connect(database)) as writer:
        assert writer.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)

        def copy_then_commit(path, deadline):
            result = copy_sqlite(path, deadline)
            store.добавить_единицы("external-product", ("external-unit",))
            return result

        monkeypatch.setattr(backup, "_copy_sqlite_bytes", copy_then_commit)
        archive = tmp_path / "store.scbkp"
        with pytest.raises(backup.RuntimeBackupError, match="изменились"):
            backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
        assert not archive.exists()


def test_store_backup_covers_every_declared_bot_data_file():
    tree = ast.parse((Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8"))
    declared = set()
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        arguments = node.value.args
        if (
            any(isinstance(target, ast.Name) and target.id.endswith("_FILE") for target in node.targets)
            and len(arguments) == 2
            and isinstance(arguments[0], ast.Name)
            and arguments[0].id == "DATA_DIR"
            and isinstance(arguments[1], ast.Constant)
            and isinstance(arguments[1].value, str)
        ):
            declared.add(arguments[1].value)
    covered = set(backup._STORE_DATA_FILES) | set(backup._OPTIONAL_STORE_DATA_FILES)
    assert declared <= covered


def _make_runtime(tmp_path: Path) -> Path:
    runtime = tmp_path / "runtime"
    (runtime / "nested").mkdir(parents=True)
    (runtime / "funpay_config.json").write_text(
        '{"golden_key":"synthetic-golden-key"}', encoding="utf-8"
    )
    (runtime / "nested" / "products.json").write_text(
        '[{"product_id":"test-product"}]', encoding="utf-8"
    )
    return runtime


@pytest.mark.parametrize("change", ["replace", "add"])
def test_directory_backup_rejects_changes_between_files(tmp_path, monkeypatch, change):
    runtime = _make_runtime(tmp_path)
    archive = tmp_path / "unstable.scbkp"
    original_read = backup._read_stable_file

    def read_then_change(path):
        data = original_read(path)
        if path.name == "funpay_config.json":
            target = runtime / ("funpay_config.json" if change == "replace" else "new.json")
            target.write_bytes(b'{"changed": true}')
        return data

    monkeypatch.setattr(backup, "_read_stable_file", read_then_change)
    with pytest.raises(backup.RuntimeBackupError, match="changed during backup"):
        backup.create_backup(runtime, archive, PASSPHRASE)
    assert not archive.exists()


def test_encrypted_backup_round_trip_hides_names_and_contents(tmp_path):
    runtime = _make_runtime(tmp_path)
    backup_file = tmp_path / "portable.scbkp"
    restored = tmp_path / "restored"

    created = backup.create_backup(runtime, backup_file, PASSPHRASE)

    assert created["files"] == 2
    ciphertext = backup_file.read_bytes()
    assert backup._MAGIC in ciphertext[:len(backup._MAGIC)]
    assert b"funpay_config.json" not in ciphertext
    assert b"synthetic-golden-key" not in ciphertext
    assert backup.verify_backup(backup_file, PASSPHRASE)["files"] == 2

    result = backup.restore_backup(backup_file, restored, PASSPHRASE)

    assert result["files"] == 2
    assert (restored / "funpay_config.json").read_bytes() == (runtime / "funpay_config.json").read_bytes()
    assert (restored / "nested" / "products.json").read_bytes() == (runtime / "nested" / "products.json").read_bytes()


def test_playerok_event_spool_sidecar_survives_encrypted_backup_restore(tmp_path):
    from playerok_orders import (
        event_spool_path_for_ledger,
        list_pending_events,
        queue_pending_event,
    )

    runtime = tmp_path / "playerok-runtime"
    runtime.mkdir()
    ledger_path = runtime / "playerok_orders.json"
    spool_path = event_spool_path_for_ledger(ledger_path)
    event = {
        "event_type": "NEW_MESSAGE",
        "deal_id": None,
        "status": "unknown",
        "item_id": None,
        "item_name": None,
        "chat_id": "chat-1",
        "sets": None,
        "has_trade_url": True,
        "seen_at": 123,
        "message_id_digest": "a" * 64,
    }
    queue_pending_event(event, spool_path)
    backup_file = tmp_path / "playerok-runtime.scbkp"
    restored_path = tmp_path / "playerok-runtime-restored"

    backup.create_backup(runtime, backup_file, PASSPHRASE)
    restored = backup.restore_backup(backup_file, restored_path, PASSPHRASE)

    assert restored["files"] == 1
    assert list_pending_events(event_spool_path_for_ledger(restored_path / ledger_path.name)) == [
        (list_pending_events(spool_path)[0][0], event),
    ]


@pytest.mark.parametrize("delivery_state", ["pending", "sending", "manual_review"])
def test_playerok_notification_outbox_survives_encrypted_backup_restore(
    tmp_path, delivery_state,
):
    from playerok_orders import (
        enqueue_pending_notification,
        list_pending_notifications,
        load_orders,
        save_orders,
        set_pending_notification_state,
    )

    runtime = tmp_path / "playerok-runtime"
    runtime.mkdir()
    ledger_path = runtime / "playerok_orders.json"
    notification_id = "a" * 64
    ledger = {"orders": {}}
    assert enqueue_pending_notification(
        ledger,
        notification_id=notification_id,
        chat_id="synthetic-admin",
        text="Тестовое уведомление для проверки восстановления.",
    )
    if delivery_state in {"sending", "manual_review"}:
        assert set_pending_notification_state(ledger, notification_id, "sending")
    if delivery_state == "manual_review":
        assert set_pending_notification_state(ledger, notification_id, "manual_review")
    save_orders(ledger, ledger_path)

    archive = tmp_path / "playerok-runtime.scbkp"
    restored_path = tmp_path / "playerok-runtime-restored"
    backup.create_backup(runtime, archive, PASSPHRASE)
    assert backup.verify_backup(archive, PASSPHRASE)["files"] == 1
    assert backup.restore_backup(archive, restored_path, PASSPHRASE)["files"] == 1

    assert list_pending_notifications(load_orders(restored_path / ledger_path.name)) == [
        {
            "notification_id": notification_id,
            "chat_id": "synthetic-admin",
            "text": "Тестовое уведомление для проверки восстановления.",
            "delivery_state": delivery_state,
        },
    ]


def test_backup_rejects_playerok_ledger_that_would_drop_notification_fields(tmp_path):
    invalid = {
        "orders": {},
        "pending_notifications": [{
            "notification_id": "b" * 64,
            "chat_id": "synthetic-admin",
            "text": "Тестовое уведомление.",
            "delivery_state": "pending",
            "private_field": "must-not-be-dropped",
        }],
    }
    encoded = json.dumps(invalid, ensure_ascii=False).encode("utf-8")
    source = tmp_path / "source"
    source.mkdir()
    (source / "playerok_orders.json").write_bytes(encoded)
    backup_file = tmp_path / "invalid-playerok.scbkp"
    restored = tmp_path / "restored"

    with pytest.raises(backup.RuntimeBackupError, match="Playerok order ledger"):
        backup.create_backup(source, backup_file, PASSPHRASE)
    assert not backup_file.exists()

    snapshot = backup._archive_contents([("playerok_orders.json", encoded)])
    backup._publish_archive(backup_file, PASSPHRASE, snapshot)
    with pytest.raises(backup.RuntimeBackupError, match="Playerok order ledger"):
        backup.verify_backup(backup_file, PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="Playerok order ledger"):
        backup.restore_backup(backup_file, restored, PASSPHRASE)
    assert not restored.exists()


@pytest.mark.parametrize("ledger", [
    b'{}',
    b'{"orders":{"A":{"deal_id":"B"}}}',
    b'{"orders":{},"pending_events":{"broken":{}}}',
])
def test_backup_rejects_unreadable_legacy_playerok_ledger(tmp_path, ledger):
    source = tmp_path / "source"
    source.mkdir()
    (source / "playerok_orders.json").write_bytes(ledger)
    archive = tmp_path / "invalid-playerok.scbkp"
    restored = tmp_path / "restored"

    with pytest.raises(backup.RuntimeBackupError, match="Playerok order ledger"):
        backup.create_backup(source, archive, PASSPHRASE)
    assert not archive.exists()

    backup._publish_archive(archive, PASSPHRASE, backup._archive_contents([("playerok_orders.json", ledger)]))
    with pytest.raises(backup.RuntimeBackupError, match="Playerok order ledger"):
        backup.verify_backup(archive, PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="Playerok order ledger"):
        backup.restore_backup(archive, restored, PASSPHRASE)
    assert not restored.exists()


def test_backup_rejects_unreadable_playerok_pending_event_spool(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    name = "playerok_orders.pending-events.json"
    invalid = b'{"orders":{},"pending_events":{"broken":{"queued_at_ns":1,"event":{}}}}'
    (source / name).write_bytes(invalid)
    archive = tmp_path / "store.scbkp"
    restored = tmp_path / "restored"

    with pytest.raises(backup.RuntimeBackupError, match="Playerok event spool"):
        backup.create_backup(source, archive, PASSPHRASE)
    assert not archive.exists()

    backup._publish_archive(archive, PASSPHRASE, backup._archive_contents([(name, invalid)]))
    with pytest.raises(backup.RuntimeBackupError, match="Playerok event spool"):
        backup.verify_backup(archive, PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="Playerok event spool"):
        backup.restore_backup(archive, restored, PASSPHRASE)
    assert not restored.exists()


def test_backup_rejects_playerok_spool_that_would_drop_private_fields(tmp_path):
    from playerok_orders import queue_pending_event

    source = tmp_path / "source"
    source.mkdir()
    spool = source / "playerok_orders.pending-events.json"
    event_id = queue_pending_event({
        "event_type": "ITEM_PAID", "deal_id": "synthetic-deal", "status": "paid",
        "has_trade_url": False, "seen_at": 123,
    }, spool)
    payload = json.loads(spool.read_text(encoding="utf-8"))
    payload["pending_events"][event_id]["event"]["message_text"] = "private-message-marker"
    spool.write_text(json.dumps(payload), encoding="utf-8")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="Playerok event spool"):
        backup.create_backup(source, archive, PASSPHRASE)
    assert not archive.exists()


def test_offline_archive_restores_both_marketplaces_vouchers_core_and_plugins(tmp_path):
    from hashlib import sha256

    from funpay_orders import register_payment
    from playerok_orders import load_orders, save_orders, upsert_deal
    from plugin_manager import МенеджерМодулей
    from plugin_registry import МанифестМодуля

    runtime = tmp_path / "combined-runtime"
    runtime.mkdir()
    voucher_code = "SYNTHETIC-VOUCHER-DO-NOT-USE"
    (runtime / "vouchers.json").write_text(json.dumps({
        "admin_id": None,
        "vouchers": {voucher_code: {"sets": 1, "used": False}},
    }), encoding="utf-8")
    orders = {}
    upsert_deal(orders, deal_id="synthetic-deal", status="PAID",
                item_id="synthetic-item", chat_id="synthetic-chat",
                sets=1, event_type="ITEM_PAID")
    save_orders({"orders": orders}, runtime / "playerok_orders.json")
    funpay_orders = {}
    payment = dict(node_id="123", buyer="Synthetic Buyer", text="Заказ #123456 оплачен",
                   sets_per_item=5, quantity=2)
    _, created = register_payment(funpay_orders, **payment)
    assert created
    (runtime / "funpay_orders.json").write_text(
        json.dumps({"orders": funpay_orders}), encoding="utf-8",
    )

    core = SQLiteТорговоеХранилище(runtime / "trading_core.sqlite3")
    core.добавить_единицы("steam-set", ["synthetic-unit-1", "synthetic-unit-2"])
    order = Заказ("Playerok", "synthetic-deal", "steam-set", 1,
                  СостояниеЗаказа.ОПЛАЧЕН, "playerok:synthetic-deal")
    reserve = core.создать(order, 1)
    package = b"synthetic combined backup plugin"
    manager = МенеджерМодулей(
        runtime / "plugin_manager.sqlite3",
        authorize=lambda actor, action, name: True,
        verify_source=lambda item, content: True,
    )
    manager.установить(МанифестМодуля(
        название="test-catalog",
        версия="1.0.0",
        автор_источник="synthetic-test-source",
        контрольная_сумма=sha256(package).hexdigest(),
        совместимая_версия_проекта=">=3.0",
        лицензия="MIT",
    ), package, actor_id=7)

    archive = tmp_path / "combined-runtime.scbkp"
    restored = tmp_path / "combined-restored"
    assert backup.create_backup(runtime, archive, PASSPHRASE)["files"] == 5
    ciphertext = archive.read_bytes()
    assert voucher_code.encode() not in ciphertext
    assert b"vouchers.json" not in ciphertext
    assert b"playerok_orders.json" not in ciphertext
    assert b"funpay_orders.json" not in ciphertext
    assert b"trading_core.sqlite3" not in ciphertext
    assert b"plugin_manager.sqlite3" not in ciphertext
    assert backup.verify_backup(archive, PASSPHRASE)["files"] == 5
    assert backup.restore_backup(archive, restored, PASSPHRASE)["files"] == 5

    assert voucher_code in json.loads((restored / "vouchers.json").read_text(
        encoding="utf-8"))["vouchers"]
    assert load_orders(restored / "playerok_orders.json")["orders"]["synthetic-deal"][
        "platform_status"
    ] == "paid"
    recovered_funpay = json.loads((restored / "funpay_orders.json").read_text(
        encoding="utf-8",
    ))["orders"]
    recovered_payment, created = register_payment(recovered_funpay, **payment)
    assert not created
    assert recovered_payment["sets_total"] == 10
    assert len(recovered_funpay) == 1
    restored_core = SQLiteТорговоеХранилище(restored / "trading_core.sqlite3")
    assert restored_core.получить(reserve.идентификатор) == reserve
    assert restored_core.проверить_целостность().здорово is True
    recovered_manager = МенеджерМодулей(
        restored / "plugin_manager.sqlite3",
        authorize=lambda actor, action, name: False,
        verify_source=lambda item, content: False,
    )
    assert recovered_manager.список()[0]["версия"] == "1.0.0"
    assert recovered_manager._get_package("test-catalog", "1.0.0") == package


def test_sqlite_trading_state_survives_encrypted_backup_restore(tmp_path):
    runtime = tmp_path / "sqlite-runtime"
    runtime.mkdir()
    database_path = runtime / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы("steam-set", ["opaque-unit-1", "opaque-unit-2"])
    receipt_units = ["supplier-unit-1", "supplier-unit-2"]
    assert store.зачислить_поступление("supplier:purchase-1", "steam-set", receipt_units) is True
    order = Заказ("FunPay", "order-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "funpay:order-1")
    reserve = store.создать(order, 1)
    backup_file = tmp_path / "sqlite-runtime.scbkp"
    restored_dir = tmp_path / "sqlite-restored"

    created = backup.create_backup(runtime, backup_file, PASSPHRASE)
    assert created["files"] == 1
    assert backup.verify_backup(backup_file, PASSPHRASE)["files"] == 1
    restored = backup.restore_backup(backup_file, restored_dir, PASSPHRASE)

    assert restored["files"] == 1
    recovered = SQLiteТорговоеХранилище(restored_dir / "trading.sqlite3")
    assert recovered.получить(reserve.идентификатор) == reserve
    assert recovered.свободные_единицы("steam-set") == (
        "opaque-unit-2", "supplier-unit-1", "supplier-unit-2",
    )
    assert recovered.зачислить_поступление(
        "supplier:purchase-1", "steam-set", receipt_units,
    ) is False
    assert recovered.свободные_единицы("steam-set") == (
        "opaque-unit-2", "supplier-unit-1", "supplier-unit-2",
    )
    assert recovered.проверить_целостность().здорово is True


def test_fake_shop_delivery_is_not_repeated_after_encrypted_backup_restore(tmp_path):
    from tests.fakes.local_shop import (
        ЛокальнаяВыдача,
        ЛокальнаяПлощадка,
        ЛокальныйМагазин,
        СобытиеЗаказа,
    )
    from services.trading_core import ТорговоеСобытие, СостояниеВыдачи

    runtime = tmp_path / "fake-shop-runtime"
    runtime.mkdir()
    database_path = runtime / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы("steam-set", ("opaque-fake-unit",))
    order = Заказ(
        "FakeMarket", "backup-replay-order", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "fake-order:backup-replay-order",
    )
    event = ТорговоеСобытие(
        "FakeMarket", "fake-event:backup-replay-order", "paid",
        "fake-idempotency:backup-replay-order", order.идентификатор,
    )
    paid = СобытиеЗаказа(event, order)
    marketplace = ЛокальнаяПлощадка()
    first_delivery = ЛокальнаяВыдача()
    marketplace.добавить(paid)
    shop = ЛокальныйМагазин(store, marketplace, first_delivery)

    assert shop.обработать_следующее() == "delivered"
    assert first_delivery.вызовы == 1
    completed = store.получить_выдачу_заказа("FakeMarket", order.идентификатор)
    assert completed.состояние is СостояниеВыдачи.ВЫПОЛНЕНА
    assert store.свободные_единицы("steam-set") == ()

    archive = tmp_path / "fake-shop.scbkp"
    restored_dir = tmp_path / "fake-shop-restored"
    backup.create_backup(runtime, archive, PASSPHRASE)
    assert backup.verify_backup(archive, PASSPHRASE)["files"] == 1
    assert backup.restore_backup(archive, restored_dir, PASSPHRASE)["files"] == 1

    recovered_store = SQLiteТорговоеХранилище(restored_dir / database_path.name)
    recovered_attempt = recovered_store.получить_выдачу_заказа(
        "FakeMarket", order.идентификатор,
    )
    assert recovered_attempt == completed
    recovered_order = recovered_store.получить_заказ(
        "FakeMarket", order.идентификатор,
    )
    assert recovered_order.состояние is СостояниеЗаказа.ВЫДАН
    recovered_reservation = recovered_store.получить_резерв_заказа(
        "FakeMarket", order.идентификатор,
    )
    assert recovered_reservation.состояние.value == "consumed"
    assert recovered_store.свободные_единицы("steam-set") == ()
    assert recovered_store.проверить_целостность().здорово is True

    replay_marketplace = ЛокальнаяПлощадка()
    replay_marketplace.повторить(paid)
    replay_delivery = ЛокальнаяВыдача()
    recovered_shop = ЛокальныйМагазин(
        recovered_store, replay_marketplace, replay_delivery,
    )

    assert recovered_shop.обработать_следующее() == "повтор_игнорирован"
    assert first_delivery.вызовы + replay_delivery.вызовы == 1
    assert recovered_store.получить_выдачу_заказа(
        "FakeMarket", order.идентификатор,
    ) == completed


def test_unknown_fake_delivery_stays_quarantined_after_encrypted_backup_restore(tmp_path):
    from tests.fakes.local_shop import (
        ЛокальнаяВыдача,
        ЛокальнаяПлощадка,
        ЛокальныйМагазин,
        СобытиеЗаказа,
    )
    from services.trading_core import ТорговоеСобытие, СостояниеВыдачи

    runtime = tmp_path / "unknown-shop-runtime"
    runtime.mkdir()
    database_path = runtime / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы("steam-set", ("opaque-uncertain-unit",))
    order = Заказ(
        "FakeMarket", "backup-unknown-order", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "fake-order:backup-unknown-order",
    )
    event = ТорговоеСобытие(
        "FakeMarket", "fake-event:backup-unknown-order", "paid",
        "fake-idempotency:backup-unknown-order", order.идентификатор,
    )
    paid = СобытиеЗаказа(event, order)
    marketplace = ЛокальнаяПлощадка()
    first_delivery = ЛокальнаяВыдача([СостояниеВыдачи.НЕИЗВЕСТНО])
    marketplace.добавить(paid)
    shop = ЛокальныйМагазин(store, marketplace, first_delivery)

    assert shop.обработать_следующее() == "unknown"
    unknown_attempt = store.получить_выдачу_заказа(
        "FakeMarket", order.идентификатор,
    )
    assert unknown_attempt.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert store.получить_заказ(
        "FakeMarket", order.идентификатор,
    ).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert store.получить_резерв_заказа(
        "FakeMarket", order.идентификатор,
    ).состояние.value == "manual_review"
    assert store.свободные_единицы("steam-set") == ()

    archive = tmp_path / "unknown-shop.scbkp"
    restored_dir = tmp_path / "unknown-shop-restored"
    backup.create_backup(runtime, archive, PASSPHRASE)
    assert backup.verify_backup(archive, PASSPHRASE)["files"] == 1
    assert backup.restore_backup(archive, restored_dir, PASSPHRASE)["files"] == 1

    recovered_store = SQLiteТорговоеХранилище(restored_dir / database_path.name)
    assert recovered_store.получить_выдачу_заказа(
        "FakeMarket", order.идентификатор,
    ) == unknown_attempt
    assert recovered_store.получить_заказ(
        "FakeMarket", order.идентификатор,
    ).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert recovered_store.получить_резерв_заказа(
        "FakeMarket", order.идентификатор,
    ).состояние.value == "manual_review"
    assert recovered_store.свободные_единицы("steam-set") == ()
    assert recovered_store.проверить_целостность().здорово is True

    replay_marketplace = ЛокальнаяПлощадка()
    replay_marketplace.повторить(paid)
    replay_delivery = ЛокальнаяВыдача()
    recovered_shop = ЛокальныйМагазин(
        recovered_store, replay_marketplace, replay_delivery,
    )

    assert recovered_shop.обработать_следующее() == "повтор_игнорирован"
    assert first_delivery.вызовы + replay_delivery.вызовы == 1
    assert recovered_store.получить_выдачу_заказа(
        "FakeMarket", order.идентификатор,
    ) == unknown_attempt


def test_interrupted_fake_delivery_crash_is_recovered_after_encrypted_backup_restore(tmp_path):
    from tests.fakes.local_shop import (
        ЛокальнаяВыдача,
        ЛокальнаяПлощадка,
        ЛокальныйМагазин,
        СобытиеЗаказа,
    )
    from services.trading_core import ТорговоеСобытие, СостояниеВыдачи

    now = [100.0]
    runtime = tmp_path / "interrupted-shop-runtime"
    runtime.mkdir()
    database_path = runtime / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(database_path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ("opaque-interrupted-unit",))
    order = Заказ(
        "FakeMarket", "backup-interrupted-order", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "fake-order:backup-interrupted-order",
    )
    event = ТорговоеСобытие(
        "FakeMarket", "fake-event:backup-interrupted-order", "paid",
        "fake-idempotency:backup-interrupted-order", order.идентификатор,
    )
    paid = СобытиеЗаказа(event, order)
    marketplace = ЛокальнаяПлощадка()
    class АварийнаяВыдача(ЛокальнаяВыдача):
        def выполнить(self, _attempt):
            self.вызовы += 1
            raise SystemExit("synthetic crash after external request started")

    first_delivery = АварийнаяВыдача()
    marketplace.добавить(paid)
    shop = ЛокальныйМагазин(store, marketplace, first_delivery)

    with pytest.raises(SystemExit, match="synthetic crash after external request started"):
        shop.обработать_следующее()

    sending = store.получить_выдачу_заказа("FakeMarket", order.идентификатор)
    assert sending.состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
    assert first_delivery.вызовы == 1

    archive = tmp_path / "interrupted-shop.scbkp"
    restored_dir = tmp_path / "interrupted-shop-restored"
    backup.create_backup(runtime, archive, PASSPHRASE)
    assert backup.verify_backup(archive, PASSPHRASE)["files"] == 1
    assert backup.restore_backup(archive, restored_dir, PASSPHRASE)["files"] == 1

    now[0] = 161.0
    recovered_store = SQLiteТорговоеХранилище(
        restored_dir / database_path.name,
        clock=lambda: now[0],
    )
    recovered_marketplace = ЛокальнаяПлощадка()
    recovered_delivery = ЛокальнаяВыдача()
    recovered_shop = ЛокальныйМагазин(
        recovered_store, recovered_marketplace, recovered_delivery,
    )
    assert recovered_store.восстановить_прерванные_выдачи() == 1
    assert recovered_store.восстановить_прерванные_события() == 1
    recovered_marketplace.повторить(paid)

    assert recovered_shop.обработать_следующее() == "требуется_проверка"
    recovered_attempt = recovered_store.получить_выдачу_заказа(
        "FakeMarket", order.идентификатор,
    )
    assert recovered_attempt.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert recovered_store.получить_заказ(
        "FakeMarket", order.идентификатор,
    ).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert recovered_store.получить_резерв_заказа(
        "FakeMarket", order.идентификатор,
    ).состояние.value == "manual_review"
    assert recovered_store.свободные_единицы("steam-set") == ()
    assert first_delivery.вызовы + recovered_delivery.вызовы == 1
    assert recovered_store.проверить_целостность().здорово is True


def test_plugin_manager_state_survives_encrypted_backup_restore(tmp_path):
    from hashlib import sha256

    from plugin_manager import МенеджерМодулей
    from plugin_registry import МанифестМодуля

    runtime = tmp_path / "plugin-runtime"
    runtime.mkdir()
    database = runtime / "plugin_manager.sqlite3"
    package = b"synthetic opaque plugin package"
    manager = МенеджерМодулей(
        database,
        authorize=lambda actor, action, name: True,
        verify_source=lambda item, content: True,
    )
    manifest = МанифестМодуля(
        название="test-catalog",
        версия="1.0.0",
        автор_источник="synthetic-test-source",
        контрольная_сумма=sha256(package).hexdigest(),
        совместимая_версия_проекта=">=3.0",
        лицензия="MIT (synthetic test claim)",
    )
    manager.установить(manifest, package, actor_id=7)

    archive = tmp_path / "plugin-runtime.scbkp"
    restored = tmp_path / "plugin-runtime-restored"
    backup.create_backup(runtime, archive, PASSPHRASE)
    backup.verify_backup(archive, PASSPHRASE)
    backup.restore_backup(archive, restored, PASSPHRASE)

    recovered = МенеджерМодулей(
        restored / "plugin_manager.sqlite3",
        authorize=lambda actor, action, name: True,
        verify_source=lambda item, content: True,
    )
    modules = recovered.список()
    assert modules[0]["название"] == "test-catalog"
    assert modules[0]["версия"] == "1.0.0"
    assert recovered._get_package("test-catalog", "1.0.0") == package
    audit = recovered.аудит()
    assert audit[0]["action"] == "установка"
    assert audit[0]["actor_id"] == 7


def test_online_sqlite_snapshot_includes_wal_state_and_restores_trading_data(tmp_path, monkeypatch):
    database_path = tmp_path / "active-trading.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
    anchor = sqlite3.connect(database_path)
    anchor.execute("BEGIN")
    anchor.execute("SELECT COUNT(*) FROM inventory_units").fetchone()
    try:
        store.добавить_единицы("steam-set", ("online-unit-1", "online-unit-2"))
        order = Заказ(
            "FakeMarket", "online-backup-order", "steam-set", 1,
            СостояниеЗаказа.ОПЛАЧЕН, "online-backup:key",
        )
        reserve = store.создать(order, 1)
        wal_path = database_path.with_name(database_path.name + "-wal")
        assert wal_path.exists() and wal_path.stat().st_size > 0

        backup_file = tmp_path / "online-trading.scbkp"
        restored_dir = tmp_path / "online-restored"
        with monkeypatch.context() as scoped:
            scoped.setattr(backup.tempfile, "TemporaryDirectory", lambda *a, **kw: pytest.fail(
                "Online backup must not stage a plaintext database on disk"
            ))
            created = backup.create_sqlite_backup(database_path, backup_file, PASSPHRASE)
        assert created["files"] == 1
        assert backup.verify_backup(backup_file, PASSPHRASE)["files"] == 1
        backup.restore_backup(backup_file, restored_dir, PASSPHRASE)

        restored = SQLiteТорговоеХранилище(restored_dir / "trading.sqlite3")
        assert restored.получить(reserve.идентификатор) == reserve
        assert restored.свободные_единицы("steam-set") == ("online-unit-2",)
        assert restored.проверить_целостность().здорово is True
    finally:
        anchor.close()


def test_online_sqlite_snapshot_deadline_publishes_no_archive(tmp_path, monkeypatch):
    database = tmp_path / "source.sqlite3"
    SQLiteТорговоеХранилище(database)
    archive = tmp_path / "snapshot.scbkp"
    ticks = iter((0.0, 31.0))
    monkeypatch.setattr(backup, "_monotonic", lambda: next(ticks), raising=False)

    with pytest.raises(backup.RuntimeBackupError, match="истекло время"):
        backup.create_sqlite_backup(database, archive, PASSPHRASE)

    assert not archive.exists()


@pytest.mark.parametrize("filename", ["trading_core.sqlite3", "plugin_manager.sqlite3"])
def test_store_database_names_require_expected_tables(tmp_path, filename):
    source = tmp_path / "source"
    source.mkdir()
    database = source / filename
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    db.close()
    archive = tmp_path / "store.scbkp"
    destination = tmp_path / "restored"
    with pytest.raises(backup.RuntimeBackupError, match="required store database tables"):
        backup.create_backup(source, archive, PASSPHRASE)
    assert not archive.exists()
    backup._publish_archive(
        archive, PASSPHRASE, backup._archive_contents([(filename, database.read_bytes())]),
    )
    with pytest.raises(backup.RuntimeBackupError, match="required store database tables"):
        backup.verify_backup(archive, PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="required store database tables"):
        backup.restore_backup(archive, destination, PASSPHRASE)
    assert not destination.exists()


@pytest.mark.parametrize("fail", [False, True])
def test_coordinated_store_backup_releases_writers_before_publication(tmp_path, monkeypatch, fail):
    from plugin_manager import МенеджерМодулей
    from playerok_orders import event_spool_path_for_ledger, list_pending_events, queue_pending_event
    from runtime.store_operation_gate import StoreOperationGate

    source = tmp_path / "source"
    source.mkdir()
    archive = tmp_path / "store.scbkp"
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    core = SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    if not fail:
        МенеджерМодулей(
            source / "plugin_manager.sqlite3",
            authorize=lambda *_args: False, verify_source=lambda *_args: False,
        )
    phases = []
    pending_event = {
        "event_type": "DEAL_STATUS_CHANGED", "deal_id": "pending-deal", "status": "PAID",
        "has_trade_url": False, "seen_at": 1,
    }
    optional_files = {
        "funpay_config.json": '{"seen_msgs":{"synthetic-chat":"processed"}}',
        "inventory_cache.json": '{"synthetic":true}',
        "products.json": "[]",
        "financial_records.json": '{"synthetic-profit":12}',
        "financial_expenses.json": '{"version":1,"complete":true,"currency":"RUB","entries":[]}',
        "inventory_valuations.json": '{"version":1,"scope":"store","values":[]}',
        "steam_accounts.json": '{"test-profile":{}}',
        "steam_product_map.json": '{"version":1,"unit_to_product":{}}',
        "steam_set_rules.json": '{"version":1,"products":{}}',
        "steam_account_metadata.json": '{"version":1,"accounts":{"test-profile":{"группа":"Фарминг","роль":"Основной"}}}',
        "steam_session.json": '{"steamLoginSecure":"synthetic-session-secret"}',
    }
    if fail:
        # Exercise writer resumption after archive validation fails. The
        # plugin manager DB is intentionally absent in this branch because
        # this synthetic runtime has not initialized the manager.
        optional_files["financial_records.json"] = '{"broken":'
    gate = StoreOperationGate()
    publish = backup._publish_archive

    @contextmanager
    def pause_writers():
        with gate.operation():
            core.добавить_единицы("test-product", ("committed-before-pause",))
            (source / "funpay_orders.json").write_text('{"captured":true}', encoding="utf-8")
            queue_pending_event(pending_event, event_spool_path_for_ledger(source / "playerok_orders.json"))
            for name, content in optional_files.items():
                (source / name).write_text(content, encoding="utf-8")
        try:
            with gate.pause(timeout=1):
                phases.append("paused")
                yield
        finally:
            with gate.operation():
                phases.append("resumed")
                (source / "funpay_orders.json").write_text('{"captured":false}', encoding="utf-8")

    def publish_after_resume(*args):
        assert phases == ["paused", "resumed"]
        phases.append("published")
        return publish(*args)

    monkeypatch.setattr(backup, "_publish_archive", publish_after_resume)
    if fail:
        with pytest.raises(backup.RuntimeBackupError):
            backup.create_coordinated_store_backup(source, archive, PASSPHRASE, pause_writers)
        assert phases == ["paused", "resumed"]
        assert not archive.exists()
    else:
        database = source / "trading_core.sqlite3"
        with closing(sqlite3.connect(database)) as reader:
            assert reader.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
            reader.execute("BEGIN")
            assert reader.execute("SELECT COUNT(*) FROM inventory_units").fetchone() == (0,)
            backup.create_coordinated_store_backup(source, archive, PASSPHRASE, pause_writers)
            assert database.with_name(database.name + "-wal").stat().st_size > 32
            assert reader.execute("SELECT COUNT(*) FROM inventory_units").fetchone() == (0,)
        restored = tmp_path / "restored"
        assert backup.restore_backup(archive, restored, PASSPHRASE)["files"] == 17
        for name, content in optional_files.items():
            assert (restored / name).read_text(encoding="utf-8") == content
        assert b"synthetic-session-secret" not in archive.read_bytes()
        assert b"steam_account_metadata.json" not in archive.read_bytes()
        assert "Фарминг".encode("utf-8") not in archive.read_bytes()
        pending = list_pending_events(event_spool_path_for_ledger(restored / "playerok_orders.json"))
        assert [event["deal_id"] for _, event in pending] == ["pending-deal"]
        assert phases == ["paused", "resumed", "published"]
        assert (restored / "funpay_orders.json").read_text(encoding="utf-8") == '{"captured":true}'
        with closing(sqlite3.connect(restored / database.name)) as copied:
            assert copied.execute("SELECT unit_id FROM inventory_units").fetchall() == [
                ("committed-before-pause",),
            ]


def test_coordinated_store_backup_allows_uninitialized_plugin_manager_db(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    archive = tmp_path / "store.scbkp"

    result = backup.create_coordinated_store_backup(
        source, archive, PASSPHRASE, nullcontext,
    )

    assert result["files"] == 4
    restored = tmp_path / "restored"
    assert backup.restore_backup(archive, restored, PASSPHRASE)["files"] == 4
    assert not (restored / "plugin_manager.sqlite3").exists()


def test_coordinated_store_backup_rejects_archive_inside_project(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")

    project = tmp_path / "project"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    archive = project / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="файл архива должен находиться вне каталога проекта"):
        backup.create_coordinated_store_backup(
            source, archive, PASSPHRASE, nullcontext, project_dir=project,
        )

    assert not archive.exists()


@pytest.mark.parametrize("sidecar", ["wal", "shm", "journal"])
def test_coordinated_store_backup_rejects_plugin_database_sidecar_without_database(
    tmp_path, sidecar,
):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    (source / f"plugin_manager.sqlite3-{sidecar}").write_bytes(b"orphaned journal")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="журнал без основной базы"):
        backup.create_coordinated_store_backup(
            source, archive, PASSPHRASE, nullcontext,
        )
    assert not archive.exists()


def test_coordinated_store_backup_restores_funpay_cardinal_inbox(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from integrations.funpay_cardinal.steam_cart_bridge import (
        on_new_order, read_order_event,
    )
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    monkeypatch.setenv("CARDBOT_DATA_DIR", str(source))
    cardinal = SimpleNamespace(profile=SimpleNamespace(get_sorted_lots=lambda _depth: {}))
    cardinal_event = SimpleNamespace(
        order=SimpleNamespace(id="ABC123", description="", subcategory=SimpleNamespace(id=12)),
    )
    on_new_order(cardinal, cardinal_event)
    assert (source / backup.STORE_SNAPSHOT_LOCK_NAME).is_file()
    event = read_order_event(source / "funpay_cardinal_inbox", "ABC123")
    archive = tmp_path / "store.scbkp"

    backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PASSPHRASE, required_files=backup._STORE_DATA_FILES)

    assert read_order_event(restored / "funpay_cardinal_inbox", "ABC123") == event


def test_coordinated_store_backup_restores_funpay_ledger_archive(tmp_path):
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    archive_name = "funpay_orders.json.backup_20261212_151200_123456.json"
    ledger_snapshot = {
        "orders": {"synthetic-order": {"buyer": "Synthetic Buyer", "status": "completed"}},
    }
    (source / archive_name).write_text(json.dumps(ledger_snapshot), encoding="utf-8")
    archive = tmp_path / "store.scbkp"

    result = backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert result["files"] == 6
    assert b"Synthetic Buyer" not in archive.read_bytes()
    assert archive_name.encode("utf-8") not in archive.read_bytes()
    assert backup.verify_backup(archive, PASSPHRASE)["files"] == 6

    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PASSPHRASE)
    assert json.loads((restored / archive_name).read_text(encoding="utf-8")) == ledger_snapshot


@pytest.mark.parametrize("payload", [b"[]", b'{"orders":{},"orders":{}}'])
def test_funpay_ledger_archive_member_rejects_invalid_json(payload):
    archive_name = "funpay_orders.json.backup_20261212_151200_123456.json"

    with pytest.raises(backup.RuntimeBackupError, match="store JSON is invalid"):
        backup._validate_backup_member(archive_name, payload)


@pytest.mark.parametrize("unknown_name", [
    "new_component.json", "new_component.sqlite3", "new_component.sqlite3-wal",
    "new_component.jsonl", "vouchers.json.tmp", "extra/new_component.json",
    "extra/deep/new_component.sqlite3", "extra/deep/new_component.json.tmp",
    "funpay_orders.json.backup_invalid.json",
    "funpay_orders.json.backup_20261312_151200_123456.json",
])
def test_coordinated_store_backup_rejects_uncovered_state_files(tmp_path, unknown_name):
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    (source / unknown_name).parent.mkdir(parents=True, exist_ok=True)
    (source / unknown_name).write_text("{}", encoding="utf-8")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="неизвестный файл состояния"):
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert not archive.exists()


def test_coordinated_store_backup_rejects_uncovered_directory_link(tmp_path):
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "uncovered.json").write_text("{}", encoding="utf-8")
    try:
        (source / "linked").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"directory symlinks are unavailable: {type(exc).__name__}")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="содержит ссылку"):
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert not archive.exists()


def test_coordinated_store_backup_restores_supplier_health_directory(tmp_path):
    from plugin_manager import МенеджерМодулей
    from supplier_health import записать_результат_каталога, _прочитать

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    fingerprint = "a" * 64
    state = source / "supplier_health" / f"{fingerprint}.json"
    записать_результат_каталога(
        state, успех=True, длительность_мс=42, provider_fingerprint=fingerprint, время=1,
    )
    archive = tmp_path / "store.scbkp"

    backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PASSPHRASE)

    assert _прочитать(restored / "supplier_health" / state.name) == _прочитать(state)


@pytest.mark.parametrize("filename", ["unfinished.tmp", f"{'a' * 64}.json"])
def test_coordinated_store_backup_rejects_invalid_supplier_health(tmp_path, filename):
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    health_dir = source / "supplier_health"
    health_dir.mkdir()
    (health_dir / filename).write_text("{}", encoding="utf-8")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="supplier health"):
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert not archive.exists()


@pytest.mark.parametrize("filename", ["ABC123.json.tmp", "ABC123.json"])
def test_coordinated_store_backup_rejects_incomplete_funpay_inbox(tmp_path, filename):
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    inbox = source / "funpay_cardinal_inbox"
    inbox.mkdir()
    (inbox / filename).write_text("{}", encoding="utf-8")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="FunPay inbox"):
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert not archive.exists()


def test_coordinated_store_backup_rejects_invalid_optional_json(tmp_path):
    from plugin_manager import МенеджерМодулей

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    (source / "financial_records.json").write_text('{"profit":1,"profit":2}', encoding="utf-8")
    archive = tmp_path / "store.scbkp"

    with pytest.raises(backup.RuntimeBackupError, match="store JSON is invalid"):
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    assert not archive.exists()


def test_directory_backup_rejects_live_sqlite_wal_sidecars(tmp_path):
    runtime = tmp_path / "active-runtime"
    runtime.mkdir()
    database = runtime / "trading_core.sqlite3"
    with sqlite3.connect(database) as writer:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("CREATE TABLE marker (value TEXT NOT NULL)")
    reader = sqlite3.connect(database)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM marker").fetchone()
    try:
        with sqlite3.connect(database) as writer:
            writer.execute("INSERT INTO marker VALUES ('uncheckpointed')")
        assert database.with_name(database.name + "-wal").exists()
        archive = tmp_path / "unsafe-live-copy.scbkp"
        with pytest.raises(backup.RuntimeBackupError, match="SQLite WAL"):
            backup.create_backup(runtime, archive, PASSPHRASE)
        assert not archive.exists()
    finally:
        reader.close()


@pytest.mark.parametrize("data", [b"SQLite format 3\x00broken-page-data", b"", b"invalid header"])
def test_restore_rejects_corrupt_sqlite_before_publishing_destination(tmp_path, data):
    runtime = tmp_path / "runtime-with-corrupt-database"
    runtime.mkdir()
    (runtime / "trading.sqlite3").write_bytes(data)
    backup_file = tmp_path / "corrupt-sqlite.scbkp"
    destination = tmp_path / "restored-runtime"
    with pytest.raises(backup.RuntimeBackupError, match="SQLite.*integrity"):
        backup.create_backup(runtime, backup_file, PASSPHRASE)
    assert not backup_file.exists()

    # Simulate an archive produced by an older version.
    backup._publish_archive(
        backup_file, PASSPHRASE, backup._archive_contents([("trading.sqlite3", data)]),
    )

    with pytest.raises(backup.RuntimeBackupError, match="SQLite.*integrity"):
        backup.verify_backup(backup_file, PASSPHRASE)

    with pytest.raises(backup.RuntimeBackupError, match="SQLite.*integrity"):
        backup.restore_backup(backup_file, destination, PASSPHRASE)

    assert not destination.exists()
    assert not list(tmp_path.glob(".scbkp-restore-*"))


def test_backup_rejects_inconsistent_core_reservation(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    database = runtime / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database)
    store.добавить_единицы("steam-set", ["synthetic-unit"])
    store.создать(Заказ("FunPay", "order-1", "steam-set", 1,
                      СостояниеЗаказа.ОПЛАЧЕН, "synthetic-order"), 1)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE reservations SET unit_count = 2")
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchone() is None

    archive = tmp_path / "bad-reservation.scbkp"
    with pytest.raises(backup.RuntimeBackupError, match="trading core integrity"):
        backup.create_backup(runtime, archive, PASSPHRASE)
    assert not archive.exists()
    backup._publish_archive(
        archive, PASSPHRASE, backup._archive_contents([(database.name, database.read_bytes())]),
    )
    with pytest.raises(backup.RuntimeBackupError, match="trading core integrity"):
        backup.verify_backup(archive, PASSPHRASE)
    destination = tmp_path / "restored"
    with pytest.raises(backup.RuntimeBackupError, match="trading core integrity"):
        backup.restore_backup(archive, destination, PASSPHRASE)
    assert not destination.exists()


def test_backup_rejects_newer_trading_schema_before_publication(tmp_path):
    runtime = tmp_path / "runtime-with-future-schema"
    runtime.mkdir()
    database = runtime / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database)
    store.добавить_единицы("steam-set", ["synthetic-unit"])
    with sqlite3.connect(database) as connection:
        connection.execute(f"PRAGMA user_version = {ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ + 1}")
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)

    archive = tmp_path / "future-schema.scbkp"
    destination = tmp_path / "restored-future-schema"
    database_bytes = database.read_bytes()

    with pytest.raises(backup.RuntimeBackupError, match="новее поддерживаемой"):
        backup.create_backup(runtime, archive, PASSPHRASE)
    assert not archive.exists()

    # Архив мог быть создан приложением с более новой схемой.
    backup._publish_archive(
        archive, PASSPHRASE, backup._archive_contents([(database.name, database_bytes)]),
    )
    with pytest.raises(backup.RuntimeBackupError, match="новее поддерживаемой"):
        backup.verify_backup(archive, PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="новее поддерживаемой"):
        backup.restore_backup(archive, destination, PASSPHRASE)

    assert not destination.exists()
    assert not list(tmp_path.glob(".scbkp-restore-*"))


def test_restore_rejects_sqlite_foreign_key_violation_before_publication(tmp_path):
    runtime = tmp_path / "runtime-with-broken-relations"
    runtime.mkdir()
    database_path = runtime / "trading.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        connection.execute(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
        )
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("INSERT INTO child(parent_id) VALUES (42)")
    backup_file = tmp_path / "broken-relations.scbkp"
    destination = tmp_path / "restored-runtime"
    with pytest.raises(backup.RuntimeBackupError, match="SQLite.*integrity"):
        backup.create_backup(runtime, backup_file, PASSPHRASE)
    assert not backup_file.exists()
    backup._publish_archive(
        backup_file, PASSPHRASE,
        backup._archive_contents([(database_path.name, database_path.read_bytes())]),
    )

    with pytest.raises(backup.RuntimeBackupError, match="SQLite.*integrity"):
        backup.restore_backup(backup_file, destination, PASSPHRASE)

    assert not destination.exists()
    assert not list(tmp_path.glob(".scbkp-restore-*"))


def test_wrong_passphrase_and_tampering_fail_before_restore(tmp_path):
    runtime = _make_runtime(tmp_path)
    backup_file = tmp_path / "portable.scbkp"
    backup.create_backup(runtime, backup_file, PASSPHRASE)
    restored = tmp_path / "restored"

    with pytest.raises(backup.RuntimeBackupError, match="authentication failed"):
        backup.restore_backup(backup_file, restored, "wrong-passphrase-012345678901234")
    assert not restored.exists()

    damaged = bytearray(backup_file.read_bytes())
    damaged[-1] ^= 1
    backup_file.write_bytes(damaged)
    with pytest.raises(backup.RuntimeBackupError, match="authentication failed"):
        backup.verify_backup(backup_file, PASSPHRASE)


def test_create_does_not_publish_damaged_archive(monkeypatch, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "vouchers.json").write_text("{}", encoding="utf-8")
    archive = tmp_path / "store.scbkp"
    real_fsync = backup.os.fsync

    def damage_before_sync(fd):
        backup.os.ftruncate(fd, 16)
        real_fsync(fd)

    monkeypatch.setattr(backup.os, "fsync", damage_before_sync)
    with pytest.raises(backup.RuntimeBackupError, match="backup write verification failed"):
        backup.create_backup(source, archive, PASSPHRASE)
    assert set(tmp_path.iterdir()) == {source}


def test_create_refuses_overwrite_and_backup_inside_source(tmp_path):
    runtime = _make_runtime(tmp_path)
    output = tmp_path / "portable.scbkp"
    output.write_bytes(b"existing")
    with pytest.raises(backup.RuntimeBackupError, match="already exists"):
        backup.create_backup(runtime, output, PASSPHRASE)
    assert output.read_bytes() == b"existing"

    with pytest.raises(backup.RuntimeBackupError, match="outside"):
        backup.create_backup(runtime, runtime / "portable.scbkp", PASSPHRASE)


@pytest.mark.parametrize("mode", ["runtime", "coordinated", "sqlite"])
def test_create_refuses_archive_inside_code_project(tmp_path, monkeypatch, mode):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(backup, "__file__", str(project / "runtime_backup.py"))
    source = tmp_path / "runtime"
    source.mkdir()
    archive = project / "store.scbkp"

    if mode == "coordinated":
        for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
            (source / name).write_text("{}", encoding="utf-8")
        SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
        create = lambda: backup.create_coordinated_store_backup(
            source, archive, PASSPHRASE, nullcontext,
        )
    elif mode == "sqlite":
        database = source / "trading_core.sqlite3"
        SQLiteТорговоеХранилище(database)
        create = lambda: backup.create_sqlite_backup(database, archive, PASSPHRASE)
    else:
        (source / "vouchers.json").write_text("{}", encoding="utf-8")
        create = lambda: backup.create_backup(source, archive, PASSPHRASE)

    with pytest.raises(backup.RuntimeBackupError, match="backup file must be outside project directory"):
        create()

    assert not archive.exists()


def test_restore_refuses_existing_destination_without_modification(tmp_path):
    runtime = _make_runtime(tmp_path)
    backup_file = tmp_path / "portable.scbkp"
    backup.create_backup(runtime, backup_file, PASSPHRASE)
    destination = tmp_path / "existing"
    destination.mkdir()
    sentinel = destination / "keep.txt"
    sentinel.write_text("preserve", encoding="utf-8")

    with pytest.raises(backup.RuntimeBackupError, match="already exists"):
        backup.restore_backup(backup_file, destination, PASSPHRASE)
    assert sentinel.read_text(encoding="utf-8") == "preserve"


def test_restore_does_not_replace_empty_destination_created_during_publication(monkeypatch, tmp_path):
    runtime = _make_runtime(tmp_path)
    backup_file = tmp_path / "portable.scbkp"
    backup.create_backup(runtime, backup_file, PASSPHRASE)
    destination = tmp_path / "raced-destination"
    publish = backup._rename_directory_no_replace

    def create_racing_target(source, target):
        target.mkdir()
        (target / "keep.txt").write_text("preserve", encoding="utf-8")
        return publish(source, target)

    monkeypatch.setattr(backup, "_rename_directory_no_replace", create_racing_target)
    with pytest.raises(backup.RuntimeBackupError, match="destination already exists"):
        backup.restore_backup(backup_file, destination, PASSPHRASE)

    assert (destination / "keep.txt").read_text(encoding="utf-8") == "preserve"
    assert not list(tmp_path.glob(".scbkp-restore-*"))


def test_restore_refuses_dangling_destination_symlink(tmp_path):
    runtime = _make_runtime(tmp_path)
    backup_file = tmp_path / "portable.scbkp"
    backup.create_backup(runtime, backup_file, PASSPHRASE)
    target = tmp_path / "outside" / "restore-target"
    destination_link = tmp_path / "restore-link"
    try:
        destination_link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"directory symlinks are unavailable: {type(exc).__name__}")

    with pytest.raises(backup.RuntimeBackupError, match="symbolic link"):
        backup.restore_backup(backup_file, destination_link, PASSPHRASE)

    assert destination_link.is_symlink()
    assert not target.exists()


def test_restore_refuses_backup_file_symlink(tmp_path):
    runtime = _make_runtime(tmp_path)
    backup_file = tmp_path / "portable.scbkp"
    backup.create_backup(runtime, backup_file, PASSPHRASE)
    backup_link = tmp_path / "backup-link.scbkp"
    try:
        backup_link.symlink_to(backup_file)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"file symlinks are unavailable: {type(exc).__name__}")
    destination = tmp_path / "restored"

    with pytest.raises(backup.RuntimeBackupError, match="backup file is unavailable"):
        backup.restore_backup(backup_link, destination, PASSPHRASE)

    assert backup_link.is_symlink()
    assert not destination.exists()


def test_restore_rejects_authenticated_archive_with_unsafe_path(tmp_path):
    salt = b"s" * backup._SALT_BYTES
    nonce = b"n" * backup._NONCE_BYTES
    manifest = json.dumps({
        "format_version": 1,
        "created_at": "test",
        "files": [{"path": "../escape.txt", "size": 1, "sha256": "0" * 64}],
    }).encode()
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(backup._MANIFEST_NAME, manifest)
        archive.writestr("../escape.txt", b"x")
    header = backup._MAGIC + salt + nonce
    ciphertext = backup.AESGCM(backup._derive_key(PASSPHRASE, salt)).encrypt(
        nonce, buffer.getvalue(), header
    )
    backup_file = tmp_path / "unsafe.scbkp"
    backup_file.write_bytes(header + ciphertext)

    with pytest.raises(backup.RuntimeBackupError, match="unsafe path"):
        backup.verify_backup(backup_file, PASSPHRASE)
    assert not (tmp_path.parent / "escape.txt").exists()


def test_verify_rejects_authenticated_manifest_with_duplicate_json_keys(tmp_path):
    salt = b"d" * backup._SALT_BYTES
    nonce = b"m" * backup._NONCE_BYTES
    data = b"state"
    manifest = (
        b'{"format_version":1,"format_version":1,"created_at":"test",'
        b'"files":[{"path":"state.json","size":5,"sha256":"'
        + hashlib.sha256(data).hexdigest().encode()
        + b'"}]}'
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(backup._MANIFEST_NAME, manifest)
        archive.writestr("state.json", data)
    header = backup._MAGIC + salt + nonce
    ciphertext = backup.AESGCM(backup._derive_key(PASSPHRASE, salt)).encrypt(
        nonce, buffer.getvalue(), header
    )
    backup_file = tmp_path / "duplicate-manifest.scbkp"
    backup_file.write_bytes(header + ciphertext)

    with pytest.raises(backup.RuntimeBackupError, match="manifest is invalid"):
        backup.verify_backup(backup_file, PASSPHRASE)


def test_restore_rejects_authenticated_archive_with_wrong_file_digest(tmp_path):
    salt = b"s" * backup._SALT_BYTES
    nonce = b"n" * backup._NONCE_BYTES
    data = b"authenticated payload"
    manifest = json.dumps({
        "format_version": 1,
        "created_at": "test",
        "files": [{
            "path": "state.json",
            "size": len(data),
            "sha256": "0" * 64,
        }],
    }).encode()
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(backup._MANIFEST_NAME, manifest)
        archive.writestr("state.json", data)
    header = backup._MAGIC + salt + nonce
    ciphertext = backup.AESGCM(backup._derive_key(PASSPHRASE, salt)).encrypt(
        nonce, buffer.getvalue(), header
    )
    backup_file = tmp_path / "mismatched-digest.scbkp"
    backup_file.write_bytes(header + ciphertext)
    destination = tmp_path / "restored"

    with pytest.raises(backup.RuntimeBackupError, match="integrity check failed"):
        backup.restore_backup(backup_file, destination, PASSPHRASE)

    assert not destination.exists()


def test_verify_normalizes_authenticated_archive_crc_failure(tmp_path):
    salt = b"s" * backup._SALT_BYTES
    nonce = b"n" * backup._NONCE_BYTES
    data = b"authenticated payload"
    manifest = json.dumps({
        "format_version": 1,
        "created_at": "test",
        "files": [{
            "path": "state.json",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }],
    }).encode()
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_STORED) as archive:
        archive.writestr(backup._MANIFEST_NAME, manifest)
        archive.writestr("state.json", data)

    payload = bytearray(buffer.getvalue())
    with ZipFile(BytesIO(payload), "r") as archive:
        info = archive.getinfo("state.json")
    name_length, extra_length = struct.unpack_from("<HH", payload, info.header_offset + 26)
    data_offset = info.header_offset + 30 + name_length + extra_length
    payload[data_offset] ^= 0x01  # corrupt member bytes while keeping central CRC intact

    header = backup._MAGIC + salt + nonce
    ciphertext = backup.AESGCM(backup._derive_key(PASSPHRASE, salt)).encrypt(
        nonce, bytes(payload), header
    )
    backup_file = tmp_path / "bad-crc.scbkp"
    backup_file.write_bytes(header + ciphertext)

    with pytest.raises(backup.RuntimeBackupError, match="archive content is invalid"):
        backup.verify_backup(backup_file, PASSPHRASE)


@pytest.mark.parametrize(("filename", "content"), [
    ("vouchers.json", b'{"vouchers":'),
    ("playerok_orders.pending-events.json", b"[]"),
    ("funpay_orders.json", b'{"orders":{},"orders":{}}'),
    ("products.json", b"{}"),
])
def test_store_json_is_checked_before_creation_and_restore(tmp_path, filename, content):
    source = tmp_path / "source"
    source.mkdir()
    (source / filename).write_bytes(content)
    archive = tmp_path / "store.scbkp"
    destination = tmp_path / "restored"
    with pytest.raises(backup.RuntimeBackupError, match="store JSON"):
        backup.create_backup(source, archive, PASSPHRASE)
    assert not archive.exists()
    backup._publish_archive(
        archive, PASSPHRASE, backup._archive_contents([(filename, content)]),
    )
    with pytest.raises(backup.RuntimeBackupError, match="store JSON"):
        backup.verify_backup(archive, PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="store JSON"):
        backup.restore_backup(archive, destination, PASSPHRASE)
    assert not destination.exists()


def test_backup_aborts_before_echoing_passphrase(monkeypatch):
    from getpass import GetPassWarning

    def fallback(_prompt):
        warnings.warn("synthetic terminal unavailable", GetPassWarning)
        pytest.fail("Запущен ввод парольной фразы с эхом")

    monkeypatch.setattr(backup, "getpass", fallback)
    with pytest.raises(backup.RuntimeBackupError, match="secure passphrase input"):
        backup._prompt_passphrase(confirm=True)


def test_backup_passphrase_confirmation_accepts_unicode(monkeypatch):
    phrase = "синтетическая-парольная-фраза-для-теста"
    monkeypatch.setattr(backup, "getpass", lambda prompt: phrase)
    assert backup._prompt_passphrase(confirm=True) == phrase


def test_cli_explains_corrupt_database_without_revealing_path(monkeypatch, tmp_path, capsys):
    runtime = _make_runtime(tmp_path)
    (runtime / "private.sqlite3").write_bytes(b"corrupt")
    archive = tmp_path / "private.scbkp"
    monkeypatch.setattr(backup, "getpass", lambda *_args: PASSPHRASE)

    assert backup.main([
        "create", "--data-dir", str(runtime), "--output", str(archive), "--offline-confirmed",
    ]) == 1
    output = capsys.readouterr().out
    assert "SQLite не прошла проверку целостности" in output
    assert "private" not in output
    assert PASSPHRASE not in output
    assert not archive.exists()


def test_cli_create_requires_specified_files_before_publishing(monkeypatch, tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    (source / "funpay_orders.json").write_text('{"orders": {}}', encoding="utf-8")
    archive = tmp_path / "backups" / "store.scbkp"
    monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: PASSPHRASE)
    args = ["create", "--data-dir", str(source), "--output", str(archive),
            "--offline-confirmed", "--require-file", "funpay_orders.json"]

    assert backup.main([*args, "--require-file", "playerok_orders.json"]) == 1
    assert "отсутствуют обязательные файлы" in capsys.readouterr().out
    assert not archive.parent.exists()
    assert backup.main(args) == 0
    assert backup.verify_backup(archive, PASSPHRASE, required_files=["funpay_orders.json"])["files"] == 1


def test_cli_store_profile_rejects_missing_plugin_db(monkeypatch, tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    archive = tmp_path / "store.scbkp"
    destination = tmp_path / "restored"
    monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: PASSPHRASE)
    assert backup.main([
        "create", "--data-dir", str(source), "--output", str(archive),
        "--offline-confirmed", "--require-store-data",
    ]) == 1
    assert not archive.exists()
    backup.create_backup(source, archive, PASSPHRASE)
    assert backup.main(["verify", "--backup", str(archive), "--require-store-data"]) == 1
    assert backup.main([
        "restore", "--backup", str(archive), "--destination", str(destination),
        "--restore-confirmed", "--require-store-data",
    ]) == 1
    assert not destination.exists()
    assert capsys.readouterr().out.count("отсутствуют обязательные файлы") == 3


def test_cli_verify_checks_required_files_without_restoring(monkeypatch, tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    (source / "funpay_orders.json").write_text('{"orders": {}}', encoding="utf-8")
    archive = tmp_path / "store.scbkp"
    backup.create_backup(source, archive, PASSPHRASE)
    monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: PASSPHRASE)
    args = ["verify", "--backup", str(archive), "--require-file", "funpay_orders.json"]

    assert backup.main(args) == 0
    assert "Копия проверена" in capsys.readouterr().out
    assert backup.main([*args, "--require-file", "playerok_orders.json"]) == 1
    assert "отсутствуют обязательные файлы" in capsys.readouterr().out
    assert set(tmp_path.iterdir()) == {source, archive}


def test_cli_restore_refuses_missing_required_file_before_creating_destination(
    monkeypatch, tmp_path, capsys,
):
    source = tmp_path / "source"
    source.mkdir()
    (source / "funpay_orders.json").write_text('{"orders": {}}', encoding="utf-8")
    archive = tmp_path / "store.scbkp"
    backup.create_backup(source, archive, PASSPHRASE)
    monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: PASSPHRASE)
    destination = tmp_path / "staging" / "restored"
    args = ["restore", "--backup", str(archive), "--destination", str(destination),
            "--restore-confirmed"]

    assert backup.main([*args, "--require-file", "playerok_orders.json"]) == 1
    assert "отсутствуют обязательные файлы" in capsys.readouterr().out
    assert not destination.parent.exists()
    assert backup.main([*args, "--require-file", "funpay_orders.json"]) == 0
    assert (destination / "funpay_orders.json").read_bytes() == (
        source / "funpay_orders.json"
    ).read_bytes()


@pytest.mark.parametrize("command", ["create", "create-store"])
def test_offline_cli_refuses_while_polling_guard_is_held(monkeypatch, tmp_path, capsys, command):
    from runtime.process_guards import acquire_polling_guard

    def fail_prompt(confirm):
        pytest.fail("Запрос пароля при занятой блокировке")

    monkeypatch.setattr(backup, "_prompt_passphrase", fail_prompt)
    with acquire_polling_guard(Path(backup.__file__).resolve().parent) as acquired:
        assert acquired
        assert backup.main([
            command, "--data-dir", str(tmp_path), "--output",
            str(tmp_path / "store.scbkp"), "--offline-confirmed",
        ]) == 1
    assert "бот удерживает блокировку" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_create_store_refuses_data_lock_before_prompting(monkeypatch, tmp_path, capsys):
    from runtime.process_guards import acquire_store_data_lock

    source = tmp_path / "source"
    source.mkdir()
    archive = tmp_path / "store.scbkp"
    monkeypatch.setattr(backup, "getpass", lambda *_args: pytest.fail("Запрос пароля при занятом каталоге"))
    held = acquire_store_data_lock(source)
    assert held is not None
    with held:
        assert backup.main([
            "create-store", "--data-dir", str(source), "--output", str(archive), "--offline-confirmed",
        ]) == 1
    assert "Каталог магазина занят другим процессом" in capsys.readouterr().out
    assert not archive.exists()


def test_create_refuses_data_lock_before_prompting(monkeypatch, tmp_path, capsys):
    from runtime.process_guards import acquire_store_data_lock

    source = tmp_path / "source"
    source.mkdir()
    archive = tmp_path / "store.scbkp"
    monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: pytest.fail("Запрос пароля при занятом каталоге"))
    held = acquire_store_data_lock(source)
    assert held is not None
    with held:
        assert backup.main([
            "create", "--data-dir", str(source), "--output", str(archive), "--offline-confirmed",
        ]) == 1
    assert "Каталог магазина занят другим процессом" in capsys.readouterr().out
    assert not archive.exists()


def test_create_store_refuses_dashboard_snapshot_guard_before_prompting(
    monkeypatch, tmp_path, capsys,
):
    from runtime.process_guards import acquire_store_snapshot_guard

    source = tmp_path / "source"
    source.mkdir()
    archive = tmp_path / "store.scbkp"
    monkeypatch.setattr(backup, "getpass", lambda *_args: pytest.fail("Запрос пароля при активной записи панели"))
    held = acquire_store_snapshot_guard(source)
    assert held is not None
    with held:
        assert backup.main([
            "create-store", "--data-dir", str(source), "--output", str(archive), "--offline-confirmed",
        ]) == 1
    assert "локальная панель сохраняет метки профиля Steam" in capsys.readouterr().out
    assert not archive.exists()


def test_bot_refuses_to_start_while_store_data_is_locked(tmp_path):
    import os
    import subprocess
    import sys

    from runtime.process_guards import acquire_store_data_lock

    project = Path(backup.__file__).resolve().parent
    held = acquire_store_data_lock(tmp_path)
    assert held is not None
    probe = (
        "import bot; "
        "bot._configure_runtime_logging = lambda: (_ for _ in ()).throw("
        "AssertionError('runtime startup reached')); "
        "bot.run_bot()"
    )
    with held:
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=project,
            env={**os.environ, "CARDBOT_DATA_DIR": str(tmp_path), "TG_TOKEN": "123:synthetic"},
            capture_output=True, timeout=15, check=False,
        )
    assert result.returncode == 26
    assert {path.name for path in tmp_path.iterdir()} == {backup.STORE_DATA_LOCK_NAME}


def test_bot_refused_by_polling_guard_leaves_existing_runtime_untouched(tmp_path):
    import os
    import subprocess
    import sys

    from runtime.process_guards import acquire_polling_guard

    project = Path(backup.__file__).resolve().parent
    with acquire_polling_guard(project) as acquired:
        assert acquired
        result = subprocess.run(
            [sys.executable, str(project / "bot.py")],
            env={**os.environ, "CARDBOT_DATA_DIR": str(tmp_path), "TG_TOKEN": "123:synthetic"},
            capture_output=True, timeout=15, check=False,
        )
    assert result.returncode == 23
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("command", ["create", "create-store"])
def test_cli_requires_offline_confirmation_before_prompting(monkeypatch, tmp_path, capsys, command):
    monkeypatch.setattr(backup, "getpass", lambda *_args: pytest.fail("must not prompt"))

    assert backup.main([
        command, "--data-dir", str(_make_runtime(tmp_path)),
        "--output", str(tmp_path / "portable.scbkp"),
    ]) == 1
    assert "--offline-confirmed" in capsys.readouterr().out


@pytest.mark.parametrize("source_option", [None, "--windows-credential", "--systemd-credential"])
def test_cli_creates_and_verifies_coordinated_store_backup(monkeypatch, tmp_path, source_option):
    from plugin_manager import МенеджерМодулей
    from services import supplier_delivery_vault
    from types import SimpleNamespace

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    archive = tmp_path / "store.scbkp"
    options = [source_option] if source_option else []
    if source_option == "--windows-credential":
        def get_credential(service, username):
            assert service == "SteamCartManager/RuntimeBackup"
            assert username == "backup"
            return SimpleNamespace(username=username, password=PASSPHRASE)

        monkeypatch.setattr(
            supplier_delivery_vault, "_создать_windows_credential_backend",
            lambda: SimpleNamespace(get_credential=get_credential),
        )
    if source_option == "--systemd-credential":
        from services import supplier_systemd_credentials

        def read_credential(name):
            assert name == "steam-cart-runtime-backup"
            return (PASSPHRASE + "\n").encode("utf-8")

        monkeypatch.setattr(supplier_systemd_credentials, "прочитать_systemd_credential", read_credential, raising=False)
    monkeypatch.setattr(
        backup, "_prompt_passphrase",
        lambda confirm: pytest.fail("Запрошен ручной ввод") if confirm and source_option else PASSPHRASE,
    )
    create_args = ["create-store", "--data-dir", str(source), "--offline-confirmed", "--verify-after-create", *options]
    if source_option:
        output_dir = tmp_path / "archives"
        create_args.extend(("--output-dir", str(output_dir)))
        assert backup.main(create_args) == 0
        first, = output_dir.glob("store-*.scbkp")
        original = first.read_bytes()
        assert backup.main(create_args) == 0
        second, = set(output_dir.glob("store-*.scbkp")) - {first}
        assert first.read_bytes() == original
        archive = second
    else:
        assert backup.main([*create_args, "--output", str(archive)]) == 0
    from backup_verification import read_verification_time
    assert read_verification_time(archive, archive.stat()) is not None
    if source_option:
        monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: pytest.fail("Запрошен ручной ввод"))
    assert backup.main(["verify", "--backup", str(archive), "--require-store-data", *options]) == 0
    monkeypatch.setattr(
        backup, "_prompt_passphrase",
        lambda confirm: pytest.fail("Запрошен ручной ввод") if source_option else PASSPHRASE,
    )
    restored = tmp_path / "restored"
    assert backup.main([
        "restore", "--backup", str(archive), "--destination", str(restored),
        "--restore-confirmed", "--require-store-data", *options,
    ]) == 0
    assert {path.name for path in restored.iterdir()} == {
        path.name for path in source.iterdir()
        if path.name not in {backup.STORE_DATA_LOCK_NAME, backup.STORE_SNAPSHOT_LOCK_NAME}
    }


def test_create_store_windows_credential_failure_does_not_publish(monkeypatch, tmp_path, capsys):
    from services import supplier_delivery_vault

    def unavailable():
        raise RuntimeError("synthetic-secret-details")

    monkeypatch.setattr(supplier_delivery_vault, "_создать_windows_credential_backend", unavailable)
    monkeypatch.setattr(backup, "getpass", lambda *_args: pytest.fail("Запущен ручной ввод"))
    source = tmp_path / "source"
    source.mkdir()
    archive = tmp_path / "store.scbkp"
    assert backup.main([
        "create-store", "--data-dir", str(source), "--output", str(archive),
        "--offline-confirmed", "--windows-credential",
    ]) == 1
    status = capsys.readouterr().out
    assert "Windows Credential Manager" in status
    assert "synthetic-secret-details" not in status
    assert not archive.exists()


def test_cli_sqlite_backup_requires_explicit_confirmation_before_prompting(monkeypatch, tmp_path):
    database_path = tmp_path / "trading.sqlite3"
    SQLiteТорговоеХранилище(database_path)
    monkeypatch.setattr(backup, "getpass", lambda *_args: pytest.fail("must not prompt"))

    assert backup.main([
        "create-sqlite", "--database", str(database_path),
        "--output", str(tmp_path / "trading.scbkp"),
    ]) == 1


def test_cli_creates_encrypted_online_sqlite_snapshot_in_russian(monkeypatch, tmp_path, capsys):
    database_path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы("steam-set", ("online-cli-unit",))
    backup_file = tmp_path / "trading.scbkp"
    answers = iter((PASSPHRASE, PASSPHRASE))
    monkeypatch.setattr(backup, "getpass", lambda *_args: next(answers))

    result = backup.main([
        "create-sqlite", "--database", str(database_path),
        "--output", str(backup_file), "--online-confirmed",
    ])

    assert result == 0
    assert "Создана зашифрованная SQLite-копия" in capsys.readouterr().out
    assert backup.verify_backup(backup_file, PASSPHRASE)["files"] == 1


def test_backup_key_bundle_is_portable_and_authenticates_recovery_phrase():
    bundle = backup.encrypt_backup_key_bundle(PASSPHRASE, RECOVERY_PASSPHRASE)

    assert PASSPHRASE.encode("utf-8") not in bundle
    assert backup.decrypt_backup_key_bundle(bundle, RECOVERY_PASSPHRASE) == PASSPHRASE
    with pytest.raises(backup.RuntimeBackupError, match="authentication failed"):
        backup.decrypt_backup_key_bundle(bundle, "wrong-recovery-passphrase-0123456789")
    with pytest.raises(backup.RuntimeBackupError):
        backup.decrypt_backup_key_bundle(bundle[:-1], RECOVERY_PASSPHRASE)
    with pytest.raises(backup.RuntimeBackupError, match="must differ"):
        backup.encrypt_backup_key_bundle(PASSPHRASE, PASSPHRASE)


def test_portable_key_cli_verifies_archive_in_isolated_process_without_credentials(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "store.json").write_text('{"synthetic":true}', encoding="utf-8")
    archive = tmp_path / "store.scbkp"
    backup.create_backup(source, archive, PASSPHRASE)

    bundle = tmp_path / "runtime-key.scbkey"
    backup._write_recovery_key_bundle(bundle, PASSPHRASE, RECOVERY_PASSPHRASE)
    project_root = Path(__file__).resolve().parents[1]
    child_script = (
        "import sys\n"
        "import runtime_backup as backup\n"
        "backup.getpass = lambda *_args: sys.stdin.readline().rstrip('\\r\\n')\n"
        "raise SystemExit(backup.main(["
        "'verify-key', '--bundle', sys.argv[1], '--backup', sys.argv[2]]))\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", child_script, str(bundle), str(archive)],
        cwd=project_root,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        input=RECOVERY_PASSPHRASE + "\n",
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Переносимая копия ключа проверена." in result.stdout
    assert PASSPHRASE not in result.stdout + result.stderr
    assert RECOVERY_PASSPHRASE not in result.stdout + result.stderr


def test_backup_key_bundle_is_not_overwritten_and_stays_outside_project(tmp_path):
    bundle_file = tmp_path / "backup-key.scbkey"

    first_size = backup._write_recovery_key_bundle(
        bundle_file, PASSPHRASE, RECOVERY_PASSPHRASE,
    )
    original = bundle_file.read_bytes()
    assert first_size == len(original)
    with pytest.raises(backup.RuntimeBackupError, match="already exists"):
        backup._write_recovery_key_bundle(
            bundle_file, "another-synthetic-backup-passphrase-0123456789",
            RECOVERY_PASSPHRASE,
        )
    assert bundle_file.read_bytes() == original

    project_bundle = Path(__file__).resolve().parents[1] / "runtime-key-test.scbkey"
    with pytest.raises(backup.RuntimeBackupError, match="outside project directory"):
        backup._write_recovery_key_bundle(
            project_bundle, PASSPHRASE, RECOVERY_PASSPHRASE,
        )
    assert not project_bundle.exists()


def test_backup_key_import_guard_serializes_independent_processes(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; sys.path.insert(0, sys.argv[1])\n"
        "from runtime_backup import RuntimeBackupError, _backup_key_import_guard\n"
        "try:\n"
        "    with _backup_key_import_guard(sys.argv[2]): pass\n"
        "except RuntimeBackupError as error:\n"
        "    print(str(error)); raise SystemExit(0)\n"
        "raise SystemExit(1)\n"
    )
    with backup._backup_key_import_guard(tmp_path):
        result = subprocess.run(
            [sys.executable, "-c", code, str(project_root), str(tmp_path)],
            capture_output=True, text=True, timeout=10,
        )

    assert result.returncode == 0
    assert "backup key import is busy" in result.stdout


def test_backup_key_bundle_cli_exports_and_restores_to_an_empty_credential_store(
    monkeypatch, tmp_path, capsys,
):
    from types import SimpleNamespace
    from services import supplier_delivery_vault

    class FakeCredentialBackend:
        def __init__(self, credentials=()):
            self.credentials = {
                ("SteamCartManager/RuntimeBackup", username): SimpleNamespace(
                    username=username, password=password,
                )
                for username, password in credentials
            }
            self.persist = None

        def get_credential(self, service, username):
            if username:
                return self.credentials.get((service, username))
            return None

        def set_password(self, service, username, password):
            self.credentials[(service, username)] = SimpleNamespace(
                username=username, password=password,
            )

    source_backend = FakeCredentialBackend((("backup", PASSPHRASE),))
    monkeypatch.setattr(supplier_delivery_vault, "_создать_windows_credential_backend", lambda: source_backend)
    answers = iter((RECOVERY_PASSPHRASE, RECOVERY_PASSPHRASE))
    monkeypatch.setattr(backup, "getpass", lambda *_args: next(answers))
    bundle_file = tmp_path / "backup-key.scbkey"

    assert backup.main(["export-key", "--output", str(bundle_file)]) == 0
    output = capsys.readouterr().out
    assert "Создана переносимая зашифрованная копия ключа" in output
    assert PASSPHRASE not in output
    assert RECOVERY_PASSPHRASE not in output
    encrypted_bundle = bundle_file.read_bytes()
    assert PASSPHRASE.encode("utf-8") not in encrypted_bundle
    assert RECOVERY_PASSPHRASE.encode("utf-8") not in encrypted_bundle

    destination_backend = FakeCredentialBackend()
    monkeypatch.setattr(supplier_delivery_vault, "_создать_windows_credential_backend", lambda: destination_backend)
    monkeypatch.setattr(backup, "getpass", lambda *_args: RECOVERY_PASSPHRASE)
    assert backup.main(["import-key", "--bundle", str(bundle_file)]) == 0
    assert destination_backend.credentials[("SteamCartManager/RuntimeBackup", "backup")].password == PASSPHRASE
    assert destination_backend.persist == "local machine"
    output = capsys.readouterr().out
    assert "Ключ резервной копии восстановлен" in output
    assert PASSPHRASE not in output
    assert RECOVERY_PASSPHRASE not in output

    # Import is idempotent on another run with the same credential.
    monkeypatch.setattr(backup, "getpass", lambda *_args: RECOVERY_PASSPHRASE)
    assert backup.main(["import-key", "--bundle", str(bundle_file)]) == 0


def test_import_backup_key_never_overwrites_a_conflicting_credential(
    monkeypatch, tmp_path, capsys,
):
    from types import SimpleNamespace
    from services import supplier_delivery_vault

    class FakeCredentialBackend:
        persist = None

        def __init__(self):
            self.credentials = {
                ("SteamCartManager/RuntimeBackup", "backup"): SimpleNamespace(
                    username="backup", password="existing-different-backup-passphrase-0123456789",
                ),
            }

        def get_credential(self, service, username):
            if username:
                return self.credentials.get((service, username))
            return None

        def set_password(self, *_args):
            pytest.fail("Existing Windows credential was overwritten")

    bundle_file = tmp_path / "backup-key.scbkey"
    bundle_file.write_bytes(backup.encrypt_backup_key_bundle(PASSPHRASE, RECOVERY_PASSPHRASE))
    backend = FakeCredentialBackend()
    monkeypatch.setattr(supplier_delivery_vault, "_создать_windows_credential_backend", lambda: backend)
    monkeypatch.setattr(backup, "getpass", lambda *_args: RECOVERY_PASSPHRASE)

    assert backup.main(["import-key", "--bundle", str(bundle_file)]) == 1
    output = capsys.readouterr().out
    assert "Windows Credential Manager" in output
    assert PASSPHRASE not in output
    assert backend.credentials[("SteamCartManager/RuntimeBackup", "backup")].password.startswith("existing-different")


def test_import_backup_key_with_wrong_recovery_phrase_does_not_access_credentials(
    monkeypatch, tmp_path, capsys,
):
    from services import supplier_delivery_vault

    bundle_file = tmp_path / "backup-key.scbkey"
    bundle_file.write_bytes(backup.encrypt_backup_key_bundle(PASSPHRASE, RECOVERY_PASSPHRASE))
    monkeypatch.setattr(backup, "getpass", lambda *_args: "wrong-recovery-passphrase-0123456789")
    monkeypatch.setattr(
        supplier_delivery_vault, "_создать_windows_credential_backend",
        lambda: pytest.fail("Credential Manager was accessed before authentication"),
    )

    assert backup.main(["import-key", "--bundle", str(bundle_file)]) == 1
    output = capsys.readouterr().out
    assert "Не удалось подтвердить подлинность архива" in output
    assert PASSPHRASE not in output


def test_verify_key_checks_archive_without_writing_credentials(monkeypatch, tmp_path, capsys):
    bundle = tmp_path / "key.scbkey"
    bundle.write_bytes(backup.encrypt_backup_key_bundle(PASSPHRASE, RECOVERY_PASSPHRASE))
    source = tmp_path / "source"
    source.mkdir()
    (source / "example.json").write_text("{}", encoding="utf-8")
    archive = tmp_path / "archive.scbkp"
    backup.create_backup(source, archive, PASSPHRASE)
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda confirm: RECOVERY_PASSPHRASE)
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: PASSPHRASE)
    monkeypatch.setattr(backup, "_store_windows_backup_passphrase", lambda *_: pytest.fail("Запись ключа запрещена"))
    args = ["verify-key", "--bundle", str(bundle), "--backup", str(archive), "--match-windows-credential"]
    assert backup.main(args) == 0
    output = capsys.readouterr().out
    assert PASSPHRASE not in output and RECOVERY_PASSPHRASE not in output
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: "different-passphrase-0123456789012345")
    assert backup.main(args) == 1
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda confirm: "wrong-recovery-passphrase-0123456789")
    assert backup.main(args) == 1
