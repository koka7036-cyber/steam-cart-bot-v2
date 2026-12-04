"""Тесты точного атомарного резерва для наборов из нескольких SKU."""
from concurrent.futures import ThreadPoolExecutor
import json
import multiprocessing
import sqlite3
from threading import Barrier

import pytest

from services.sqlite_trading_store import (
    КонфликтРезервирования,
    НедостаточноЕдиниц,
    SQLiteТорговоеХранилище,
)
from services.trading_core import (
    Заказ,
    Выдача,
    СостояниеЗаказа,
    СостояниеВыдачи,
    СостояниеРезерва,
)

def _заказ(
    order_id: str,
    *,
    marketplace: str = "FunPay",
    product_id: str = "steam-card-set",
    quantity: int = 1,
    state=СостояниеЗаказа.ОПЛАЧЕН,
):
    return Заказ(marketplace, order_id, product_id, quantity, state, f"{marketplace}:{order_id}")


def _зарезервировать_точные_в_процессе(database_path, barrier, result_queue, order_id, unit_ids):
    store = SQLiteТорговоеХранилище(database_path)
    barrier.wait(timeout=20)
    try:
        reservation = store.зарезервировать_точные_единицы(
            _заказ(order_id), f"reserve-{order_id}", unit_ids,
        )
    except НедостаточноЕдиниц:
        result_queue.put((order_id, "insufficient", ()))
    else:
        result_queue.put((order_id, "reserved", reservation.единицы))


@pytest.mark.parametrize(("sets", "cards_per_set"), [(1, 5), (5, 5)])
def test_exact_reservation_tracks_order_sets_separately_from_asset_units(
    tmp_path, sets, cards_per_set,
):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"steam-card:v1:76561198000000001:{index}" for index in range(sets * cards_per_set))
    for card_type in range(cards_per_set):
        store.добавить_единицы(
            f"game-card-{card_type}",
            unit_ids[card_type::cards_per_set],
        )

    reserve = store.зарезервировать_точные_единицы(
        _заказ(f"set-order-{sets}", quantity=sets),
        f"reserve-{sets}",
        unit_ids,
    )

    assert reserve.единицы == unit_ids
    assert len(reserve.единицы) == sets * cards_per_set
    assert store.получить_заказ("FunPay", f"set-order-{sets}").количество == sets
    for card_type in range(cards_per_set):
        assert store.свободные_единицы(f"game-card-{card_type}") == ()
    assert store.проверить_целостность().здорово


def test_confirmed_exact_delivery_consumes_all_five_cards_in_one_set(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"steam-card:{index}" for index in range(5))
    store.добавить_единицы("steam-card-set", unit_ids)
    order = _заказ("exact-delivery", quantity=1)
    reserve = store.зарезервировать_точные_единицы(order, "exact-delivery-reserve", unit_ids)
    attempt, should_send = store.начать_выдачу(order, reserve.идентификатор, "delivery:exact-delivery")
    result = Выдача(
        attempt.идентификатор, attempt.заказ_id, attempt.резерв_id,
        attempt.ключ_идемпотентности, СостояниеВыдачи.ВЫПОЛНЕНА,
    )

    assert should_send is True
    assert store.зафиксировать_результат_выдачи(result) is True
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.ИСПОЛЬЗОВАН
    assert store.свободные_единицы("steam-card-set") == ()
    assert store.проверить_целостность().здорово


def test_composite_order_delivery_consumes_all_physical_asset_units(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"card-{index}" for index in range(5))
    for index, unit_id in enumerate(unit_ids):
        store.добавить_единицы(f"card-type-{index}", [unit_id])
    order = _заказ("composite-delivery", quantity=1)
    reserve = store.зарезервировать_точные_единицы(order, "reserve-1", unit_ids)
    attempt, should_send = store.начать_выдачу(order, reserve.идентификатор, "deliver:composite")
    result = Выдача(
        attempt.идентификатор, attempt.заказ_id, attempt.резерв_id,
        attempt.ключ_идемпотентности, СостояниеВыдачи.ВЫПОЛНЕНА,
    )

    assert should_send is True
    assert store.зафиксировать_результат_выдачи(result) is True
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.ИСПОЛЬЗОВАН
    assert store.проверить_целостность().здорово


def test_composite_order_cancellation_releases_all_physical_asset_units(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"card-{index}" for index in range(5))
    products = tuple(f"card-type-{index}" for index in range(5))
    for product_id, unit_id in zip(products, unit_ids):
        store.добавить_единицы(product_id, [unit_id])
    order = _заказ("composite-cancel", quantity=1)
    reserve = store.зарезервировать_точные_единицы(order, "reserve-1", unit_ids)

    released = store.освободить_резерв(
        reserve.идентификатор,
        подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН,
    )

    assert released.состояние is СостояниеРезерва.ОСВОБОЖДЁН
    assert tuple(store.свободные_единицы(product) for product in products) == tuple((unit_id,) for unit_id in unit_ids)
    assert store.проверить_целостность().здорово


def test_composite_order_recovery_marks_all_physical_asset_units_for_review(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit_ids = tuple(f"card-{index}" for index in range(5))
    for index, unit_id in enumerate(unit_ids):
        store.добавить_единицы(f"card-type-{index}", [unit_id])
    order = _заказ("composite-recovery", quantity=1)
    reserve = store.зарезервировать_точные_единицы(order, "reserve-1", unit_ids)
    store.начать_выдачу(order, reserve.идентификатор, "deliver:composite-recovery")

    restarted = SQLiteТорговоеХранилище(path)
    assert restarted.восстановить_прерванные_выдачи() == 1

    recovered = restarted.получить_резерв(reserve.идентификатор)
    assert recovered.состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА
    assert recovered.единицы == unit_ids
    assert restarted.проверить_целостность().здорово

def test_exact_reservation_replay_requires_the_same_ordered_unit_list(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = ("card-a", "card-b", "card-c", "card-d", "card-e")
    store.добавить_единицы("card-type", unit_ids + ("other-card",))

    original = store.зарезервировать_точные_единицы(_заказ("order-1"), "reserve-1", unit_ids)
    replay = store.зарезервировать_точные_единицы(_заказ("order-1"), "unused-id", unit_ids)

    assert replay == original
    with pytest.raises(КонфликтРезервирования):
        store.зарезервировать_точные_единицы(
            _заказ("order-1"), "reserve-2", (*unit_ids[:-1], "other-card")
        )
    assert store.свободные_единицы("card-type") == ("other-card",)
    assert store.проверить_целостность().здорово


@pytest.mark.parametrize(
    "unit_ids",
    [
        ("card-a", "card-a"),
        ("card-a", "missing-card"),
    ],
)
def test_invalid_exact_unit_list_leaves_order_and_inventory_unchanged(tmp_path, unit_ids):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("card-a-sku", ["card-a"])

    with pytest.raises((ValueError, КонфликтРезервирования, НедостаточноЕдиниц)):
        store.зарезервировать_точные_единицы(_заказ("order-1"), "reserve-1", unit_ids)

    assert store.получить_заказ("FunPay", "order-1") is None
    assert store.получить_резерв("reserve-1") is None
    assert store.свободные_единицы("card-a-sku") == ("card-a",)
    assert store.проверить_целостность().здорово


def test_exact_reservation_cannot_reuse_unit_reserved_by_another_order(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("card-sku", ["card-a", "card-b"])
    store.зарезервировать_точные_единицы(_заказ("order-1"), "reserve-1", ("card-a",))

    with pytest.raises(НедостаточноЕдиниц):
        store.зарезервировать_точные_единицы(_заказ("order-2"), "reserve-2", ("card-a",))

    assert store.получить_заказ("FunPay", "order-2") is None
    assert store.свободные_единицы("card-sku") == ("card-b",)
    assert store.проверить_целостность().здорово


def test_exact_reservation_cannot_be_replayed_through_sku_quantity_api(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"card-{index}" for index in range(5))
    store.добавить_единицы("card-sku", unit_ids + ("extra",))
    store.зарезервировать_точные_единицы(_заказ("order-1"), "reserve-1", unit_ids)

    with pytest.raises(КонфликтРезервирования):
        store.зарезервировать(_заказ("order-1"), "reserve-2", 1)

    assert store.свободные_единицы("card-sku") == ("extra",)


def test_exact_reservations_cannot_allocate_overlapping_units_concurrently(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    units = tuple(f"card-{index}" for index in range(5))
    store.добавить_единицы("card-sku", units)

    def reserve(order_id):
        try:
            return store.зарезервировать_точные_единицы(
                _заказ(order_id), f"reserve-{order_id}", units
            )
        except НедостаточноЕдиниц:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(reserve, ("order-1", "order-2")))

    successful = [item for item in results if item is not None]
    assert len(successful) == 1
    assert successful[0].единицы == units
    assert store.проверить_целостность().здорово


def test_funpay_and_playerok_orders_cannot_reserve_the_same_shared_units(tmp_path):
    """Разные marketplace ID используют единый глобальный резерв склада."""
    path = tmp_path / "shared-marketplace.sqlite3"
    funpay_store = SQLiteТорговоеХранилище(path)
    playerok_store = SQLiteТорговоеХранилище(path)
    unit_ids = ("shared-steam-card-1",)
    funpay_store.добавить_единицы("steam-card-set", unit_ids)
    start = Barrier(2)

    def reserve(store, marketplace, order_id):
        start.wait(timeout=10)
        try:
            reservation = store.зарезервировать_точные_единицы(
                _заказ(order_id, marketplace=marketplace),
                f"reserve-{marketplace}-{order_id}",
                unit_ids,
            )
        except НедостаточноЕдиниц:
            return marketplace, order_id, "insufficient", ()
        return marketplace, order_id, "reserved", reservation.единицы

    requests = (
        (funpay_store, "FunPay", "fp-order-1"),
        (playerok_store, "Playerok", "po-deal-1"),
    )
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda args: reserve(*args), requests))

    assert sorted(result for _, _, result, _ in results) == ["insufficient", "reserved"]
    winner = next(item for item in results if item[2] == "reserved")
    loser = next(item for item in results if item[2] == "insufficient")
    assert winner[3] == unit_ids
    assert funpay_store.получить_заказ(winner[0], winner[1]).площадка == winner[0]
    assert funpay_store.получить_заказ(loser[0], loser[1]) is None
    assert funpay_store.проверить_целостность().здорово


def test_separate_processes_cannot_reserve_overlapping_steam_assets(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit_ids = tuple(f"steam-card:v1:76561198000000001:{index}" for index in range(1, 6))
    store.добавить_единицы("card-sku", unit_ids)

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    result_queue = context.Queue()
    workers = [
        context.Process(
            target=_зарезервировать_точные_в_процессе,
            args=(str(path), barrier, result_queue, f"process-set-{index}", unit_ids),
        )
        for index in range(2)
    ]
    for worker in workers:
        worker.start()
    try:
        results = [result_queue.get(timeout=30) for _ in workers]
    finally:
        for worker in workers:
            worker.join(timeout=20)
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)

    assert all(worker.exitcode == 0 for worker in workers)
    assert sorted(result for _, result, _ in results) == ["insufficient", "reserved"]
    assert [units for _, result, units in results if result == "reserved"] == [unit_ids]

    reopened = SQLiteТорговоеХранилище(path)
    assert reopened.свободные_единицы("card-sku") == ()
    assert reopened.проверить_целостность().здорово


def test_exact_reservation_audit_does_not_store_asset_identifiers(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit_ids = tuple(f"steam-card:v1:76561198000000001:{index}" for index in range(1, 6))
    store.добавить_единицы("card-sku", unit_ids)
    store.зарезервировать_точные_единицы(_заказ("order-1"), "reserve-1", unit_ids)

    with sqlite3.connect(path) as connection:
        details = connection.execute(
            "SELECT details_json FROM audit_log WHERE order_id = 'order-1'"
        ).fetchone()[0]
        reservation_unit_count = connection.execute(
            "SELECT unit_count FROM reservations WHERE reservation_id = 'reserve-1'"
        ).fetchone()[0]

    assert json.loads(details) == {"product_id": "steam-card-set", "quantity": 1, "unit_count": 5}
    assert reservation_unit_count == 5
    assert all(unit_id not in details for unit_id in unit_ids)


def test_schema_v9_migration_preserves_existing_reservation_unit_count(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1", "asset-2", "asset-3"])
    reservation = store.зарезервировать(
        _заказ("legacy-order", product_id="steam-set", quantity=2), "legacy-reserve", 2
    )

    with sqlite3.connect(path) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(reservations)")}
        if "unit_count" in columns:
            connection.execute("ALTER TABLE reservations DROP COLUMN unit_count")
        connection.execute("PRAGMA user_version = 9")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 11
    assert migrated.получить_резерв("legacy-reserve") == reservation
    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT unit_count FROM reservations WHERE reservation_id = 'legacy-reserve'"
        ).fetchone()[0] == 2
    assert migrated.проверить_целостность().здорово


def test_unpaid_order_cannot_use_exact_unit_reservation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("card-sku", ["card-a"])
    unpaid = _заказ("order-1", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ)

    with pytest.raises(КонфликтРезервирования):
        store.зарезервировать_точные_единицы(unpaid, "reserve-1", ("card-a",))

    assert store.получить_заказ("FunPay", "order-1") is None
    assert store.свободные_единицы("card-sku") == ("card-a",)
