import sqlite3
from dataclasses import replace

import pytest

import services.sqlite_trading_read_model as read_model
from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    прочитать_историю_операций_склада,
    прочитать_историю_заказа,
    прочитать_снимки_заказов,
    прочитать_сводку_очереди,
    прочитать_сводку_заказов,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеВыдачи, СостояниеЗаказа


def test_review_queue_pages_are_scoped_read_only_and_redacted(tmp_path):
    path = tmp_path / "core.sqlite3"
    reader = read_model.прочитать_события_на_проверке
    assert reader(path, "FunPay") is None
    assert not path.exists()
    SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as db:
        for i in range(55):
            db.execute("INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state,attempt_count) "
                       "VALUES(?,?,?,?,?,'manual_review',?)",
                       ("FunPay", f"secret-event-{i}", "paid" if i else "secret-type",
                        f"secret-key-{i}", f"order-{i}" if i else "private/path", i))
        db.execute("INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state) "
                   "VALUES('Playerok','secret','deal_paid','secret-key','p-1','manual_review')")
        db.execute("INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state) "
                   "VALUES('FunPay','pending','paid','pending-key','p-2','pending')")
    before = path.read_bytes()
    first = reader(path, "FunPay")
    assert len(first["события"]) == 50 and first["до"] == first["события"][-1]["номер"]
    second = reader(path, "FunPay", first["до"])
    assert len(second["события"]) == 5 and second["до"] is None
    assert second["события"][-1]["заказ"] is None and second["события"][-1]["тип"] == "unknown"
    assert reader(path, "Playerok")["события"][0]["заказ"] == "p-1"
    assert "secret" not in repr(first) and path.read_bytes() == before
    for source, cursor in (("other", None), ("FunPay", True), ("FunPay", 0), ("FunPay", 2**63)):
        with pytest.raises(ValueError):
            reader(path, source, cursor)


def test_review_queue_rejects_unconfirmed_database(tmp_path):
    path = tmp_path / "invalid.sqlite3"
    path.write_bytes(b"not a database")
    with pytest.raises(read_model.ОшибкаЧтенияСводкиОчереди):
        read_model.прочитать_события_на_проверке(path, "FunPay")
    assert path.read_bytes() == b"not a database"


def test_read_only_exact_unit_states_distinguish_available_reserved_used_and_unknown(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    units = {
        "76561198000000001:1001": "steam-set",
        "76561198000000001:1002": "steam-set",
        "76561198000000001:1003": "steam-set",
        "76561198000000001:1004": "steam-set",
    }
    store.добавить_единицы("steam-set", tuple(units))
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state='reserved' WHERE unit_id=?",
            ("76561198000000001:1002",),
        )
        connection.execute(
            "UPDATE inventory_units SET state='consumed' WHERE unit_id=?",
            ("76561198000000001:1003",),
        )
        connection.execute(
            "UPDATE inventory_units SET state='manual_review' WHERE unit_id=?",
            ("76561198000000001:1004",),
        )
    before = path.read_bytes()

    states = read_model.прочитать_состояния_единиц(
        path, {**units, "76561198000000001:9999": "steam-set"},
    )

    assert states == {
        "76561198000000001:1001": "available",
        "76561198000000001:1002": "reserved",
        "76561198000000001:1003": "consumed",
        "76561198000000001:1004": "manual_review",
        "76561198000000001:9999": None,
    }
    assert path.read_bytes() == before


def test_read_only_exact_unit_states_fail_closed_on_product_conflict_and_missing_db(tmp_path):
    path = tmp_path / "core.sqlite3"
    assert read_model.прочитать_состояния_единиц(
        path, {"76561198000000001:1001": "steam-set"},
    ) is None
    assert not path.exists()

    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("another-product", ("76561198000000001:1001",))
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        read_model.прочитать_состояния_единиц(
            path, {"76561198000000001:1001": "steam-set"},
        )
    with pytest.raises(ValueError):
        read_model.прочитать_состояния_единиц(path, {})


def test_read_only_exact_unit_states_reject_available_unit_with_order_pointer(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit = "76561198000000001:2001"
    store.добавить_единицы("steam-set", (unit,))
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET order_id = 'stale-order' WHERE unit_id = ?",
            (unit,),
        )
    before = path.read_bytes()

    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        read_model.прочитать_состояния_единиц(path, {unit: "steam-set"})

    assert path.read_bytes() == before


@pytest.mark.parametrize("outcome", [None, СостояниеВыдачи.НЕИЗВЕСТНО, СостояниеВыдачи.ВЫПОЛНЕНА])
def test_available_unit_rejects_non_released_reservation_even_without_pointers(tmp_path, outcome):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit = "steam-card:v1:76561198000000001:2002"
    store.добавить_единицы("steam-set", (unit,))
    order = _заказ("FunPay", "order", "steam-set", СостояниеЗаказа.ОПЛАЧЕН)
    store.зарезервировать_точные_единицы(order, "hold", (unit,))
    if outcome is not None:
        attempt, _ = store.начать_выдачу(order, "hold", "attempt")
        store.зафиксировать_результат_выдачи(replace(attempt, состояние=outcome))
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state='available', reservation_id=NULL, "
            "order_platform=NULL, order_id=NULL WHERE unit_id=?", (unit,),
        )
    before = path.read_bytes()
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        read_model.прочитать_состояния_единиц(path, {unit: "steam-set"})
    assert path.read_bytes() == before


def test_released_history_allows_available_unit_in_last_batch_until_reserved_again(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    units = {f"steam-card:v1:76561198000000001:{n}": "steam-set" for n in range(1, 10_001)}
    store.добавить_единицы("steam-set", tuple(units))
    last = next(reversed(units))
    order = _заказ("FunPay", "old", "steam-set", СостояниеЗаказа.ОПЛАЧЕН)
    store.зарезервировать_точные_единицы(order, "old-hold", (last,))
    store.освободить_резерв("old-hold", подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН)
    assert read_model.прочитать_состояния_единиц(path, units) == dict.fromkeys(units, "available")

    next_order = _заказ("Playerok", "new", "steam-set", СостояниеЗаказа.ОПЛАЧЕН)
    store.зарезервировать_точные_единицы(next_order, "new-hold", (last,))
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state='available', reservation_id=NULL, "
            "order_platform=NULL, order_id=NULL WHERE unit_id=?", (last,),
        )
    first = next(iter(units))
    assert read_model.прочитать_состояния_единиц(path, {first: "steam-set"}) == {first: "available"}
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        read_model.прочитать_состояния_единиц(path, units)


def test_review_queue_recognizes_normalized_playerok_events_without_exposing_payload(tmp_path):
    from services.playerok_event_adapter import нормализовать_playerok_событие
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    event = нормализовать_playerok_событие({
        "deal_id": "deal-42", "event_type": "DEAL_ROLLED_BACK", "status": "rolled_back",
        "item_id": "private-item", "sets": 5,
    })
    assert store.принять_событие(event)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE marketplace_events SET state='manual_review'")
        db.execute("INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state) "
                   "VALUES('Playerok','other','item_paid:secret-token','other-key','deal-43','manual_review')")
    result = read_model.прочитать_события_на_проверке(path, "Playerok")
    assert [row["тип"] for row in result["события"]] == ["unknown", "deal_rolled_back:rolled_back"]
    assert "private-item" not in repr(result) and "secret-token" not in repr(result)


def _заказ(platform, order_id, product_id, state, quantity=1):
    return Заказ(
        platform, order_id, product_id, quantity, state, f"idempotency:{platform}:{order_id}",
    )


def test_read_only_orders_view_sorts_filters_and_caps_results(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    for order in (
        _заказ("Playerok", "p-2", "product-b", СостояниеЗаказа.ОПЛАЧЕН, 2),
        _заказ("FunPay", "f-1", "product-a", СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА),
        _заказ("Playerok", "p-1", "product-a", СостояниеЗаказа.ОПЛАЧЕН),
    ):
        assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)

    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE audit_log SET created_at = '2024-01-01T00:00:00Z'")
    all_orders = прочитать_снимки_заказов(path, лимит=2)
    filtered = прочитать_снимки_заказов(
        path, площадка="Playerok", состояние="paid", лимит=10,
    )

    assert [(row.площадка, row.заказ_id) for row in all_orders] == [
        ("FunPay", "f-1"), ("Playerok", "p-1"),
    ]
    assert [(row.площадка, row.заказ_id) for row in filtered] == [
        ("Playerok", "p-1"), ("Playerok", "p-2"),
    ]
    assert filtered[1].количество == 2
    assert filtered[1].состояние == "paid"
    assert filtered[1].ревизия == 1
    assert not hasattr(filtered[0], "ключ_идемпотентности")


def test_order_limit_prefers_latest_snapshot_update_over_order_id(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    for order_id in ("f-1", "f-9"):
        assert store.сохранить_снимок_заказа(
            _заказ("FunPay", order_id, "product", СостояниеЗаказа.ОПЛАЧЕН),
            ожидаемая_ревизия=None,
        )
    assert store.сохранить_снимок_заказа(
        _заказ("FunPay", "f-9", "product", СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА),
        ожидаемая_ревизия=1,
    )
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE audit_log SET created_at = '2024-01-01T00:00:00Z'")
        connection.execute(
            "UPDATE audit_log SET created_at = '2024-01-02T00:00:00Z' "
            "WHERE action = 'marketplace_snapshot_updated'"
        )

    orders = прочитать_снимки_заказов(path, лимит=1)

    assert [(row.заказ_id, row.обновлено) for row in orders] == [("f-9", 1704153600)]


def test_orders_read_model_distinguishes_missing_database_from_empty_database(tmp_path):
    missing = tmp_path / "missing.sqlite3"
    assert прочитать_снимки_заказов(missing) is None

    empty_path = tmp_path / "empty.sqlite3"
    SQLiteТорговоеХранилище(empty_path)
    assert прочитать_снимки_заказов(empty_path) == ()


def test_queue_read_model_does_not_create_missing_database_and_rejects_unknown_source(tmp_path):
    path = tmp_path / "missing-queue.sqlite3"

    assert прочитать_сводку_очереди(path) is None
    assert not path.exists()
    with pytest.raises(ValueError, match="Источник очереди"):
        прочитать_сводку_очереди(path, [])
    assert not path.exists()


def test_order_summary_counts_only_in_progress_core_states_and_is_read_only(tmp_path):
    path = tmp_path / "core-order-summary.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    states = (
        СостояниеЗаказа.НОВЫЙ,
        СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ,
        СостояниеЗаказа.ОПЛАЧЕН,
        СостояниеЗаказа.В_ОБРАБОТКЕ,
        СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
        СостояниеЗаказа.ВЫДАЁТСЯ,
        СостояниеЗаказа.ВЫДАН,
        СостояниеЗаказа.ЗАВЕРШЁН,
        СостояниеЗаказа.ОТМЕНЁН,
        СостояниеЗаказа.ВОЗВРАТ,
        СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
        СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА,
    )
    for index, state in enumerate(states):
        assert store.сохранить_снимок_заказа(
            _заказ("Playerok", f"private-order-{index}", "private-product", state),
            ожидаемая_ревизия=None,
        )
    before = path.read_bytes()

    summary = прочитать_сводку_заказов(path)

    assert summary == {
        "всего": len(states),
        "в_работе": 4,
        "ручная_проверка": 1,
        "выдача_не_подтверждена": 1,
    }
    assert "private-order" not in repr(summary)
    assert "private-product" not in repr(summary)
    assert path.read_bytes() == before


def test_in_progress_filter_matches_core_summary_before_limit(tmp_path):
    from services.trading_core import ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ

    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        for index, state in enumerate(СостояниеЗаказа):
            assert store.сохранить_снимок_заказа(
                _заказ("Playerok", f"p-{index}", "set", state), ожидаемая_ревизия=None,
            )
    before = path.read_bytes()
    rows = прочитать_снимки_заказов(path, состояние=ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ, лимит=100)
    assert {row.состояние for row in rows} == {"paid", "processing", "reserved", "sending"}
    assert len(rows) == прочитать_сводку_заказов(path)["в_работе"]
    assert len(прочитать_снимки_заказов(path, состояние=ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ, лимит=1)) == 1
    assert path.read_bytes() == before


def test_order_summary_distinguishes_missing_from_empty_database(tmp_path):
    missing = tmp_path / "missing-order-summary.sqlite3"
    assert прочитать_сводку_заказов(missing) is None
    assert not missing.exists()

    empty = tmp_path / "empty-order-summary.sqlite3"
    SQLiteТорговоеХранилище(empty)
    assert прочитать_сводку_заказов(empty) == {
        "всего": 0,
        "в_работе": 0,
        "ручная_проверка": 0,
        "выдача_не_подтверждена": 0,
    }


def test_read_only_order_history_is_exact_bounded_and_excludes_audit_details(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order = _заказ("Playerok", "deal-1", "sku-1", СостояниеЗаказа.НОВЫЙ)
    assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    with sqlite3.connect(path) as connection:
        connection.executemany(
            """INSERT INTO audit_log(order_platform, order_id, action, details_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            [
                ("Playerok", "deal-1", "delivery_confirmed", '{"private":"secret-a"}', "2026-01-01T00:00:00Z"),
                ("Playerok", "deal-1", "unknown_sensitive_action", '{"private":"secret-b"}', "2026-01-02T00:00:00Z"),
                ("playerok", "deal-1", "delivery_confirmed", '{"private":"secret-c"}', "2026-01-03T00:00:00Z"),
            ],
        )
    before = path.read_bytes()

    rows = прочитать_историю_заказа(path, "Playerok", "deal-1", лимит=2)
    exact_case_rows = прочитать_историю_заказа(path, "playerok", "deal-1")

    assert [(row.дата_время, row.действие) for row in rows] == [
        ("2026-01-01T00:00:00Z", "Выдача подтверждена"),
        ("2026-01-02T00:00:00Z", "Системное событие"),
    ]
    assert [(row.дата_время, row.действие) for row in exact_case_rows] == [
        ("2026-01-03T00:00:00Z", "Выдача подтверждена"),
    ]
    assert "secret-a" not in repr(rows)
    assert "secret-b" not in repr(rows)
    assert "secret-c" not in repr(exact_case_rows)
    assert path.read_bytes() == before


def test_order_history_distinguishes_missing_and_empty_database(tmp_path):
    missing = tmp_path / "missing-history.sqlite3"
    assert прочитать_историю_заказа(missing, "Playerok", "deal-1") is None

    empty = tmp_path / "empty-history.sqlite3"
    SQLiteТорговоеХранилище(empty)
    assert прочитать_историю_заказа(empty, "Playerok", "deal-1") == ()


def test_warehouse_history_is_bounded_and_exposes_only_allowlisted_audit_fields(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as connection:
        connection.executemany(
            """INSERT INTO audit_log(order_platform, order_id, action, details_json, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            [
                ("supplier", "receipt-1", "supplier_stock_received",
                 '{"product_id":"sku-1","quantity":3,"unit_ids":["secret-unit"]}',
                 "2026-01-01T00:00:00Z"),
                ("FunPay", "order-1", "reservation_created",
                 '{"product_id":"sku-1","quantity":2,"reservation_id":"secret-reserve"}',
                 "2026-01-02T00:00:00Z"),
                ("FunPay", "order-1", "unsupported_action", '{"secret":"private"}',
                 "2026-01-03T00:00:00Z"),
            ],
        )
    before = path.read_bytes()

    rows = прочитать_историю_операций_склада(path, лимит=1)

    assert [(row.дата_время, row.действие, row.товар_id, row.количество) for row in rows] == [
        ("2026-01-02T00:00:00Z", "Товар зарезервирован", "sku-1", 2),
    ]
    assert "secret" not in repr(rows)
    assert прочитать_историю_операций_склада(path, лимит=10)[0].действие == "Поступление на склад"
    assert path.read_bytes() == before


def test_warehouse_history_distinguishes_missing_and_empty_database(tmp_path):
    reader = прочитать_историю_операций_склада
    assert reader(tmp_path / "missing-history.sqlite3") is None
    path = tmp_path / "empty-history.sqlite3"
    SQLiteТорговоеХранилище(path)
    assert reader(path) == ()


def test_warehouse_history_includes_direct_stock_additions_without_unit_ids(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("direct-sku", ("private-unit-id",))

    rows = прочитать_историю_операций_склада(path)

    assert [(row.действие, row.товар_id, row.количество) for row in rows] == [
        ("Товар добавлен на склад", "direct-sku", 1),
    ]
    assert "private-unit-id" not in repr(rows)


@pytest.mark.parametrize("limit", [0, -1, 51, True, "5"])
def test_order_history_rejects_invalid_limit_before_opening_database(tmp_path, limit):
    with pytest.raises(ValueError, match="Лимит истории"):
        прочитать_историю_заказа(
            tmp_path / "not-created.sqlite3", "Playerok", "deal-1", лимит=limit,
        )


def test_orders_read_model_rejects_unconfirmed_schema_without_migration(tmp_path):
    path = tmp_path / "future.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 999")

    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_снимки_заказов(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 999


@pytest.mark.parametrize("limit", [0, -1, 101, True, "10"])
def test_orders_read_model_rejects_invalid_limit_before_opening_database(tmp_path, limit):
    with pytest.raises(ValueError):
        прочитать_снимки_заказов(tmp_path / "not-created.sqlite3", лимит=limit)


def test_orders_read_model_rejects_unknown_state_before_opening_database(tmp_path):
    with pytest.raises(ValueError, match="неизвестен"):
        прочитать_снимки_заказов(
            tmp_path / "not-created.sqlite3", состояние="unknown",
        )


def test_warehouse_read_model_returns_per_product_counts_without_unit_ids(tmp_path):
    reader = getattr(read_model, "прочитать_остатки_склада", None)
    assert callable(reader), "The read-only per-product inventory reader is missing"

    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("product-b", ("private-unit-b",))
    store.добавить_единицы(
        "product-a",
        ("private-a-1", "private-a-2", "private-a-3", "private-a-4"),
    )
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state = 'reserved' WHERE unit_id = ?",
            ("private-a-2",),
        )
        connection.execute(
            "UPDATE inventory_units SET state = 'consumed' WHERE unit_id = ?",
            ("private-a-3",),
        )
        connection.execute(
            "UPDATE inventory_units SET state = 'manual_review' WHERE unit_id = ?",
            ("private-a-4",),
        )
    before = path.read_bytes()

    rows = reader(path)

    assert [
        (row.товар_id, row.доступно, row.зарезервировано, row.использовано, row.ручная_проверка)
        for row in rows
    ] == [
        ("product-a", 1, 1, 1, 1),
        ("product-b", 1, 0, 0, 0),
    ]
    assert all(not hasattr(row, "unit_id") for row in rows)
    assert all("private-" not in repr(row) for row in rows)
    assert path.read_bytes() == before


def test_warehouse_read_model_distinguishes_missing_database_from_empty_database(tmp_path):
    reader = getattr(read_model, "прочитать_остатки_склада", None)
    assert callable(reader)
    assert reader(tmp_path / "missing.sqlite3") is None

    path = tmp_path / "empty.sqlite3"
    SQLiteТорговоеХранилище(path)
    assert reader(path) == ()


@pytest.mark.parametrize("limit", [0, -1, 101, True, "10"])
def test_warehouse_read_model_rejects_invalid_limit_before_opening_database(tmp_path, limit):
    reader = getattr(read_model, "прочитать_остатки_склада", None)
    assert callable(reader)
    with pytest.raises(ValueError):
        reader(tmp_path / "not-created.sqlite3", лимит=limit)


def test_warehouse_read_model_rejects_unknown_state_without_writing_database(tmp_path):
    reader = getattr(read_model, "прочитать_остатки_склада", None)
    assert callable(reader)
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("product-a", ("unit-a",))
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute("UPDATE inventory_units SET state = 'unknown'")
    before = path.read_bytes()

    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        reader(path)

    assert path.read_bytes() == before
