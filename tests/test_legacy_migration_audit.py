"""Повторяемая безопасная проверка legacy файлов перед миграцией."""
from __future__ import annotations
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import pytest
from services.legacy_migration_audit import (
    проверить_playerok_структуру,
    проверить_структуры,
    сверить_со_sqlite_snapshot,
    сверить_склад_со_sqlite_snapshot,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа

def _заказы(*, состояние="completed", резерв=None, **поля):
    запись = {"status": состояние, **поля}
    if резерв is not None:
        запись["reservation"] = резерв
    return {"orders": {"order-secret-123": запись}}

def _инвентарь(*идентификаторы):
    return {
        "games": {"Игра покупателя": {"Карточка": list(идентификаторы)}},
        "total_cards": len(идентификаторы),
    }

def test_чистая_структура_возвращает_агрегаты_но_не_разрешает_импорт():
    отчет = проверить_структуры(
        _заказы(состояние="reserved", резерв={"asset_ids": ["12345"]}),
        _инвентарь("12345", "67890"),
    )

    assert отчет.всего_заказов == 1
    assert отчет.активных_заказов == 1
    assert отчет.заказов_с_резервом == 1
    assert отчет.единиц_инвентаря == 2
    assert set(отчет.препятствия) == {
        "зарезервированная_единица_доступна_в_cache",
        "идентичность_заказа_и_товара_не_подтверждена",
        "источник_ledger_не_подтверждён",
        "live_steam_inventory_не_сверен",
        "импорт_в_sqlite_не_реализован",
    }
    assert отчет.готово_к_импорту is False
    assert отчет.режим == "только_проверка"

def test_sqlite_snapshot_read_only_сверяет_funpay_ids_резервы_и_не_меняет_базу(tmp_path):
    import sqlite3

    path = tmp_path / "snapshot.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE orders(platform TEXT, order_id TEXT, PRIMARY KEY(platform, order_id));
        CREATE TABLE reservations(order_platform TEXT, order_id TEXT, quantity INTEGER);
        CREATE TABLE inventory_units(unit_id TEXT PRIMARY KEY);
        INSERT INTO orders VALUES ('FunPay', 'fp-1');
        INSERT INTO reservations VALUES ('FunPay', 'fp-1', 2);
        INSERT INTO inventory_units VALUES ('unit-private');
    """)
    connection.commit()
    before = path.read_bytes()
    legacy = {"orders": {"fp-1": {
        "status": "reserved", "reservation": {"asset_ids": ["123", "456"]},
    }}}

    report = сверить_со_sqlite_snapshot(legacy, path)

    assert report.проверено is True
    assert report.совпало_заказов == 1
    assert report.совпало_резервов == 1
    assert report.единиц_sqlite == 1
    assert "соответствие_asset_id_и_sqlite_unit_id_не_задано" in report.препятствия
    assert path.read_bytes() == before
    assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
    connection.close()

def test_sqlite_snapshot_reports_identity_mismatches_without_exposing_ids(tmp_path):
    import sqlite3

    path = tmp_path / "snapshot.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE orders(platform TEXT, order_id TEXT);
        CREATE TABLE reservations(reservation_id TEXT, order_platform TEXT, order_id TEXT, quantity INTEGER);
        CREATE TABLE inventory_units(unit_id TEXT, state TEXT);
        INSERT INTO orders VALUES ('FunPay', 'other-private-order');
    """)
    connection.commit()
    connection.close()

    report = сверить_со_sqlite_snapshot({"orders": {"secret-order": {
        "reservation": {"asset_ids": ["123"]},
    }}}, path)
    rendered = json.dumps(asdict(report), ensure_ascii=False)

    assert report.проверено is True
    assert report.отсутствует_в_sqlite == 1
    assert report.лишних_в_sqlite == 1
    assert report.расхождений_резервов == 1
    assert "secret-order" not in rendered
    assert "other-private-order" not in rendered

def test_sqlite_snapshot_rejects_wal_database_and_invalid_file(tmp_path):
    path = tmp_path / "snapshot.sqlite3"
    path.write_bytes(b"not a database")
    (tmp_path / "snapshot.sqlite3-wal").write_bytes(b"")

    report = сверить_со_sqlite_snapshot({"orders": {}}, path)

    assert report.проверено is False
    assert report.препятствия == ("sqlite_snapshot_сопровождается_wal_или_shm",)

def test_sqlite_inventory_mapping_compares_asset_identity_and_reservation_membership(tmp_path):
    import sqlite3
    from services.legacy_migration_audit import сверить_склад_со_sqlite_snapshot

    path = tmp_path / "snapshot.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE orders(order_id TEXT, platform TEXT);
        CREATE TABLE inventory_units(unit_id TEXT PRIMARY KEY, state TEXT, reservation_id TEXT, order_platform TEXT, order_id TEXT);
        CREATE TABLE reservations(reservation_id TEXT PRIMARY KEY, order_platform TEXT, order_id TEXT, quantity INTEGER);
        CREATE TABLE reservation_units(reservation_id TEXT, unit_id TEXT);
        INSERT INTO inventory_units VALUES ('opaque-free', 'available', NULL, NULL, NULL);
        INSERT INTO inventory_units VALUES ('opaque-held', 'reserved', 'r1', 'FunPay', 'fp-1');
        INSERT INTO orders VALUES ('fp-1', 'FunPay');
        INSERT INTO reservations VALUES ('r1', 'FunPay', 'fp-1', 1);
        INSERT INTO reservation_units VALUES ('r1', 'opaque-held');
    """)
    connection.commit()
    connection.close()
    orders = {"orders": {"fp-1": {
        "status": "reserved", "reservation": {"asset_ids": ["202"]},
    }}}
    inventory = _инвентарь("101")
    mapping = {"asset_to_unit": {"101": "opaque-free", "202": "opaque-held"}}

    report = сверить_склад_со_sqlite_snapshot(orders, inventory, mapping, path)

    assert report.проверено is True
    assert report.сопоставлено_активов == 2
    assert report.совпало_резервов_по_единицам == 1
    assert report.расхождений_склада == 0
    assert set(report.препятствия) == {
        "товарная_идентичность_не_подтверждена",
        "sqlite_snapshot_не_подтверждён_как_источник_истины",
    }

def test_sqlite_inventory_mapping_reports_missing_duplicate_and_wrong_units(tmp_path):
    import sqlite3
    from services.legacy_migration_audit import сверить_склад_со_sqlite_snapshot

    path = tmp_path / "snapshot.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE orders(order_id TEXT, platform TEXT);
        CREATE TABLE inventory_units(unit_id TEXT PRIMARY KEY, state TEXT, reservation_id TEXT, order_platform TEXT, order_id TEXT);
        CREATE TABLE reservations(reservation_id TEXT PRIMARY KEY, order_platform TEXT, order_id TEXT, quantity INTEGER);
        CREATE TABLE reservation_units(reservation_id TEXT, unit_id TEXT);
        INSERT INTO inventory_units VALUES ('opaque-free', 'reserved', 'r1', 'FunPay', 'fp-1');
        INSERT INTO inventory_units VALUES ('opaque-held', 'reserved', 'r1', 'FunPay', 'fp-1');
        INSERT INTO orders VALUES ('fp-1', 'FunPay');
        INSERT INTO reservations VALUES ('r1', 'FunPay', 'fp-1', 1);
        INSERT INTO reservation_units VALUES ('r1', 'opaque-held');
    """)
    connection.commit()
    connection.close()
    orders = {"orders": {"fp-1": {
        "status": "reserved", "reservation": {"asset_ids": ["202"]},
    }}}
    inventory = _инвентарь("101", "303")
    mapping = {"asset_to_unit": {"101": "opaque-free", "202": "opaque-free", "404": "opaque-held"}}

    report = сверить_склад_со_sqlite_snapshot(orders, inventory, mapping, path)

    assert report.проверено is True
    assert report.расхождений_склада >= 3
    assert "mapping_asset_unit_не_является_взаимно_однозначным" in report.препятствия
    assert "legacy_asset_id_без_mapping" in report.препятствия
    assert "mapping_содержит_лишний_asset_id" in report.препятствия
    assert "состав_резерва_по_unit_id_расходится" in report.препятствия
    serialized = json.dumps(asdict(report), ensure_ascii=False)
    assert all(value not in serialized for value in (
        "101", "202", "303", "404", "opaque-free", "opaque-held", "fp-1",
    ))

def test_sqlite_inventory_mapping_rejects_empty_legacy_reservation(tmp_path):
    import sqlite3
    from services.legacy_migration_audit import сверить_склад_со_sqlite_snapshot

    path = tmp_path / "snapshot.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE orders(order_id TEXT, platform TEXT);
        CREATE TABLE inventory_units(unit_id TEXT, state TEXT, reservation_id TEXT, order_platform TEXT, order_id TEXT);
        CREATE TABLE reservations(reservation_id TEXT, order_platform TEXT, order_id TEXT, quantity INTEGER);
        CREATE TABLE reservation_units(reservation_id TEXT, unit_id TEXT);
    """)
    connection.commit()
    connection.close()

    report = сверить_склад_со_sqlite_snapshot(
        {"orders": {"empty-reservation": {"reservation": {"asset_ids": []}}}},
        _инвентарь(), {"asset_to_unit": {}}, path,
    )

    assert report.расхождений_склада > 0
    assert report.препятствия

def test_неизвестное_состояние_заказа_закрывает_проверку():
    отчет = проверить_структуры(
        {"orders": {
            "one": {"status": "completed"},
            "two": {"status": "delivery_uncertain"},
            "three": {"status": "BUYER_PRIVATE_STATUS_SENTINEL"},
        }},
        _инвентарь("12345"),
    )

    assert "неизвестное_состояние_заказа" in отчет.препятствия
    assert dict(отчет.состояния_заказов) == {"completed": 1, "delivery_uncertain": 1}
    assert отчет.заказов_с_неизвестным_состоянием == 1
    assert "BUYER_PRIVATE_STATUS_SENTINEL" not in json.dumps(asdict(отчет))

@pytest.mark.parametrize(("инвентарь", "ожидаемое_препятствие"), [
    (_инвентарь("12345", "12345"), "дубликат_asset_id"),
    (_инвентарь("asset-secret"), "некорректный_asset_id"),
    ({"games": []}, "неподдерживаемая_структура_инвентаря"),
])
def test_повреждение_инвентаря_закрывает_проверку(инвентарь, ожидаемое_препятствие):
    отчет = проверить_структуры({"orders": {}}, инвентарь)

    assert not отчет.готово_к_импорту
    assert ожидаемое_препятствие in отчет.препятствия

def test_несовпадение_счётчика_инвентаря_закрывает_проверку():
    инвентарь = {"games": {"Game": {"Card": ["12345"]}}, "total_cards": 2}

    отчет = проверить_структуры({"orders": {}}, инвентарь)

    assert "счётчик_инвентаря_не_совпадает" in отчет.препятствия

def test_корректный_пустой_снимок_не_создаёт_структурных_ошибок():
    отчет = проверить_структуры({"orders": {}}, _инвентарь())

    assert set(отчет.препятствия) == {
        "источник_ledger_не_подтверждён",
        "live_steam_inventory_не_сверен",
        "импорт_в_sqlite_не_реализован",
    }

def test_отсутствие_зарезервированной_карты_в_доступном_cache_ожидаемо():
    заказы = _заказы(состояние="reserved", резерв={"asset_ids": ["12345"]})

    отчет = проверить_структуры(заказы, _инвентарь("67890"))

    assert "зарезервированная_единица_доступна_в_cache" not in отчет.препятствия

def test_зарезервированная_карта_в_доступном_cache_закрывает_сверку():
    заказы = _заказы(состояние="reserved", резерв={"asset_ids": ["12345"]})

    отчет = проверить_структуры(заказы, _инвентарь("12345"))

    assert "зарезервированная_единица_доступна_в_cache" in отчет.препятствия

def test_отчёт_явно_фиксирует_что_live_источники_не_подтверждены():
    отчет = проверить_структуры({"orders": {}}, _инвентарь())

    assert "источник_ledger_не_подтверждён" in отчет.препятствия
    assert "live_steam_inventory_не_сверен" in отчет.препятствия

def test_двойной_резерв_одного_asset_id_закрывает_проверку():
    заказы = {"orders": {
        "first-secret": {"status": "reserved", "reservation": {"asset_ids": ["12345"]}},
        "second-secret": {"status": "delivery_uncertain", "reservation": {"asset_ids": ["12345"]}},
    }}

    отчет = проверить_структуры(заказы, _инвентарь("12345"))

    assert "конфликт_резервов_или_списаний" in отчет.препятствия

def test_резерв_и_tombstone_одного_asset_id_закрывают_проверку():
    заказы = {"orders": {
        "first": {"status": "reserved", "reservation": {"asset_ids": ["12345"]}},
        "second": {"status": "completed", "consumed_asset_ids": ["12345"]},
    }}

    отчет = проверить_структуры(заказы, _инвентарь())

    assert "конфликт_резервов_или_списаний" in отчет.препятствия

def test_списанные_единицы_проверяются_на_пересечение_и_формат():
    заказы = _заказы(consumed_asset_ids=["12345", "invalid-private-asset"])

    отчет = проверить_структуры(заказы, _инвентарь("12345"))

    assert "некорректный_asset_id" in отчет.препятствия
    assert "списанная_единица_присутствует_в_инвентаре" in отчет.препятствия

def test_повтор_tombstone_в_общем_списке_и_заказе_допустим():
    заказы = {"orders": {
        "first": {"status": "completed", "consumed_asset_ids": ["12345"]},
    }, "consumed_asset_ids": ["12345"]}

    отчет = проверить_структуры(заказы, _инвентарь())

    assert "конфликт_резервов_или_списаний" not in отчет.препятствия

def test_две_записи_заказов_не_могут_списать_одну_единицу():
    заказы = {"orders": {
        "first": {"status": "completed", "consumed_asset_ids": ["12345"]},
        "second": {"status": "completed", "consumed_asset_ids": ["12345"]},
    }, "consumed_asset_ids": ["12345"]}

    отчет = проверить_структуры(заказы, _инвентарь())

    assert "конфликт_резервов_или_списаний" in отчет.препятствия

def test_неизвестный_статус_не_прячет_его_резерв_и_tombstone():
    заказы = {"orders": {
        "unknown": {
            "status": "unexpected", "consumed_asset_ids": ["12345"],
            "reservation": {"asset_ids": ["67890"]},
        },
        "completed": {"status": "completed", "consumed_asset_ids": ["12345"]},
    }}

    отчет = проверить_структуры(заказы, _инвентарь("67890"))

    assert "неизвестное_состояние_заказа" in отчет.препятствия
    assert "конфликт_резервов_или_списаний" in отчет.препятствия
    assert "зарезервированная_единица_доступна_в_cache" in отчет.препятствия

def test_активный_заказ_без_резерва_закрывает_проверку():
    отчет = проверить_структуры(_заказы(состояние="delivery_uncertain"), _инвентарь("12345"))

    assert "активный_заказ_без_резерва" in отчет.препятствия

def test_неверный_тип_причины_ручной_проверки_не_роняет_отчёт():
    заказы = _заказы(состояние="review", manual_review_reason=["private"])

    отчет = проверить_структуры(заказы, _инвентарь())

    assert "некорректная_причина_ручной_проверки" in отчет.препятствия
    assert "активный_заказ_без_резерва" not in отчет.препятствия

def test_review_изза_нехватки_товара_может_быть_без_резерва():
    отчет = проверить_структуры(
        _заказы(состояние="review", manual_review_reason="inventory_unavailable"), _инвентарь()
    )

    assert "активный_заказ_без_резерва" not in отчет.препятствия

@pytest.mark.parametrize("причина", ["wrong_recipient", "recipient_unverified"])
def test_review_изза_непроверенного_получателя_требует_резерв(причина):
    отчет = проверить_структуры(
        _заказы(состояние="review", manual_review_reason=причина), _инвентарь()
    )

    assert "активный_заказ_без_резерва" in отчет.препятствия

def test_отчет_не_содержит_идентификаторы_или_текст_покупателя():
    секретный_текст = "BUYER_SENTINEL_PRIVATE_TEXT"
    отчет = проверить_структуры(
        _заказы(состояние="review", резерв={"asset_ids": ["9876543210123"]}, buyer=секретный_текст),
        _инвентарь("9876543210123"),
    )
    сериализовано = json.dumps(asdict(отчет), ensure_ascii=False)

    assert "order-secret" not in сериализовано
    assert "9876543210123" not in сериализовано
    assert секретный_текст not in сериализовано

def test_отсутствующая_обертка_orders_не_трактуется_как_пустой_ledger():
    отчет = проверить_структуры({"order-secret": {"status": "completed"}}, _инвентарь())

    assert "неподдерживаемая_структура_ledger" in отчет.препятствия

def test_cli_выводит_агрегаты_и_контрольные_суммы_не_меняя_источники(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    закрытая_папка = tmp_path / "private-path-sentinel"
    закрытая_папка.mkdir()
    путь_заказов = закрытая_папка / "orders.json"
    путь_инвентаря = закрытая_папка / "inventory.json"
    байты_заказов = json.dumps(_заказы(состояние="completed"), ensure_ascii=False).encode()
    байты_инвентаря = json.dumps(_инвентарь("12345"), ensure_ascii=False).encode()
    путь_заказов.write_bytes(байты_заказов)
    путь_инвентаря.write_bytes(байты_инвентаря)
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(путь_заказов),
        "--inventory", str(путь_инвентаря),
    ])

    код = main()
    вывод = capsys.readouterr().out
    отчет = json.loads(вывод)

    assert код == 0
    assert отчет["готово_к_импорту"] is False
    assert отчет["источники"]["orders"]["sha256"] == hashlib.sha256(байты_заказов).hexdigest()
    assert отчет["источники"]["orders"]["байтов"] == len(байты_заказов)
    assert "private-path-sentinel" not in вывод
    assert путь_заказов.read_bytes() == байты_заказов
    assert путь_инвентаря.read_bytes() == байты_инвентаря

def _playerok_ledger():
    return {
        "orders": {
            "deal-private": {
                "deal_id": "deal-private", "platform_status": "paid",
                "fulfillment_status": "awaiting_trade_url", "item_id": "listing-1",
                "item_name": "Товар", "chat_id": "private-chat", "sets": 1,
                "trade_url_received": False, "created_at": 10, "updated_at": 11,
            },
        },
        "core_outbox": [{"deal_id": "deal-private", "event_type": "ITEM_PAID", "status": "paid"}],
    }

def test_playerok_preflight_проверяет_агрегаты_и_не_разрешает_import():
    отчет = проверить_playerok_структуру(_playerok_ledger())

    assert отчет.всего_заказов == 1
    assert отчет.ожидающих_receipt == 1
    assert отчет.готово_к_импорту is False
    assert "импорт_в_sqlite_не_реализован" in отчет.препятствия

def test_playerok_preflight_блокирует_outbox_без_соответствующей_сделки():
    ledger = _playerok_ledger()
    ledger["core_outbox"][0]["deal_id"] = "orphan-deal"

    отчет = проверить_playerok_структуру(ledger)

    assert "playerok_outbox_без_сделки" in отчет.препятствия
    assert отчет.готово_к_импорту is False

def test_playerok_preflight_fail_closed_на_unknown_и_приватных_полях():
    ledger = _playerok_ledger()
    ledger["orders"]["deal-private"]["platform_status"] = "UNEXPECTED_PRIVATE_STATUS"
    ledger["orders"]["deal-private"]["buyer_note"] = "BUYER_PRIVATE_SENTINEL"

    отчет = проверить_playerok_структуру(ledger)
    сериализовано = json.dumps(asdict(отчет), ensure_ascii=False)

    assert отчет.готово_к_импорту is False
    assert "playerok_ledger_требует_нормализации" in отчет.препятствия
    assert "BUYER_PRIVATE_SENTINEL" not in сериализовано
    assert "deal-private" not in сериализовано

def test_cli_опционально_проверяет_playerok_ledger_и_hash_исходных_байтов(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    orders = tmp_path / "orders.json"
    inventory = tmp_path / "inventory.json"
    playerok = tmp_path / "playerok-orders.json"
    orders.write_text(json.dumps({"orders": {}}, ensure_ascii=False), encoding="utf-8")
    inventory.write_text(json.dumps(_инвентарь(), ensure_ascii=False), encoding="utf-8")
    playerok_bytes = json.dumps(_playerok_ledger(), ensure_ascii=False).encode()
    playerok.write_bytes(playerok_bytes)
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(orders), "--inventory", str(inventory),
        "--playerok-orders", str(playerok),
    ])

    assert main() == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["playerok"]["всего_заказов"] == 1
    assert report["источники"]["playerok_orders"]["sha256"] == hashlib.sha256(playerok_bytes).hexdigest()
    assert "deal-private" not in output
    assert playerok.read_bytes() == playerok_bytes

def test_cli_не_считает_пустой_playerok_путь_как_отсутствующий(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    orders = tmp_path / "orders.json"
    inventory = tmp_path / "inventory.json"
    orders.write_text(json.dumps({"orders": {}}), encoding="utf-8")
    inventory.write_text(json.dumps(_инвентарь()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(orders), "--inventory", str(inventory),
        "--playerok-orders", "",
    ])

    assert main() == 2
    output = capsys.readouterr()
    assert "ошибка" in json.loads(output.err)

def test_cli_добавляет_read_only_sqlite_snapshot_сверку(tmp_path, monkeypatch, capsys):
    import sqlite3
    from scripts.audit_legacy_migration import main

    orders = tmp_path / "orders.json"
    inventory = tmp_path / "inventory.json"
    snapshot = tmp_path / "snapshot.sqlite3"
    asset_map = tmp_path / "asset-unit-map.json"
    orders.write_text(json.dumps({"orders": {"fp-order": {"status": "completed"}}}), encoding="utf-8")
    inventory.write_text(json.dumps(_инвентарь()), encoding="utf-8")
    connection = sqlite3.connect(snapshot)
    connection.executescript("""
        CREATE TABLE orders(platform TEXT, order_id TEXT);
        CREATE TABLE reservations(reservation_id TEXT, order_platform TEXT, order_id TEXT, quantity INTEGER);
        CREATE TABLE inventory_units(unit_id TEXT, state TEXT, reservation_id TEXT, order_platform TEXT, order_id TEXT);
        CREATE TABLE reservation_units(reservation_id TEXT, unit_id TEXT);
        INSERT INTO orders VALUES ('FunPay', 'fp-order');
    """)
    connection.commit()
    connection.close()
    asset_map.write_text(json.dumps({"asset_to_unit": {}}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(orders), "--inventory", str(inventory),
        "--sqlite-snapshot", str(snapshot), "--asset-unit-map", str(asset_map),
    ])

    assert main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["sqlite_snapshot"]["проверено"] is True
    assert report["sqlite_snapshot"]["совпало_заказов"] == 1
    assert report["сверка_склада"]["проверено"] is True, report["сверка_склада"]
    assert report["сверка_склада"]["расхождений_склада"] == 0
    assert report["готово_к_импорту"] is False

def test_cli_rejects_asset_mapping_without_explicit_sqlite_snapshot(monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", "ignored.json", "--inventory", "ignored.json",
        "--asset-unit-map", "mapping.json",
    ])

    assert main() == 2
    error = json.loads(capsys.readouterr().err)
    assert "--asset-unit-map" in error["ошибка"]

def test_synthetic_backup_restore_сохраняет_источники_для_preflight(tmp_path, monkeypatch, capsys):
    import runtime_backup
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    source = tmp_path / "synthetic-source"
    source.mkdir()
    source_files = {
        "funpay_orders.json": json.dumps(_заказы(), ensure_ascii=False).encode(),
        "inventory_cache.json": json.dumps(_инвентарь("12345"), ensure_ascii=False).encode(),
        "playerok_orders.json": json.dumps(_playerok_ledger(), ensure_ascii=False).encode(),
    }
    for name, content in source_files.items():
        (source / name).write_bytes(content)
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    backup_file = tmp_path / "synthetic.scbkp"
    restored = tmp_path / "restored"
    passphrase = "synthetic-migration-backup-passphrase-012345"

    runtime_backup.create_backup(source, backup_file, passphrase)
    assert runtime_backup.verify_backup(backup_file, passphrase)["files"] == 4
    runtime_backup.restore_backup(backup_file, restored, passphrase)
    recovered_store = SQLiteТорговоеХранилище(restored / "trading_core.sqlite3")
    assert recovered_store.проверить_целостность().здорово is True

    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(restored / "funpay_orders.json"),
        "--inventory", str(restored / "inventory_cache.json"), "--playerok-orders",
        str(restored / "playerok_orders.json"),
    ])
    from scripts.audit_legacy_migration import main
    assert main() == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["готово_к_импорту"] is False
    assert report["playerok"]["всего_заказов"] == 1
    assert "restored" not in output
    assert report["источники"]["orders"]["sha256"] == hashlib.sha256(
        source_files["funpay_orders.json"]
    ).hexdigest()
    assert report["источники"]["inventory"]["sha256"] == hashlib.sha256(
        source_files["inventory_cache.json"]
    ).hexdigest()
    assert report["источники"]["playerok_orders"]["sha256"] == hashlib.sha256(
        source_files["playerok_orders.json"]
    ).hexdigest()
    for name, content in source_files.items():
        assert (source / name).read_bytes() == content
        assert (restored / name).read_bytes() == content

def test_cli_скрывает_содержимое_ошибочного_json(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    путь_заказов = tmp_path / "orders.json"
    путь_инвентаря = tmp_path / "inventory.json"
    путь_заказов.write_text('{"sentinel-private-buyer":', encoding="utf-8")
    путь_инвентаря.write_text(json.dumps(_инвентарь("12345")), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(путь_заказов),
        "--inventory", str(путь_инвентаря),
    ])

    код = main()
    вывод = capsys.readouterr()

    assert код == 2
    assert "sentinel-private-buyer" not in вывод.out + вывод.err
    assert str(tmp_path) not in вывод.out + вывод.err

def test_cli_отклоняет_символическую_ссылку(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    оригинал = tmp_path / "orders-real.json"
    ссылка = tmp_path / "orders-link.json"
    путь_инвентаря = tmp_path / "inventory.json"
    оригинал.write_text(json.dumps(_заказы()), encoding="utf-8")
    путь_инвентаря.write_text(json.dumps(_инвентарь()), encoding="utf-8")
    try:
        ссылка.symlink_to(оригинал)
    except (OSError, NotImplementedError):
        pytest.skip("Создание symlink недоступно в текущей Windows-среде")
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(ссылка),
        "--inventory", str(путь_инвентаря),
    ])

    assert main() == 2
    вывод = capsys.readouterr()
    assert str(tmp_path) not in вывод.out + вывод.err

def test_читатель_отклоняет_повторные_ключи_json_не_раскрывая_их(tmp_path):
    from services.legacy_migration_audit import (
        ОшибкаИсточникаМиграции,
        прочитать_json_источник,
    )

    путь = tmp_path / "orders.json"
    путь.write_text('{"orders":{},"orders":{"private-order-id":{}}}', encoding="utf-8")

    with pytest.raises(ОшибкаИсточникаМиграции) as ошибка:
        прочитать_json_источник(путь, "orders")

    assert "private-order-id" not in str(ошибка.value)

def test_читатель_отклоняет_источник_выше_лимита(tmp_path, monkeypatch):
    from services import legacy_migration_audit

    путь = tmp_path / "orders.json"
    путь.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(legacy_migration_audit, "МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА", 1)

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")

def test_читатель_отклоняет_изменение_источника_во_время_чтения(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    from services import legacy_migration_audit

    путь = tmp_path / "orders.json"
    путь.write_text(json.dumps(_заказы()), encoding="utf-8")
    исходный_fstat = os.fstat
    вызовы = 0

    def меняющийся_fstat(дескриптор):
        nonlocal вызовы
        вызовы += 1
        сведения = исходный_fstat(дескриптор)
        return SimpleNamespace(
            st_mode=сведения.st_mode,
            st_dev=сведения.st_dev,
            st_size=сведения.st_size,
            st_mtime_ns=сведения.st_mtime_ns + (1 if вызовы > 1 else 0),
            st_ino=сведения.st_ino,
        )

    monkeypatch.setattr(legacy_migration_audit.os, "fstat", меняющийся_fstat)

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")

def test_читатель_отклоняет_атомарную_подмену_пути_во_время_чтения(tmp_path, monkeypatch):
    from services import legacy_migration_audit

    путь = tmp_path / "orders.json"
    подмена = tmp_path / "replacement.json"
    путь.write_text(json.dumps(_заказы()), encoding="utf-8")
    подмена.write_text(json.dumps({"orders": {"second": {"status": "completed"}}}), encoding="utf-8")
    исходный_lstat = Path.lstat
    вызовы = 0

    def меняющийся_lstat(объект):
        nonlocal вызовы
        if объект == путь:
            вызовы += 1
            if вызовы > 1:
                return исходный_lstat(подмена)
        return исходный_lstat(объект)

    monkeypatch.setattr(Path, "lstat", меняющийся_lstat)

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")

def test_читатель_отклоняет_ссылку_в_родительском_каталоге(tmp_path):
    from services import legacy_migration_audit

    настоящая_папка = tmp_path / "real"
    настоящая_папка.mkdir()
    путь = настоящая_папка / "orders.json"
    путь.write_text(json.dumps(_заказы()), encoding="utf-8")
    псевдоним = tmp_path / "alias"
    try:
        псевдоним.symlink_to(настоящая_папка, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Создание symlink каталога недоступно в текущей Windows-среде")

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(псевдоним / "orders.json", "orders")

def test_читатель_отклоняет_нестандартные_числа_json(tmp_path):
    from services import legacy_migration_audit

    путь = tmp_path / "orders.json"
    путь.write_text('{"orders":{},"unexpected":NaN}', encoding="utf-8")

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")

def test_cli_безопасно_обрабатывает_ошибку_раскрытия_home(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main
    from services import legacy_migration_audit

    путь = tmp_path / "private-home-path"
    исходное_expanduser = Path.expanduser

    def ошибочное_expanduser(объект):
        if объект == путь:
            raise RuntimeError("private-home-path")
        return исходное_expanduser(объект)

    monkeypatch.setattr(Path, "expanduser", ошибочное_expanduser)
    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")

    monkeypatch.setattr(sys, "argv", ["audit", "--orders", str(путь), "--inventory", str(путь)])
    assert main() == 2
    вывод = capsys.readouterr()
    assert "private-home-path" not in вывод.out + вывод.err
    assert "Traceback" not in вывод.err

def test_cli_скрывает_значения_ошибочных_аргументов(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    путь_заказов = tmp_path / "orders.json"
    путь_инвентаря = tmp_path / "inventory.json"
    путь_заказов.write_text(json.dumps(_заказы()), encoding="utf-8")
    путь_инвентаря.write_text(json.dumps(_инвентарь()), encoding="utf-8")
    поддельный_путь = str(tmp_path / "private-argument-path")
    monkeypatch.setattr(sys, "argv", [
        "audit_legacy_migration", "--orders", str(путь_заказов),
        "--inventory", str(путь_инвентаря), поддельный_путь,
    ])

    assert main() == 2
    вывод = capsys.readouterr()
    assert поддельный_путь not in вывод.out + вывод.err
    assert str(tmp_path) not in вывод.out + вывод.err

def test_читатель_отклоняет_подмену_пути_между_lstat_и_open(tmp_path, monkeypatch):
    from services import legacy_migration_audit

    путь = tmp_path / "orders.json"
    подмена = tmp_path / "replacement.json"
    путь.write_text(json.dumps(_заказы()), encoding="utf-8")
    подмена.write_text(json.dumps({"orders": {"unexpected": {"status": "completed"}}}), encoding="utf-8")
    исходное_открытие = Path.open

    def подменённое_открытие(объект, *аргументы, **параметры):
        if объект == путь:
            return исходное_открытие(подмена, *аргументы, **параметры)
        return исходное_открытие(объект, *аргументы, **параметры)

    monkeypatch.setattr(Path, "open", подменённое_открытие)

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")

def test_readonly_mapping_matches_available_and_reserved_units_in_sqlite_snapshot(tmp_path):
    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("a-unit-reserved", "z-unit-available"))
    заказ = Заказ(
        "FunPay", "order-secret-123", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "migration-check:order-secret-123",
    )
    резерв = склад.создать(заказ, 1)
    заказы = _заказы(
        состояние="reserved", резерв={"asset_ids": ["111"]},
    )
    инвентарь = _инвентарь("222")
    карта = {"asset_to_unit": {"111": резерв.единицы[0], "222": "z-unit-available"}}
    исходные_байты = база.read_bytes()

    отчет = сверить_склад_со_sqlite_snapshot(заказы, инвентарь, карта, база)

    assert отчет.проверено is True
    assert отчет.сопоставлено_единиц == 2
    assert отчет.совпало_резервов == 1
    assert отчет.расхождений == 0
    assert "товарная_идентичность_не_подтверждена" in отчет.препятствия
    assert база.read_bytes() == исходные_байты
    assert "order-secret-123" not in repr(отчет)
    assert "111" not in repr(отчет)

def test_readonly_mapping_rejects_duplicate_or_missing_asset_unit_links(tmp_path):
    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("unit-1", "unit-2"))
    заказы = _заказы(состояние="completed")
    инвентарь = _инвентарь("111", "222")

    отчет = сверить_склад_со_sqlite_snapshot(
        заказы, инвентарь, {"asset_to_unit": {"111": "unit-1", "222": "unit-1"}}, база,
    )

    assert отчет.проверено is True
    assert отчет.расхождений > 0
    assert "mapping_asset_unit_не_является_взаимно_однозначным" in отчет.препятствия

def test_readonly_mapping_requires_a_link_for_every_legacy_inventory_asset(tmp_path):
    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("unit-1", "unit-2"))

    отчет = сверить_склад_со_sqlite_snapshot(
        _заказы(состояние="completed"), _инвентарь("111", "222"),
        {"asset_to_unit": {"111": "unit-1"}}, база,
    )

    assert отчет.проверено is True
    assert "legacy_asset_id_без_mapping" in отчет.препятствия

def test_readonly_mapping_detects_different_reservation_unit_composition(tmp_path):
    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("a-unit-reserved", "z-unit-available"))
    резерв = склад.создать(
        Заказ("FunPay", "order-secret-123", "steam-set", 1,
              СостояниеЗаказа.ОПЛАЧЕН, "migration-check:order-secret-123"),
        1,
    )
    with sqlite3.connect(база) as соединение:
        соединение.execute(
            "UPDATE reservation_units SET unit_id='z-unit-available' WHERE unit_id=?",
            (резерв.единицы[0],),
        )

    отчет = сверить_склад_со_sqlite_snapshot(
        _заказы(состояние="reserved", резерв={"asset_ids": ["111"]}),
        _инвентарь("222"),
        {"asset_to_unit": {"111": резерв.единицы[0], "222": "z-unit-available"}},
        база,
    )

    assert отчет.проверено is True
    assert отчет.расхождений > 0
    assert "состав_резерва_по_unit_id_расходится" in отчет.препятствия

def test_readonly_mapping_rejects_sqlite_database_with_wal_sidecar(tmp_path):
    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("unit-1",))
    (tmp_path / "trading.sqlite3-wal").write_bytes(b"not-a-checkpointed-snapshot")

    отчет = сверить_склад_со_sqlite_snapshot(
        _заказы(), _инвентарь("111"), {"asset_to_unit": {"111": "unit-1"}}, база,
    )

    assert отчет.проверено is False
    assert "sqlite_snapshot_содержит_wal_или_shm" in отчет.препятствия

def test_readonly_mapping_allows_mirrored_consumed_tombstone(tmp_path):
    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("consumed-unit",))
    with sqlite3.connect(база) as соединение:
        соединение.execute(
            """INSERT INTO orders(platform, order_id, product_id, quantity, state, idempotency_key)
               VALUES ('FunPay', 'order-secret-123', 'steam-set', 1, 'completed', 'test:consumed')"""
        )
        соединение.execute(
            """UPDATE inventory_units SET state='consumed', order_platform='FunPay',
               order_id='order-secret-123' WHERE unit_id='consumed-unit'"""
        )
    заказы = _заказы(состояние="completed", consumed_asset_ids=["333"])
    заказы["consumed_asset_ids"] = ["333"]

    отчет = сверить_склад_со_sqlite_snapshot(
        заказы, _инвентарь(), {"asset_to_unit": {"333": "consumed-unit"}}, база,
    )

    assert отчет.сопоставлено_единиц == 1
    assert отчет.расхождений == 0

def test_cli_accepts_explicit_sqlite_snapshot_and_mapping_without_writing(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    база = tmp_path / "trading.sqlite3"
    склад = SQLiteТорговоеХранилище(база)
    склад.добавить_единицы("steam-set", ("a-unit-reserved", "z-unit-available"))
    склад.создать(
        Заказ("FunPay", "order-secret-123", "steam-set", 1,
              СостояниеЗаказа.ОПЛАЧЕН, "migration-check:order-secret-123"),
        1,
    )
    файлы = {
        "orders": _заказы(состояние="reserved", резерв={"asset_ids": ["111"]}),
        "inventory": _инвентарь("222"),
        "mapping": {"asset_to_unit": {"111": "a-unit-reserved", "222": "z-unit-available"}},
    }
    paths = {name: tmp_path / f"{name}.json" for name in файлы}
    for name, value in файлы.items():
        paths[name].write_text(json.dumps(value), encoding="utf-8")
    before = {path: path.read_bytes() for path in [база, *paths.values()]}
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(paths["orders"]), "--inventory", str(paths["inventory"]),
        "--sqlite-snapshot", str(база), "--asset-unit-map", str(paths["mapping"]),
    ])

    assert main() == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    comparison = report["сверка_sqlite"]
    assert comparison["проверено"] is True
    assert comparison["совпало_заказов"] == 1
    assert comparison["сопоставлено_единиц"] == 2
    assert comparison["совпало_резервов"] == 1
    assert comparison["расхождений"] == 0
    assert "order-secret-123" not in output
    assert "a-unit-reserved" not in output
    assert {path: path.read_bytes() for path in before} == before

def test_cli_requires_sqlite_snapshot_for_asset_mapping(tmp_path, monkeypatch, capsys):
    from scripts.audit_legacy_migration import main

    orders = tmp_path / "orders.json"
    inventory = tmp_path / "inventory.json"
    orders.write_text(json.dumps(_заказы()), encoding="utf-8")
    inventory.write_text(json.dumps(_инвентарь()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "audit", "--orders", str(orders), "--inventory", str(inventory),
        "--asset-unit-map", str(tmp_path / "mapping.json"),
    ])

    assert main() == 2
    result = capsys.readouterr()
    assert "требует явный --sqlite-snapshot" in result.err
    assert str(tmp_path) not in result.err
