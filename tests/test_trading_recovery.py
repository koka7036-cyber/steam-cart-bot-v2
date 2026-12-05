import pytest

from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import ТорговоеСобытие
from services.trading_recovery import (
    ОшибкаВосстановленияТорговогоЯдра,
    МенеджерВосстановленияТорговогоЯдра,
)


def _событие(source: str, event_id: str) -> ТорговоеСобытие:
    return ТорговоеСобытие(source, event_id, "reconcile_order", f"key:{event_id}", "order")


def test_recovery_requires_explicit_confirmation_before_any_mutation(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite", clock=lambda: now[0])
    queue = SQLiteОчередьЗадач(store, namespace="FunPay")
    queue.поставить(_событие("FunPay", "event-1"))
    queue.забрать(lease_seconds=10)
    now[0] += 11
    calls = []
    recover_deliveries = store.восстановить_прерванные_выдачи
    recover_events = store.восстановить_прерванные_события
    store.восстановить_прерванные_выдачи = lambda: calls.append("deliveries") or recover_deliveries()
    store.восстановить_прерванные_события = (
        lambda *, источник=None: calls.append(f"events:{источник}")
        or recover_events(источник=источник)
    )

    recovery = МенеджерВосстановленияТорговогоЯдра(store, пространства=("FunPay",))
    with pytest.raises(ОшибкаВосстановленияТорговогоЯдра):
        recovery.восстановить_перед_запуском(старый_процесс_остановлен=False)

    assert calls == []
    assert queue.забрать() == ()


def test_recovery_orders_delivery_before_sorted_queue_leases_and_is_idempotent(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite", clock=lambda: now[0])
    queues = {
        name: SQLiteОчередьЗадач(store, namespace=name)
        for name in ("Playerok", "FunPay")
    }
    for name, queue in queues.items():
        queue.поставить(_событие(name, f"event:{name}"))
        queue.забрать(lease_seconds=10)
    now[0] += 11

    calls = []
    recover_deliveries = store.восстановить_прерванные_выдачи
    recover_events = store.восстановить_прерванные_события
    store.восстановить_прерванные_выдачи = lambda: calls.append("deliveries") or recover_deliveries()
    store.восстановить_прерванные_события = (
        lambda *, источник=None: calls.append(f"events:{источник}")
        or recover_events(источник=источник)
    )
    recovery = МенеджерВосстановленияТорговогоЯдра(
        store, пространства=("Playerok", "FunPay"),
    )

    report = recovery.восстановить_перед_запуском(старый_процесс_остановлен=True)

    assert calls == ["deliveries", "events:FunPay", "events:Playerok"]
    assert report.незавершённых_выдач_переведено_в_unknown == 0
    assert report.истёкших_событий == (("FunPay", 1), ("Playerok", 1))
    assert queues["FunPay"].сводка()["готово"] == 1
    assert queues["Playerok"].сводка()["готово"] == 1

    calls.clear()
    repeated = recovery.восстановить_перед_запуском(старый_процесс_остановлен=True)
    assert repeated.незавершённых_выдач_переведено_в_unknown == 0
    assert repeated.истёкших_событий == (("FunPay", 0), ("Playerok", 0))
    assert calls == ["deliveries", "events:FunPay", "events:Playerok"]


@pytest.mark.parametrize("value", [1, None, "да"])
def test_recovery_rejects_truthy_non_boolean_confirmation(tmp_path, value):
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite")
    recovery = МенеджерВосстановленияТорговогоЯдра(store, пространства=())

    with pytest.raises(ОшибкаВосстановленияТорговогоЯдра):
        recovery.восстановить_перед_запуском(старый_процесс_остановлен=value)
