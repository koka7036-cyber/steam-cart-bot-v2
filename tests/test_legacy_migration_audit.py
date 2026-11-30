"""Повторяемая безопасная проверка legacy файлов перед миграцией."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

import pytest

from services.legacy_migration_audit import проверить_структуры


def _заказы(*, состояние="completed", резерв=None, **поля):
    запись = {"status": состояние, **поля}
    if резерв is not None:
        запись["reservation"] = резерв
    return {"orders": {"order-secret-123": запись}}


def _инвентарь(*идентификаторы):
    return {"games": {"Игра покупателя": {"Карточка": list(идентификаторы)}}}


def test_чистая_структура_возвращает_агрегаты_но_не_разрешает_импорт():
    отчет = проверить_структуры(
        _заказы(состояние="reserved", резерв={"asset_ids": ["12345"]}),
        _инвентарь("12345", "67890"),
    )

    assert отчет.всего_заказов == 1
    assert отчет.активных_заказов == 1
    assert отчет.заказов_с_резервом == 1
    assert отчет.единиц_инвентаря == 2
    assert отчет.препятствия
    assert отчет.готово_к_импорту is False
    assert отчет.режим == "только_проверка"


def test_неизвестное_состояние_заказа_закрывает_проверку():
    отчет = проверить_структуры(_заказы(состояние="unexpected_state"), _инвентарь("12345"))

    assert "неизвестное_состояние_заказа" in отчет.препятствия


@pytest.mark.parametrize("инвентарь", [
    _инвентарь("12345", "12345"),
    _инвентарь("asset-secret"),
    {"games": []},
])
def test_повреждение_инвентаря_закрывает_проверку(инвентарь):
    отчет = проверить_структуры({"orders": {}}, инвентарь)

    assert not отчет.готово_к_импорту
    assert отчет.препятствия


def test_несовпадение_счётчика_инвентаря_закрывает_проверку():
    инвентарь = {"games": {"Game": {"Card": ["12345"]}}, "total_cards": 2}

    отчет = проверить_структуры({"orders": {}}, инвентарь)

    assert "счётчик_инвентаря_не_совпадает" in отчет.препятствия


def test_отчёт_явно_фиксирует_что_live_источники_не_подтверждены():
    отчет = проверить_структуры({"orders": {}}, _инвентарь())

    assert "источник_ledger_не_подтверждён" in отчет.препятствия
    assert "live_steam_inventory_не_сверен" in отчет.препятствия


def test_дубли_резерва_и_пересечение_с_tombstone_закрывают_проверку():
    заказы = {"orders": {
        "first-secret": {"status": "reserved", "reservation": {"asset_ids": ["12345"]}},
        "second-secret": {"status": "delivery_uncertain", "reservation": {"asset_ids": ["12345"]}},
    }}

    отчет = проверить_структуры(заказы, _инвентарь("12345"))

    assert "конфликт_резервов_или_списаний" in отчет.препятствия


def test_списанные_единицы_проверяются_на_пересечение_и_формат():
    заказы = _заказы(consumed_asset_ids=["12345", "invalid-private-asset"])

    отчет = проверить_структуры(заказы, _инвентарь("12345"))

    assert "некорректный_asset_id" in отчет.препятствия
    assert "списанная_единица_присутствует_в_инвентаре" in отчет.препятствия


def test_активный_заказ_без_резерва_закрывает_проверку():
    отчет = проверить_структуры(_заказы(состояние="delivery_uncertain"), _инвентарь("12345"))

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


def test_cli_выводит_только_агрегаты_и_fingerprint_не_меняя_источники(tmp_path, monkeypatch, capsys):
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


def test_reader_rejects_duplicate_json_keys_without_leaking_key(tmp_path):
    from services.legacy_migration_audit import (
        ОшибкаИсточникаМиграции,
        прочитать_json_источник,
    )

    путь = tmp_path / "orders.json"
    путь.write_text('{"orders":{},"orders":{"private-order-id":{}}}', encoding="utf-8")

    with pytest.raises(ОшибкаИсточникаМиграции) as ошибка:
        прочитать_json_источник(путь, "orders")

    assert "private-order-id" not in str(ошибка.value)


def test_reader_rejects_source_above_configured_limit(tmp_path, monkeypatch):
    from services import legacy_migration_audit

    путь = tmp_path / "orders.json"
    путь.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(legacy_migration_audit, "МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА", 1)

    with pytest.raises(legacy_migration_audit.ОшибкаИсточникаМиграции):
        legacy_migration_audit.прочитать_json_источник(путь, "orders")


def test_reader_rejects_source_changed_during_read(tmp_path, monkeypatch):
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


def test_reader_rejects_path_replaced_between_lstat_and_open(tmp_path, monkeypatch):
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
