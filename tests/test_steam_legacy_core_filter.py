import sqlite3
from copy import deepcopy

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_legacy_core_filter import исключить_занятые_ядром_steam
from services.trading_core import Заказ, СостояниеЗаказа

OWNER = "76561197960265729"
OTHER = "76561197960265730"


def кэш(owner=OWNER):
    return {
        "steamid64": owner,
        "games": {"Игра": {"Карточка": ["1", "2", "3", "4", "5"]}},
        "total_cards": 5,
        "card_classes": {str(n): [str(n), "0"] for n in range(1, 6)},
    }


def подготовить_склад(path):
    store = SQLiteТорговоеХранилище(path)
    units = [сформировать_идентификатор_единицы(OWNER, n) for n in range(1, 5)]
    store.добавить_единицы("set", units)
    for n, unit in enumerate(units[:3], 1):
        order = Заказ("Fake", str(n), "set", 1, СостояниеЗаказа.ОПЛАЧЕН, f"key-{n}")
        assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
        store.зарезервировать_точные_единицы(order, f"hold-{n}", (unit,))
    # Моделируем зафиксированное списание и неизвестный результат выдачи.
    with sqlite3.connect(path) as db:
        for n, state in ((2, "consumed"), (3, "manual_review")):
            db.execute("UPDATE reservations SET state=? WHERE reservation_id=?", (state, f"hold-{n}"))
            db.execute("UPDATE inventory_units SET state=? WHERE reservation_id=?", (state, f"hold-{n}"))


def test_фильтрует_все_занятые_состояния_и_не_меняет_вход(tmp_path):
    path = tmp_path / "core.sqlite3"
    подготовить_склад(path)
    cache = кэш()
    original = deepcopy(cache)
    before = path.read_bytes()
    result = исключить_занятые_ядром_steam(cache, path)
    assert result["games"] == {"Игра": {"Карточка": ["4", "5"]}}
    assert result["total_cards"] == 2
    assert set(result["card_classes"]) == {"4", "5"}
    assert cache == original
    assert path.read_bytes() == before


def test_изолирует_владельцев_с_одинаковыми_asset_id(tmp_path):
    path = tmp_path / "core.sqlite3"
    подготовить_склад(path)
    assert исключить_занятые_ядром_steam(кэш(OTHER), path) == кэш(OTHER)


def test_отсутствующий_склад_не_создаётся(tmp_path):
    path = tmp_path / "missing.sqlite3"
    cache = кэш()
    assert исключить_занятые_ядром_steam(cache, path) == cache
    assert not path.exists()


@pytest.mark.parametrize("contents", [b"not a database", b"", b"SQLite format 3\x00broken"])
def test_поврежденный_или_неподтвержденный_склад_запрещает_выдачу(tmp_path, contents):
    path = tmp_path / "broken.sqlite3"
    path.write_bytes(contents)
    with pytest.raises(ValueError):
        исключить_занятые_ядром_steam(кэш(), path)
    assert path.read_bytes() == contents


def test_некорректная_связь_резерва_запрещает_выдачу(tmp_path):
    path = tmp_path / "core.sqlite3"
    подготовить_склад(path)
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM reservation_units WHERE reservation_id='hold-1'")
    with pytest.raises(ValueError):
        исключить_занятые_ядром_steam(кэш(), path)


def test_ложно_свободная_единица_с_активным_резервом_отклоняется(tmp_path):
    path = tmp_path / "core.sqlite3"
    подготовить_склад(path)
    with sqlite3.connect(path) as db:
        db.execute("""UPDATE inventory_units SET state='available', reservation_id=NULL,
                   order_platform=NULL, order_id=NULL WHERE reservation_id='hold-1'""")
    with pytest.raises(ValueError):
        исключить_занятые_ядром_steam(кэш(), path)


def test_повторная_карточка_отклоняется(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    cache = кэш()
    cache["games"]["Игра"]["Карточка"].append("01")
    with pytest.raises(ValueError):
        исключить_занятые_ядром_steam(cache, path)
