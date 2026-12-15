import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from services.sqlite_trading_store import (
    КонфликтРезервирования, НедостаточноЕдиниц, SQLiteТорговоеХранилище,
)
from services.steam_account_inventory import (
    SteamAccountInventoryReader, SteamAccountInventorySnapshot, снимок_из_кэша_steam,
    сформировать_кэш_инвентаря,
)
from services.steam_account_inventory_projection import проецировать_остатки_снимков
from services.steam_account_routing import SteamAccountReservationRouter
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_session_registry import SteamSessionRegistry
from services.steam_set_product_rules import (
    SteamSetProductRules, SteamSetReservationService, SteamStockReconciliationService, прочитать_сводку_наборов_steam,
    сформировать_карту_наборов_steam,
)

from services.trading_core import Заказ, СостояниеЗаказа

OWNER = "76561198000000001"
OTHER = "76561198000000002"
PRODUCT = "set"


def _document():
    return {"version": 1, "products": {PRODUCT: [[str(i), "0"] for i in range(10, 16)]}}


def _order(quantity=1, key="order"):
    return Заказ(площадка="FunPay", идентификатор=key, товар_id=PRODUCT, количество=quantity,
                состояние=СостояниеЗаказа.ОПЛАЧЕН, ключ_идемпотентности=f"FunPay:{key}")


def _reader():
    sessions = SteamSessionRegistry(lambda *_: True)
    for owner in (OWNER, OTHER):
        sessions.register(owner, f"{owner}%7C%7CFAKE")

    def fetch(owner, _cookie, _cursor):
        # Одинаковые названия и лишние копии не должны заменять недостающий класс.
        classes = [10, 10, 10, 11, 12, 13, 14, 15, 10, 11, 12, 13, 14, 15]
        if owner == OWNER:
            classes = [10] * 14
        assets = [{"assetid": str(i + 100), "classid": str(c), "instanceid": "0"}
                  for i, c in enumerate(classes)]
        descriptions = [{"classid": str(c), "instanceid": "0", "market_hash_name": "Same name",
                         "tags": [{"internal_name": "item_class_2"},
                                  {"internal_name": "cardborder_0"}]} for c in set(classes)]
        return {"success": 1, "assets": assets, "descriptions": descriptions}

    return sessions, SteamAccountInventoryReader(sessions, fetch)



def test_stock_reconciliation_preview_apply_and_preserve_reservation(tmp_path):
    sessions, reader = _reader()
    snapshots = reader.получить_несколько((OWNER, OTHER))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    service = SteamStockReconciliationService(
        store, sessions, SteamSetProductRules(_document(), [PRODUCT]), clock=lambda: 1001,
    )
    preview = service.сверить(caches)
    assert preview.новых == sum(len(snapshot.cards) for snapshot in snapshots)
    assert not preview.применено and store.свободные_единицы(PRODUCT) == ()
    applied = service.сверить(caches, применить=True)
    assert applied.новых == preview.новых and applied.применено
    unit = store.свободные_единицы(PRODUCT)[0]
    store.зарезервировать_точные_единицы(_order(), "reservation", (unit,))
    repeated = service.сверить(caches, применить=True)
    assert repeated.новых == 0 and repeated.заблокированных == 1
    assert repeated.свободных == applied.новых - 1
    assert unit not in store.свободные_единицы(PRODUCT)
    assert store.проверить_целостность().здорово


def test_stock_reconciliation_conflict_is_atomic(tmp_path):
    sessions, reader = _reader()
    caches = проецировать_остатки_снимков(reader.получить_несколько((OTHER,)), 1000)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    last = reader.получить(OTHER).cards[-1].unit_id
    store.добавить_единицы("other-product", (last,))
    service = SteamStockReconciliationService(
        store, sessions, SteamSetProductRules(_document(), [PRODUCT]), clock=lambda: 1001,
    )
    with pytest.raises(КонфликтРезервирования):
        service.сверить(caches, применить=True)
    assert store.свободные_единицы(PRODUCT) == ()
    assert store.свободные_единицы("other-product") == (last,)


def test_stock_reconciliation_rejects_stale_foreign_and_revoked_sessions(tmp_path):
    sessions, reader = _reader()
    caches = проецировать_остатки_снимков(reader.получить_несколько((OTHER,)), 1000)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    service = SteamStockReconciliationService(
        store, sessions, SteamSetProductRules(_document(), [PRODUCT]), clock=lambda: 1201,
    )
    with pytest.raises(ValueError):
        service.сверить(caches, применить=True)
    service = SteamStockReconciliationService(
        store, sessions, SteamSetProductRules(_document(), [PRODUCT]), clock=lambda: 1001,
    )
    with pytest.raises(ValueError):
        service.сверить({OWNER: caches[OTHER]}, применить=True)
    sessions.remove(OTHER)
    with pytest.raises(ValueError):
        service.сверить(caches, применить=True)
    assert store.свободные_единицы(PRODUCT) == ()


def test_reconciled_stock_can_reserve_full_sets_without_reactivating_units(tmp_path):
    sessions, reader = _reader()
    snapshots = reader.получить_несколько((OTHER,))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    rules = SteamSetProductRules(_document(), [PRODUCT])
    stock = SteamStockReconciliationService(store, sessions, rules, clock=lambda: 1001)
    stock.сверить(caches, применить=True)
    sets = SteamSetReservationService(
        SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001), rules,
    )
    route = sets.зарезервировать(_order(2), "reservation", (OTHER,), snapshots, caches)
    assert len(route.reservation.единицы) == 12
    result = stock.сверить(caches, применить=True)
    assert result.новых == 0 and result.заблокированных == 12
    assert not set(route.reservation.единицы).intersection(store.свободные_единицы(PRODUCT))
    assert store.проверить_целостность().здорово


def test_dashboard_reconciliation_reads_existing_database_without_writing(tmp_path):
    sessions, reader = _reader()
    snapshot = reader.получить(OTHER)
    cache_path, rules_path, db = (tmp_path / name for name in ("cache.json", "rules.json", "core.sqlite3"))
    cache_path.write_text(json.dumps(сформировать_кэш_инвентаря(snapshot, 1000)), encoding="utf-8")
    rules_path.write_text(json.dumps(_document()), encoding="utf-8")
    names = {PRODUCT: "Набор"}
    def summary():
        return прочитать_сводку_наборов_steam(cache_path, rules_path, names, путь_ядра=db)
    assert summary()["сверка"]["состояние"] == "нет_базы"
    assert not db.exists()
    store = SQLiteТорговоеХранилище(db)
    before = db.read_bytes()
    assert summary()["сверка"] == {"состояние": "готово", "новых": len(snapshot.cards),
                                  "свободных": 0, "заблокированных": 0}
    assert db.read_bytes() == before
    unit = snapshot.cards[-1].unit_id
    store.добавить_единицы("other-product", (unit,))
    before = db.read_bytes()
    assert summary()["сверка"]["состояние"] == "конфликт"
    assert db.read_bytes() == before


def test_concurrent_reconciliation_is_idempotent_and_audited(tmp_path):
    from services.sqlite_trading_read_model import прочитать_историю_операций_склада

    sessions, reader = _reader()
    caches = проецировать_остатки_снимков(reader.получить_несколько((OTHER,)), 1000)
    db = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(db)
    service = SteamStockReconciliationService(
        store, sessions, SteamSetProductRules(_document(), [PRODUCT]), clock=lambda: 1001,
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(pool.map(lambda _: service.сверить(caches, применить=True), range(2)))
    assert sorted(report.новых for report in reports) == [0, len(caches[OTHER]["card_classes"])]
    history = прочитать_историю_операций_склада(db)
    assert [row.действие for row in history] == ["Складские единицы сверены и добавлены"]
def test_full_sets_from_classes_route_to_one_account_and_reserve_atomically(tmp_path):
    sessions, reader = _reader()
    snapshots = reader.получить_несколько((OWNER, OTHER))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    rules = SteamSetProductRules(_document(), [PRODUCT])
    mapping = сформировать_карту_наборов_steam(snapshots, caches, rules, PRODUCT, 2)
    assert len(mapping) == 12
    assert all(f":{OTHER}:" in unit for unit in mapping)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы(PRODUCT, tuple(mapping))
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001)
    service = SteamSetReservationService(router, rules)
    preview = service.предпросмотреть(_order(2), (OWNER, OTHER), snapshots, caches)
    assert preview.steamid64 == OTHER and len(preview.unit_ids) == 12
    assert store.получить_заказ("FunPay", "order") is None
    route = service.зарезервировать(_order(2), "reservation", (OWNER, OTHER), snapshots, caches)
    assert route.steamid64 == OTHER
    assert set(route.reservation.единицы) == set(mapping)
    assert store.проверить_целостность().здорово


def test_projection_excludes_reserved_class_and_blocks_incomplete_set(tmp_path):
    sessions, reader = _reader()
    snapshots = reader.получить_несколько((OTHER,))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    # Удаляем обе копии последнего класса из доступной проекции.
    for cards in caches[OTHER]["games"].values():
        for assets in cards.values():
            assets[:] = [asset for asset in assets if asset not in {"107", "113"}]
    rules = SteamSetProductRules(_document(), [PRODUCT])
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    service = SteamSetReservationService(
        SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001), rules,
    )
    with pytest.raises(НедостаточноЕдиниц):
        service.предпросмотреть(_order(), (OTHER,), snapshots, caches)
    assert store.получить_заказ("FunPay", "order") is None


@pytest.mark.parametrize("change", ["duplicate", "unknown", "invalid", "empty", "overlap"])
def test_rules_reject_ambiguous_or_invalid_classes(change):
    doc = _document()
    classes = doc["products"][PRODUCT]
    if change == "duplicate":
        classes[1] = classes[0]
    elif change == "unknown":
        doc["products"]["missing"] = [[str(i), "0"] for i in range(90, 96)]
    elif change == "invalid":
        classes[0] = ["01", "0"]
    elif change == "empty":
        classes.clear()
    else:
        doc["products"]["other"] = [classes[0], ["90", "0"]]
    with pytest.raises(ValueError):
        SteamSetProductRules(doc, [PRODUCT, "other"])


def test_rules_file_rejects_duplicate_keys_and_invalid_catalog(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text('{"version":1,"version":1,"products":{}}', encoding="utf-8")
    with pytest.raises(ValueError):
        SteamSetProductRules.загрузить(path, [PRODUCT])
    path.write_text(json.dumps(_document()), encoding="utf-8")
    assert len(SteamSetProductRules.загрузить(path, [PRODUCT]).классы(PRODUCT)) == 6
    with pytest.raises(ValueError):
        SteamSetProductRules.загрузить(path, ["other"])


def test_foreign_projection_and_missing_metadata_are_rejected():
    _, reader = _reader()
    snapshots = reader.получить_несколько((OTHER,))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    rules = SteamSetProductRules(_document(), [PRODUCT])
    caches[OTHER]["games"]["foreign"] = {"foreign": ["99999"]}
    with pytest.raises(ValueError):
        сформировать_карту_наборов_steam(snapshots, caches, rules, PRODUCT, 1)


def test_core_rejects_units_registered_for_another_product(tmp_path):
    sessions, reader = _reader()
    snapshots = reader.получить_несколько((OTHER,))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    rules = SteamSetProductRules(_document(), [PRODUCT])
    mapping = сформировать_карту_наборов_steam(snapshots, caches, rules, PRODUCT, 1)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("other-product", tuple(mapping))
    service = SteamSetReservationService(
        SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001), rules,
    )
    with pytest.raises(НедостаточноЕдиниц):
        service.зарезервировать(_order(), "reservation", (OTHER,), snapshots, caches)
    assert store.получить_заказ("FunPay", "order") is None
    assert set(store.свободные_единицы("other-product")) == set(mapping)


def test_core_rejects_mismatched_expected_product_before_writing(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы(PRODUCT, ("unit",))
    with pytest.raises(ValueError):
        store.зарезервировать_точные_единицы(
            _order(), "reservation", ("unit",), ожидаемый_товар_единиц="other-product",
        )
    assert store.получить_заказ("FunPay", "order") is None
    assert store.свободные_единицы(PRODUCT) == ("unit",)


def test_cache_round_trip_preserves_classes_and_filters_reserved_assets(tmp_path):
    sessions, reader = _reader()
    snapshot = reader.получить(OTHER)
    cache = сформировать_кэш_инвентаря(snapshot, 1000)
    assert снимок_из_кэша_steam(cache) == snapshot
    order_records = {"old": {"status": "reserved", "reservation": {
        "steamid64": OTHER, "asset_ids": ["100"],
    }}}
    filtered = проецировать_остатки_снимков((snapshot,), 1000, orders=order_records)[OTHER]
    assert "100" not in filtered["card_classes"]
    assert len(снимок_из_кэша_steam(filtered).cards) == len(snapshot.cards) - 1
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    service = SteamSetReservationService(
        SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001),
        SteamSetProductRules(_document(), [PRODUCT]),
    )
    preview = service.предпросмотреть_из_кэшей(_order(2), (OTHER,), {OTHER: filtered})
    assert len(preview.unit_ids) == 12
    assert all(not unit.endswith(":100") for unit in preview.unit_ids)
    with pytest.raises(ValueError):
        снимок_из_кэша_steam({key: value for key, value in cache.items() if key != "card_classes"})
    with pytest.raises(ValueError):
        service.предпросмотреть_из_кэшей(_order(), (OWNER,), {OWNER: filtered})


def test_local_estimate_reads_rules_and_cache_without_modifying_them(tmp_path):
    _, reader = _reader()
    cache_path, rules_path = tmp_path / "cache.json", tmp_path / "rules.json"
    names = {PRODUCT: "Набор"}
    assert прочитать_сводку_наборов_steam(cache_path, rules_path, names)["состояние"] == "нет_снимка"
    cache = сформировать_кэш_инвентаря(reader.получить(OTHER), 1000)
    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    assert прочитать_сводку_наборов_steam(cache_path, rules_path, names)["состояние"] == "нет_правил"
    rules_path.write_text(json.dumps(_document()), encoding="utf-8")
    before = cache_path.read_bytes(), rules_path.read_bytes()
    assert прочитать_сводку_наборов_steam(cache_path, rules_path, names) == {
        "состояние": "готово", "товары": [{"название": "Набор", "наборов": 2}],
    }
    assert (cache_path.read_bytes(), rules_path.read_bytes()) == before
    assert прочитать_сводку_наборов_steam(cache_path, rules_path, {})["состояние"] == "не_подтверждено"


def test_empty_snapshot_has_zero_complete_sets():
    cache = сформировать_кэш_инвентаря(SteamAccountInventorySnapshot(OTHER, ()), 1000)
    assert cache["card_classes"] == {}
    assert снимок_из_кэша_steam(cache).cards == ()
    from services.steam_set_product_rules import оценить_наборы_steam
    assert оценить_наборы_steam(cache, SteamSetProductRules(_document(), [PRODUCT])) == {PRODUCT: 0}


def test_five_sets_from_cache_reserve_idempotently_and_reject_corrupt_replay(tmp_path):
    sessions, _ = _reader()
    classes = list(range(10, 16)) * 5

    def fetch(*_args):
        return {
            "success": 1,
            "assets": [{"assetid": str(i + 100), "classid": str(c), "instanceid": "0"}
                       for i, c in enumerate(classes)],
            "descriptions": [{"classid": str(c), "instanceid": "0", "market_hash_name": "Card",
                              "tags": [{"internal_name": "item_class_2"},
                                       {"internal_name": "cardborder_0"}]} for c in set(classes)],
        }

    snapshot = SteamAccountInventoryReader(sessions, fetch).получить(OTHER)
    cache = сформировать_кэш_инвентаря(snapshot, 1000)
    rules = SteamSetProductRules(_document(), [PRODUCT])
    mapping = сформировать_карту_наборов_steam((snapshot,), {OTHER: cache}, rules, PRODUCT, 5)
    database = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(database)
    store.добавить_единицы(PRODUCT, tuple(mapping))
    service = SteamSetReservationService(
        SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001), rules,
    )
    args = (_order(5), "reservation", (OTHER,), {OTHER: cache})
    first = service.зарезервировать_из_кэшей(*args)
    assert len(first.reservation.единицы) == 30
    assert service.зарезервировать_из_кэшей(*args) == first
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE inventory_units SET product_id = ? WHERE unit_id = ?",
                           ("other", first.reservation.единицы[0]))
    with pytest.raises(КонфликтРезервирования):
        service.зарезервировать_из_кэшей(*args)
