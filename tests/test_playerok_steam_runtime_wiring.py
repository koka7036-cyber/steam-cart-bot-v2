import ast
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest


def функция_из_бота(name, namespace):
    path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


@pytest.mark.parametrize("enabled", [False, True])
def test_обработка_playerok_держит_замок_только_при_резервировании(tmp_path, monkeypatch, enabled):
    import os
    import services.playerok_steam_runtime as runtime

    monkeypatch.setenv("CARDBOT_PLAYEROK_STEAM_RESERVATION", "1" if enabled else "0")
    planner = object()
    monkeypatch.setattr(runtime, "создать_планировщик_steam_playerok", lambda *args: planner)
    lock = Lock()
    calls = []

    class Consumer:
        def __init__(self, store, **kwargs):
            calls.append(kwargs["планировать_steam"])

        def обработать(self, limit):
            calls.append(lock.locked())
            return limit

    namespace = {
        "os": os, "DATA_DIR": tmp_path, "BASE_DIR": tmp_path, "delivery_lock": lock,
        "_playerok_core_store_lock": Lock(), "_playerok_quantity_provider": None,
        "поставщик_подтверждённого_количества_playerok": lambda *a, **k: object(),
        "PlayerokReviewedQuantities": lambda *a: SimpleNamespace(lookup=None),
        "_get_playerok_core_store": lambda: object(), "PlayerokInboxConsumer": Consumer,
        "поставщик_сверки_возврата_playerok": lambda *a: None,
    }
    process = функция_из_бота("_process_playerok_core_inbox", namespace)
    assert process(3) == 3
    assert calls == [planner if enabled else None, enabled]
    assert not lock.locked()


def test_старый_выбор_учитывает_резерв_ядра(tmp_path):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.steam_asset_identity import сформировать_идентификатор_единицы
    from services.trading_core import Заказ, СостояниеЗаказа

    owner = "76561197960265729"
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit = сформировать_идентификатор_единицы(owner, "1")
    store.добавить_единицы("set", [unit])
    order = Заказ("Playerok", "17", "set", 1, СостояниеЗаказа.ОПЛАЧЕН, "key-17")
    assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    store.зарезервировать_точные_единицы(order, "hold-17", (unit,))
    namespace = {"TRADING_CORE_DB_FILE": path, "filter_reserved_assets": lambda cache, *args: cache}
    select = функция_из_бота("apply_reserved_assets_to_cache", namespace)
    cache = {"steamid64": owner, "games": {"Игра": {"Карта": ["1", "2"]}}, "total_cards": 2}
    assert select(cache, {}, {}, [])["games"] == {"Игра": {"Карта": ["2"]}}
