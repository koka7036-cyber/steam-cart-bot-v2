import copy
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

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
    assert report.sqlite_восстановление_проверено is True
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


def test_репетиция_блокирует_asset_unit_другого_steam_аккаунта():
    steam_id_a = "76561197960265729"
    steam_id_b = "76561197960265730"
    inventory = {**_inventory("222"), "steamid64": steam_id_a}
    mapping = _mapping()
    mapping["asset_to_unit"]["222"] = f"steam-card:v1:{steam_id_b}:222"

    report = репетировать_миграцию(_orders(), inventory, mapping)

    assert report.готова is False
    assert report.production_ready is False
    assert "steam_asset_owner_не_совпадает_с_картой" in report.препятствия


def test_репетиция_принимает_asset_unit_того_же_steam_аккаунта():
    steam_id = "76561197960265729"
    inventory = {**_inventory("222"), "steamid64": steam_id}
    mapping = _mapping()
    mapping["asset_to_unit"] = {
        "111": f"steam-card:v1:{steam_id}:111",
        "222": f"steam-card:v1:{steam_id}:222",
    }
    orders = _orders()
    orders["orders"]["ledger-key-private"]["reservation"]["steamid64"] = steam_id

    report = репетировать_миграцию(orders, inventory, mapping)

    assert report.готова is True
    assert report.production_ready is False
    assert report.препятствия == ()


def test_репетиция_не_назначает_владельца_legacy_резерву_автоматически():
    steam_id = "76561197960265729"
    inventory = {**_inventory("222"), "steamid64": steam_id}
    mapping = _mapping()
    mapping["asset_to_unit"] = {
        "111": f"steam-card:v1:{steam_id}:111",
        "222": f"steam-card:v1:{steam_id}:222",
    }

    report = репетировать_миграцию(_orders(), inventory, mapping)

    assert report.готова is False
    assert "steam_owner_legacy_reservation_не_подтверждён" in report.препятствия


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


def test_ошибка_восстановления_резервной_копии_блокирует_staging(monkeypatch, tmp_path):
    import services.legacy_migration_rehearsal as rehearsal

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(rehearsal, "_проверить_восстановление", lambda *args: False)

    report = репетировать_миграцию(_orders(), _inventory("222"), _mapping())

    assert report.готова is False
    assert report.sqlite_целостна is True
    assert report.sqlite_восстановление_проверено is False
    assert "sqlite_восстановление_не_подтверждено" in report.препятствия
    assert report.production_ready is False
    assert list(tmp_path.iterdir()) == []


def test_восстановление_сверяет_содержимое_а_не_только_целостность(tmp_path, monkeypatch):
    import services.legacy_migration_rehearsal as rehearsal
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    настоящий_connect = rehearsal.sqlite3.connect
    source_path = tmp_path / "source.sqlite3"
    restored_path = tmp_path / "restored.sqlite3"
    store = SQLiteТорговоеХранилище(source_path)
    store.добавить_единицы("product", ("available-unit",))

    class ПодменаИсточник:
        def __init__(self, connection, source_path):
            self._connection = connection
            self._source_path = source_path

        def backup(self, destination, *args, **kwargs):
            результат = self._connection.backup(destination, *args, **kwargs)
            with настоящий_connect(self._source_path) as source:
                source.execute("DELETE FROM inventory_units WHERE state = 'available'")
            return результат

        def __getattr__(self, name):
            return getattr(self._connection, name)

    def connect(database, *args, **kwargs):
        connection = настоящий_connect(database, *args, **kwargs)
        if os.fspath(database) == os.fspath(source_path):
            return ПодменаИсточник(connection, source_path)
        return connection

    monkeypatch.setattr(rehearsal.sqlite3, "connect", connect)

    assert rehearsal._проверить_восстановление(source_path, restored_path) is False
    with настоящий_connect(restored_path) as restored:
        assert restored.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert restored.execute("SELECT COUNT(*) FROM inventory_units").fetchone() == (1,)
    with настоящий_connect(source_path) as source:
        assert source.execute("SELECT COUNT(*) FROM inventory_units").fetchone() == (0,)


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


def test_явное_сохранение_публикует_проверенную_staging_sqlite(tmp_path):
    destination = tmp_path / "approved-staging.sqlite3"
    orders = _orders()
    inventory = _inventory("222")
    mapping = _mapping()
    original = copy.deepcopy((orders, inventory, mapping))

    report = репетировать_миграцию(
        orders, inventory, mapping,
        staging_output=destination,
        staging_confirmed=True,
    )

    assert report.готова is True
    assert report.production_ready is False
    assert report.sqlite_sha256
    assert report.sqlite_восстановление_проверено is True
    assert destination.is_file()
    assert len(report.sqlite_sha256) == 64
    with sqlite3.connect(destination) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM inventory_units").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM reservation_units").fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM inventory_units WHERE state = 'reserved'"
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM inventory_units WHERE state = 'available'"
        ).fetchone()[0] == 1
    assert (orders, inventory, mapping) == original


def test_staging_экспорт_требует_явного_подтверждения(tmp_path):
    destination = tmp_path / "must-not-exist.sqlite3"

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(), staging_output=destination,
    )

    assert report.готова is False
    assert report.sqlite_sha256 is None
    assert destination.exists() is False


def test_staging_экспорт_не_перезаписывает_существующий_файл(tmp_path):
    destination = tmp_path / "keep-me.sqlite3"
    destination.write_bytes(b"existing-user-file")

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(),
        staging_output=destination, staging_confirmed=True,
    )

    assert report.готова is False
    assert destination.read_bytes() == b"existing-user-file"


def test_staging_экспорт_не_перезаписывает_файл_созданный_во_время_публикации(
    tmp_path, monkeypatch,
):
    import services.legacy_migration_rehearsal as rehearsal

    destination = tmp_path / "racing.sqlite3"
    real_link = os.link

    def create_competing_file(source, target):
        destination.write_bytes(b"concurrent-user-file")
        return real_link(source, target)

    monkeypatch.setattr(rehearsal.os, "link", create_competing_file)

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(),
        staging_output=destination, staging_confirmed=True,
    )

    assert report.готова is False
    assert destination.read_bytes() == b"concurrent-user-file"


@pytest.mark.parametrize("output_kind", ("relative", "bad-extension"))
def test_staging_экспорт_отклоняет_небезопасный_путь(tmp_path, output_kind):
    destination = (
        Path("codex-test-relative-staging.sqlite3")
        if output_kind == "relative"
        else tmp_path / "staging.db"
    )

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(),
        staging_output=destination,
        staging_confirmed=True,
    )

    assert report.готова is False
    assert "staging_назначение_небезопасно" in report.препятствия
    assert destination.exists() is False


def test_staging_экспорт_отклоняет_путь_через_symlink(tmp_path):
    real_directory = tmp_path / "real"
    real_directory.mkdir()
    linked_directory = tmp_path / "linked"
    try:
        os.symlink(real_directory, linked_directory, target_is_directory=True)
    except OSError:
        pytest.skip("Создание symlink недоступно в этой среде Windows")
    destination = linked_directory / "staging.sqlite3"

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(),
        staging_output=destination,
        staging_confirmed=True,
    )

    assert report.готова is False
    assert "staging_назначение_небезопасно" in report.препятствия
    assert (real_directory / "staging.sqlite3").exists() is False


def test_staging_экспорт_отклоняет_осиротевший_sqlite_sidecar(tmp_path):
    destination = tmp_path / "staging.sqlite3"
    sidecar = Path(str(destination) + "-wal")
    sidecar.write_bytes(b"orphaned-wal")

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(),
        staging_output=destination,
        staging_confirmed=True,
    )

    assert report.готова is False
    assert "staging_назначение_небезопасно" in report.препятствия
    assert destination.exists() is False
    assert sidecar.read_bytes() == b"orphaned-wal"


def test_staging_экспорт_не_создаёт_файл_при_ошибке_публикации(tmp_path, monkeypatch):
    import services.legacy_migration_rehearsal as rehearsal

    destination = tmp_path / "failed-publication.sqlite3"
    monkeypatch.setattr(rehearsal.os, "link", lambda *_args: (_ for _ in ()).throw(OSError()))

    report = репетировать_миграцию(
        _orders(), _inventory("222"), _mapping(),
        staging_output=destination,
        staging_confirmed=True,
    )

    assert report.готова is False
    assert "staging_не_опубликован" in report.препятствия
    assert destination.exists() is False


def _write_cli_inputs(directory):
    directory.mkdir()
    paths = {
        "orders": directory / "orders.json",
        "inventory": directory / "inventory.json",
        "mapping": directory / "mapping.json",
    }
    values = {
        "orders": _orders(),
        "inventory": _inventory("222"),
        "mapping": _mapping(),
    }
    for role, path in paths.items():
        path.write_text(json.dumps(values[role]), encoding="utf-8")
    return paths


def test_cli_явно_публикует_staging_базу_без_раскрытия_пути(
    tmp_path, monkeypatch, capsys,
):
    from scripts.audit_legacy_migration import main

    private = tmp_path / "private-staging-path"
    paths = _write_cli_inputs(private)
    output = private / "verified-staging.sqlite3"
    original = {role: path.read_bytes() for role, path in paths.items()}
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(paths["orders"]),
        "--inventory", str(paths["inventory"]),
        "--migration-map", str(paths["mapping"]),
        "--staging-output", str(output), "--staging-confirmed",
    ])

    assert main() == 0

    rendered = capsys.readouterr().out
    result = json.loads(rendered)["репетиция_sqlite"]
    assert result["готова"] is True
    assert result["production_ready"] is False
    assert output.is_file()
    assert str(output) not in rendered
    assert {role: path.read_bytes() for role, path in paths.items()} == original


def test_cli_отклоняет_экспорт_без_confirmation_до_чтения_источников(
    tmp_path, monkeypatch, capsys,
):
    from scripts.audit_legacy_migration import main

    paths = _write_cli_inputs(tmp_path / "input")
    output = tmp_path / "not-created.sqlite3"
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(paths["orders"]),
        "--inventory", str(paths["inventory"]),
        "--migration-map", str(paths["mapping"]),
        "--staging-output", str(output),
    ])

    assert main() == 2
    assert "--staging-confirmed" in capsys.readouterr().err
    assert output.exists() is False


def test_cli_требует_migration_map_для_staging_экспорта(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    paths = _write_cli_inputs(tmp_path / "input")
    output = tmp_path / "not-created.sqlite3"
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(paths["orders"]),
        "--inventory", str(paths["inventory"]),
        "--staging-output", str(output), "--staging-confirmed",
    ])

    assert main() == 2
    assert "--migration-map" in capsys.readouterr().err
    assert output.exists() is False


def test_cli_не_разрешает_совпадение_staging_output_с_источником(
    tmp_path, monkeypatch, capsys,
):
    from scripts.audit_legacy_migration import main

    paths = _write_cli_inputs(tmp_path / "input")
    original = paths["orders"].read_bytes()
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(paths["orders"]),
        "--inventory", str(paths["inventory"]),
        "--migration-map", str(paths["mapping"]),
        "--staging-output", str(paths["orders"]), "--staging-confirmed",
    ])

    assert main() == 2
    assert "не может совпадать" in capsys.readouterr().err
    assert paths["orders"].read_bytes() == original
