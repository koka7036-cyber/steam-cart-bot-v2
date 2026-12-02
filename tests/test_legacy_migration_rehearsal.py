import copy
import json
import sys
import tempfile

import pytest

from services.legacy_migration_rehearsal import репетировать_миграцию


def _orders(*, status="reserved", assets=("111",), extra=None):
    record = {
        "funpay_order_number": "ABCD1234",
        "status": status,
        "reservation": {"asset_ids": list(assets)} if assets else None,
    }
    if extra:
        record.update(extra)
    return {"orders": {"ledger-key-private": record}}


def _inventory(*assets):
    return {"games": {"Game": {"Card": list(assets)}}, "total_cards": len(assets)}


def _mapping():
    return {
        "asset_to_unit": {"111": "unit-reserved-private", "222": "unit-available-private"},
        "asset_to_product": {"111": "product-steam-private", "222": "product-steam-private"},
        "order_to_product": {"ledger-key-private": "product-steam-private"},
        "order_to_quantity": {"ledger-key-private": 1},
        "status_to_core_state": {"reserved": "reserved"},
        "order_to_reservation_state": {"ledger-key-private": "reserved"},
    }


def test_репетиция_строит_и_проверяет_только_временную_sqlite(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    orders = _orders()
    inventory = _inventory("222")
    mapping = _mapping()
    original = copy.deepcopy((orders, inventory, mapping))

    report = репетировать_миграцию(orders, inventory, mapping)

    assert report.готова is True
    assert report.production_ready is False
    assert report.заказов == 1
    assert report.единиц == 2
    assert report.зарезервированных_единиц == 1
    assert report.списанных_единиц == 0
    assert report.sqlite_целостна is True
    assert report.sqlite_sha256
    assert report.препятствия == ()
    serialized = repr(report)
    for private_value in (
        "ABCD1234", "111", "222", "unit-reserved-private",
        "unit-available-private", "product-steam-private", "ledger-key-private",
    ):
        assert private_value not in serialized
    assert (orders, inventory, mapping) == original
    assert list(tmp_path.iterdir()) == []


def test_неполная_карта_блокирует_репетицию_до_создания_sqlite(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    mapping = _mapping()
    mapping["asset_to_unit"].pop("111")

    report = репетировать_миграцию(_orders(), _inventory("222"), mapping)

    assert report.готова is False
    assert report.production_ready is False
    assert "asset_to_unit_не_полная" in report.препятствия
    assert report.sqlite_sha256 is None
    assert list(tmp_path.iterdir()) == []


def test_несовпадение_количества_резерва_блокирует_репетицию():
    mapping = _mapping()
    mapping["order_to_quantity"]["ledger-key-private"] = 2

    report = репетировать_миграцию(_orders(), _inventory("222"), mapping)

    assert report.готова is False
    assert "количество_заказа_не_совпадает_с_резервом" in report.препятствия


def test_неизвестное_состояние_не_угадывается():
    mapping = _mapping()
    mapping["status_to_core_state"] = {}

    report = репетировать_миграцию(_orders(), _inventory("222"), mapping)

    assert report.готова is False
    assert "состояние_не_сопоставлено" in report.препятствия


@pytest.mark.parametrize(
    ("legacy_status", "core_state"),
    (("completed", "completed"), ("delivered", "delivered")),
)
def test_успешный_заказ_без_списанных_единиц_не_попадает_в_staging(
    monkeypatch, tmp_path, legacy_status, core_state,
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    orders = {"orders": {"ledger-key-private": {
        "funpay_order_number": "ABCD1234",
        "status": legacy_status,
        "reservation": None,
        "consumed_asset_ids": [],
    }}}
    inventory = _inventory()
    mapping = {
        "asset_to_unit": {},
        "asset_to_product": {},
        "order_to_product": {"ledger-key-private": "product-steam-private"},
        "order_to_quantity": {"ledger-key-private": 1},
        "status_to_core_state": {legacy_status: core_state},
        "order_to_reservation_state": {},
    }

    report = репетировать_миграцию(orders, inventory, mapping)

    assert report.готова is False
    assert "выданный_заказ_без_списанных_единиц" in report.препятствия
    assert report.sqlite_sha256 is None
    assert list(tmp_path.iterdir()) == []


def test_ошибка_проверки_целостности_не_возвращает_успех(monkeypatch, tmp_path):
    import services.legacy_migration_rehearsal as rehearsal

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(
        rehearsal.SQLiteТорговоеХранилище,
        "проверить_целостность",
        lambda _self: type(
            "Integrity", (), {"здорово": False, "ошибки": ("synthetic failure",)}
        )(),
    )

    report = репетировать_миграцию(_orders(), _inventory("222"), _mapping())

    assert report.готова is False
    assert report.sqlite_целостна is False
    assert "sqlite_целостность_не_подтверждена" in report.препятствия
    assert "synthetic failure" not in repr(report)
    assert list(tmp_path.iterdir()) == []


def test_cli_репетиции_читает_явную_карту_и_не_раскрывает_пути(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    private = tmp_path / "private-path-sentinel"
    private.mkdir()
    paths = {
        "orders": private / "orders.json",
        "inventory": private / "inventory.json",
        "mapping": private / "mapping.json",
    }
    data = {"orders": _orders(), "inventory": _inventory("222"), "mapping": _mapping()}
    original = {}
    for name, value in data.items():
        paths[name].write_text(json.dumps(value), encoding="utf-8")
        original[name] = paths[name].read_bytes()
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(paths["orders"]), "--inventory", str(paths["inventory"]),
        "--migration-map", str(paths["mapping"]),
    ])

    assert main() == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["репетиция_sqlite"]["готова"] is True
    assert report["репетиция_sqlite"]["production_ready"] is False
    assert report["репетиция_sqlite"]["заказов"] == 1
    assert "private-path-sentinel" not in output
    for path in paths.values():
        assert path.read_bytes() == original[next(name for name, item in paths.items() if item == path)]
