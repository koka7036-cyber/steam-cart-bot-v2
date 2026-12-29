"""Контракт пошагового магазина на SQLite в памяти."""
import sqlite3
from contextlib import closing

import pytest

from services.shop_sandbox_playground import replay_playground


def action(kind, platform="FunPay", identity="1", **fields):
    return {"type": kind, "platform": platform, "id": identity, **fields}


def stock(quantity):
    return {"type": "stock", "quantity": quantity}


@pytest.mark.parametrize("platform", ["FunPay", "Playerok"])
def test_market_api_error_preserves_pending_order_through_restart(platform):
    actions = [stock(1), action("order", platform, quantity=1), action("process", platform),
               action("pay", platform), action("api_error", platform)]
    failed = replay_playground(actions)
    assert failed["stock"] == {"available": 1, "reserved": 0, "consumed": 0, "manual_review": 0}
    assert "ошибка API площадки" in failed["steps"][-1]
    recovered = replay_playground(actions + [action("restart", platform), action("process", platform),
                                             action("repeat", platform), action("process", platform)])
    assert recovered["stock"]["consumed"] == 1
    assert recovered["orders"][0]["status"] == "Выдан"
    assert "Повтор проигнорирован" in recovered["steps"][-1]


def test_order_paid_repeat_and_platform_isolation():
    actions = [stock(3), action("order", quantity=2), action("process"), action("pay"),
               action("process"), action("repeat"), action("process"),
               action("order", "Playerok", quantity=1), action("process", "Playerok"),
               action("pay", "Playerok"), action("process", "Playerok")]
    result = replay_playground(actions)
    assert result == replay_playground(actions)
    assert result["stock"] == {"available": 0, "reserved": 0, "consumed": 3, "manual_review": 0}
    assert [row["status"] for row in result["orders"]] == ["Выдан", "Выдан"]
    assert "Повтор проигнорирован" in result["steps"][6]


def test_shortage_timeout_and_replenishment():
    result = replay_playground([action("order", quantity=2), action("process"), action("pay"),
                                action("timeout"), action("process"), stock(2), action("process")])
    assert "таймаут" in result["steps"][3]
    assert "Недостаточно товара" in result["steps"][4]
    assert result["stock"]["consumed"] == 2
    assert result["orders"][0]["status"] == "Выдан"


def test_unknown_is_preserved_after_restart_and_replay():
    result = replay_playground([stock(2), action("order", quantity=2), action("process"),
                                action("pay"), action("unknown"), action("process"),
                                action("restart"), action("repeat"), action("process")])
    assert result["stock"] == {"available": 0, "reserved": 0, "consumed": 0, "manual_review": 2}
    assert result["orders"][0]["status"] == "Выдача не подтверждена"
    assert "Повтор проигнорирован" in result["steps"][-1]


@pytest.mark.parametrize("resolution,stock_state,status", [
    ("reconcile_delivered", {"available": 0, "reserved": 0, "consumed": 2, "manual_review": 0}, "Выдан"),
    ("reconcile_failed", {"available": 0, "reserved": 0, "consumed": 0, "manual_review": 2}, "Ручная проверка"),
])
def test_unknown_can_be_reconciled_without_another_delivery(resolution, stock_state, status):
    actions = [stock(2), action("order", "Playerok", quantity=2), action("process", "Playerok"),
               action("pay", "Playerok"), action("unknown", "Playerok"), action("process", "Playerok"),
               action("restart", "Playerok"), action(resolution, "FunPay"), action(resolution, "Playerok"),
               action(resolution, "Playerok"), action("repeat", "Playerok"), action("process", "Playerok")]
    result = replay_playground(actions)
    assert result["stock"] == stock_state
    assert result["orders"][0]["status"] == status
    assert "нет подтверждённой" in result["steps"][7]
    assert "нет подтверждённой" in result["steps"][9]
    assert result == replay_playground(actions)


def test_failed_payment_can_be_retried_without_duplicate_delivery():
    result = replay_playground([stock(2), action("order", quantity=2), action("process"),
                                action("payment_fail"), action("process"), action("restart"),
                                action("pay"), action("process"), action("repeat"), action("process")])
    assert "Оплата не прошла" in result["steps"][4]
    assert result["stock"] == {"available": 0, "reserved": 0, "consumed": 2, "manual_review": 0}
    assert result["orders"][0]["status"] == "Выдан"
    assert "Повтор проигнорирован" in result["steps"][-1]


def test_payment_gateway_failure_and_retry_are_isolated_per_market():
    result = replay_playground([stock(2), action("order", quantity=1), action("process"),
                                action("order", "Playerok", quantity=1), action("process", "Playerok"),
                                action("payment_fail"), action("process"), action("pay", "Playerok"),
                                action("process", "Playerok")])
    assert result["stock"]["available"] == 1
    assert result["stock"]["consumed"] == 1
    assert "Оплата не прошла" in result["steps"][6]


def test_payment_retry_after_snapshot_restores_gateway_state():
    result = replay_playground([stock(1), action("order", quantity=1), action("process"),
                                {"type": "backup"}, action("payment_fail"), action("process"),
                                {"type": "restore"}, action("pay"), action("process")])
    assert "восстановлены" in result["steps"][6]
    assert result["stock"]["consumed"] == 1


def test_backup_restore_recovers_queue_and_inventory_without_duplicate_delivery():
    result = replay_playground([stock(2), action("order", quantity=2), action("process"), {"type": "backup"},
                                action("pay"), {"type": "restore"}, action("process"), action("pay"),
                                action("process"), action("repeat"), action("process"), {"type": "restore"}])
    assert result["stock"] == {"available": 0, "reserved": 0, "consumed": 2, "manual_review": 0}
    assert result["orders"][0]["status"] == "Выдан"
    assert "восстановлены" in result["steps"][5]
    assert "Повтор проигнорирован" in result["steps"][10]
    assert "ручная сверка" in result["steps"][11]


def test_restore_refuses_after_unknown_delivery_attempt():
    result = replay_playground([stock(1), action("order", quantity=1), action("process"), {"type": "backup"},
                                action("pay"), action("unknown"), action("process"), {"type": "restore"}])
    assert result["stock"]["manual_review"] == 1
    assert result["orders"][0]["status"] == "Выдача не подтверждена"
    assert "ручная сверка" in result["steps"][-1]


def test_failed_update_keeps_live_state_and_restore_requires_backup():
    result = replay_playground([{"type": "restore"}, stock(2), action("order", quantity=2),
                                action("process"), action("pay"), action("process"),
                                {"type": "update_failure"}, action("repeat"), action("process")])
    assert "нет резервной копии" in result["steps"][0]
    assert "обновления" in result["steps"][6].lower()
    assert result["stock"]["consumed"] == 2
    assert result["orders"][0]["status"] == "Выдан"
    assert "Повтор проигнорирован" in result["steps"][-1]


def test_failed_update_preserves_uncertain_delivery_through_restart(monkeypatch):
    import services.shop_sandbox_playground as playground

    statements = []
    snapshot = playground._snapshot_database

    def traced_snapshot(store):
        connection = snapshot(store)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(playground, "_snapshot_database", traced_snapshot)
    result = replay_playground([stock(2), action("order", quantity=2), action("process"),
                                action("pay"), action("unknown"), action("process"),
                                {"type": "update_failure"}, action("restart"),
                                action("repeat"), action("process"), action("reconcile_delivered")])
    assert any("UPDATE inventory_units" in statement for statement in statements)
    assert "ROLLBACK" in statements
    assert result["stock"] == {"available": 0, "reserved": 0, "consumed": 2, "manual_review": 0}
    assert result["orders"][0]["status"] == "Выдан"
    assert "Повтор проигнорирован" in result["steps"][-2]
    assert "без повторной отправки" in result["steps"][-1]


def test_cancel_before_payment_and_late_refund_do_not_restore_consumed():
    cancelled = replay_playground([stock(2), action("order", quantity=2), action("process"),
                                  action("cancel"), action("process")])
    assert cancelled["stock"]["available"] == 2
    assert cancelled["orders"][0]["status"] == "Отменён"
    refunded = replay_playground([stock(2), action("order", quantity=2), action("process"),
                                 action("pay"), action("process"), action("refund"), action("process")])
    assert refunded["stock"]["consumed"] == 2
    assert "Требуется ручная проверка" in refunded["steps"][-1]


@pytest.mark.parametrize("platform", ["FunPay", "Playerok"])
@pytest.mark.parametrize("terminal", ["cancel", "refund"])
def test_late_payment_after_terminal_event_never_delivers(platform, terminal):
    result = replay_playground([stock(1), action("order", platform, quantity=1), action("process", platform),
                                action("pay", platform), action(terminal, platform),
                                action("process_latest", platform), action("restart", platform),
                                action("process", platform)])
    assert result["stock"] == {"available": 1, "reserved": 0, "consumed": 0, "manual_review": 0}
    assert "ручная проверка" in result["steps"][-1].lower()


def test_late_pending_event_does_not_repeat_delivery():
    result = replay_playground([stock(1), action("order", quantity=1), action("pay"),
                                action("process_latest"), action("process")])
    assert result["stock"]["consumed"] == 1
    assert result["orders"][0]["status"] == "Выдан"
    assert "ручная проверка" in result["steps"][-1].lower()


def test_late_pending_event_does_not_reopen_cancelled_order():
    result = replay_playground([stock(1), action("order", quantity=1), action("cancel"),
                                action("process_latest"), action("process")])
    assert result["orders"][0]["status"] == "Отменён"
    assert result["stock"]["available"] == 1
    assert "ручная проверка" in result["steps"][-1].lower()


@pytest.mark.parametrize("bad", [
    None, {}, [None], [stock(True)], [stock(0)], [stock(21)], [{"type": "stock", "quantity": 1, "extra": 1}],
    [action("order", quantity=False)], [action("order", quantity=6)], [action("pay", identity="01")],
    [action("pay", platform="Other")], [action("missing")], [action("pay", extra=1)], [stock(1)] * 101,
    [{"type": "backup", "platform": "FunPay"}], [{"type": "restore", "path": "anything"}],
])
def test_invalid_input_rejected(bad):
    with pytest.raises(ValueError):
        replay_playground(bad)


def test_invalid_transitions_are_visible_and_do_not_create_stock_or_orders():
    result = replay_playground([action("pay"), action("repeat"), action("order", quantity=1),
                                action("order", quantity=2), action("cancel"), action("pay")])
    assert len(result["steps"]) == 6
    assert result["stock"]["consumed"] == 0
    assert len(result["orders"]) == 1
    assert result["orders"][0]["quantity"] == 1
    assert "переход недоступен" in result["steps"][-1]


def test_only_memory_databases_are_opened(monkeypatch):
    connect = sqlite3.connect

    def memory_only(database, *args, **kwargs):
        assert database == ":memory:" or (isinstance(database, str) and "mode=memory" in database)
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", memory_only)
    replay_playground([stock(1), action("order", quantity=1), action("process"), action("restart")])

@pytest.mark.parametrize("platform", ["FunPay", "Playerok"])
@pytest.mark.parametrize("resolution,expected", [("reconcile_delivered", "Выдан"), ("reconcile_failed", "Ручная проверка")])
def test_process_crash_during_delivery_requires_recovery_before_reconciliation(monkeypatch, platform, resolution, expected):
    import services.shop_sandbox_playground as playground

    observed = []
    restore = playground._store_from_snapshot

    def inspect_recovery(backup):
        observed.append(backup.execute("SELECT state FROM delivery_attempts").fetchall())
        store = restore(backup)
        with closing(store._подключиться()) as db:
            observed.append([tuple(row) for row in db.execute("SELECT state FROM delivery_attempts")])
        return store

    monkeypatch.setattr(playground, "_store_from_snapshot", inspect_recovery)
    actions = [stock(2), action("order", platform, quantity=2), action("process", platform),
               action("pay", platform), action("crash", platform), action("process", platform),
               action("repeat", platform), action("process", platform), action("restart", platform),
               action("repeat", platform), action("process", platform), action(resolution, platform)]
    result = replay_playground(actions)
    assert observed == [[("sending",)], [("unknown",)]]
    assert "остановлен" in result["steps"][5]
    assert "перезапустите" in result["steps"][6].lower()
    assert "ручную проверку" in result["steps"][8]
    assert result["orders"][0]["status"] == expected
    assert result["stock"]["consumed"] == (2 if resolution == "reconcile_delivered" else 0)
    assert result["stock"]["manual_review"] == (0 if resolution == "reconcile_delivered" else 2)
