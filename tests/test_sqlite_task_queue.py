from dataclasses import replace

from services.sqlite_task_queue import SQLiteОчередьЗадач, отправить_после_сбоя
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import ТорговоеСобытие


def task(event_id="task-1", *, source="core-task"):
    return ТорговоеСобытие(source, event_id, "reconcile_order", f"key-{event_id}", "order-1")


def test_sqlite_queue_implements_durable_event_bus_publish_contract(tmp_path):
    from services.trading_core import ШинаСобытий

    queue = SQLiteОчередьЗадач(SQLiteТорговоеХранилище(tmp_path / "events.sqlite"))
    event = task("published-event")

    assert isinstance(queue, ШинаСобытий)
    assert queue.опубликовать(event) is True
    assert queue.опубликовать(event) is False
    (claimed,) = queue.забрать()
    assert claimed.идентификатор == event.идентификатор
    assert queue.завершить(claimed) is True


def test_durable_queue_deduplicates_task_and_claim_token_fences_ack(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite", clock=lambda: now[0])
    queue = SQLiteОчередьЗадач(store)

    assert queue.поставить(task()) is True
    reopened = SQLiteОчередьЗадач(
        SQLiteТорговоеХранилище(tmp_path / "shop.sqlite", clock=lambda: now[0])
    )
    assert reopened.поставить(task()) is False
    claim, = reopened.забрать(lease_seconds=5)
    assert claim.claim_token
    assert reopened.завершить(claim) is True
    assert reopened.завершить(claim) is False

    assert queue.поставить(task("task-2")) is True
    old_claim, = queue.забрать(lease_seconds=5)
    now[0] += 6
    assert queue.восстановить_истёкшие() == 1
    new_claim, = queue.забрать(lease_seconds=5)
    assert old_claim.идентификатор == new_claim.идентификатор
    assert old_claim.claim_token != new_claim.claim_token
    assert queue.завершить(old_claim) is False
    assert queue.завершить(new_claim) is True


def test_durable_queue_defers_retry_without_losing_idempotency(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite")
    queue = SQLiteОчередьЗадач(store, retry_base_seconds=0, retry_max_seconds=0)
    assert queue.поставить(task()) is True
    claim, = queue.забрать()

    assert queue.отложить(claim) is True
    assert queue.поставить(task()) is False
    retry, = queue.забрать()
    assert retry.идентификатор == claim.идентификатор
    assert retry.claim_token != claim.claim_token
    assert queue.завершить(retry) is True


def test_durable_queue_persists_exponential_retry_schedule_and_attempt_count(tmp_path):
    now = [100.0]
    path = tmp_path / "scheduled.sqlite"
    store = SQLiteТорговоеХранилище(path, clock=lambda: now[0])
    queue = SQLiteОчередьЗадач(
        store, retry_base_seconds=2, retry_max_seconds=5,
    )
    assert queue.поставить(task()) is True

    first, = queue.забрать()
    assert first.попытка == 1
    assert queue.отложить(first) is True
    reopened = SQLiteОчередьЗадач(
        SQLiteТорговоеХранилище(path, clock=lambda: now[0]),
        retry_base_seconds=2,
        retry_max_seconds=5,
    )
    assert reopened.забрать() == ()

    now[0] = 101.99
    assert reopened.забрать() == ()
    now[0] = 102.0
    second, = reopened.забрать()
    assert second.попытка == 2
    assert reopened.отложить(second) is True
    now[0] = 105.99
    assert reopened.забрать() == ()
    now[0] = 106.0
    third, = reopened.забрать()
    assert third.попытка == 3
    assert reopened.отложить(third) is True
    now[0] = 110.99
    assert reopened.забрать() == ()
    now[0] = 111.0
    capped, = reopened.забрать()
    assert capped.попытка == 4
    assert reopened.завершить(capped) is True


def test_queue_rejects_task_from_other_namespace(tmp_path):
    queue = SQLiteОчередьЗадач(SQLiteТорговоеХранилище(tmp_path / "shop.sqlite"), namespace="core-task")

    try:
        queue.поставить(task(source="external"))
    except ValueError as exc:
        assert "пространству" in str(exc)
    else:
        raise AssertionError("queue must reject tasks outside its namespace")


def test_queue_can_send_claim_to_manual_review_without_requeue(tmp_path):
    queue = SQLiteОчередьЗадач(SQLiteТорговоеХранилище(tmp_path / "shop.sqlite"))
    assert queue.поставить(task()) is True
    claim, = queue.забрать()

    assert queue.отправить_на_проверку(claim) is True
    assert queue.забрать() == ()


def test_queue_read_only_summary_counts_states_without_exposing_event_data(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "summary.sqlite", clock=lambda: now[0])
    queue = SQLiteОчередьЗадач(store, namespace="FunPay")
    queue.поставить(task("retry", source="FunPay"))
    retry_queue = SQLiteОчередьЗадач(store, namespace="FunPay", retry_base_seconds=10)
    processing, = retry_queue.забрать()
    assert retry_queue.отложить(processing) is True
    queue.поставить(task("ready", source="FunPay"))
    queued, = queue.забрать()
    assert queue.отправить_на_проверку(queued) is True
    queue.поставить(task("still-ready", source="FunPay"))
    queued, = queue.забрать()
    assert queue.отправить_на_проверку(queued) is True
    queue.поставить(task("processing", source="FunPay"))
    queue.забрать()
    queue.поставить(task("done", source="FunPay"))
    completed, = queue.забрать()
    assert queue.завершить(completed)
    other = SQLiteОчередьЗадач(store, namespace="Playerok")
    other.поставить(task("other-source", source="Playerok"))

    summary = queue.сводка()
    assert summary == {
        "готово": 0, "отложено": 1, "обрабатывается": 1,
        "ручная_проверка": 2, "завершено": 1,
    }
    assert set(summary) == {"готово", "отложено", "обрабатывается", "ручная_проверка", "завершено"}


def test_retry_limit_cannot_move_a_lost_claim(tmp_path):
    queue = SQLiteОчередьЗадач(SQLiteТорговоеХранилище(tmp_path / "core.sqlite3"))
    queue.поставить(task())
    claim, = queue.забрать()
    stale = replace(claim, claim_token="stale-token", попытка=8)
    assert отправить_после_сбоя(queue, stale) is False
    assert queue.сводка()["обрабатывается"] == 1
    assert queue.завершить(claim) is True


def test_retry_limit_records_safe_reason_for_review(tmp_path):
    import sqlite3
    from services.sqlite_trading_read_model import прочитать_события_на_проверке

    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    queue = SQLiteОчередьЗадач(store, namespace="FunPay")
    queue.поставить(task("event", source="FunPay"))
    with sqlite3.connect(path) as db:
        db.execute("UPDATE marketplace_events SET attempt_count=7")
    claim, = queue.забрать()
    assert claim.попытка == 8
    assert отправить_после_сбоя(queue, claim)
    row, = прочитать_события_на_проверке(path, "FunPay")["события"]
    assert row["причина"] == "retry_exhausted"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE audit_log SET details_json=? WHERE action='marketplace_event_manual_review'",
                   ('{"reason":"private-secret"}',))
    row, = прочитать_события_на_проверке(path, "FunPay")["события"]
    assert row["причина"] is None and "private-secret" not in repr(row)
