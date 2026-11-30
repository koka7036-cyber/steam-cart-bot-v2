from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import ТорговоеСобытие


def task(event_id="task-1", *, source="core-task"):
    return ТорговоеСобытие(source, event_id, "reconcile_order", f"key-{event_id}", "order-1")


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
    queue = SQLiteОчередьЗадач(store)
    assert queue.поставить(task()) is True
    claim, = queue.забрать()

    assert queue.отложить(claim) is True
    assert queue.поставить(task()) is False
    retry, = queue.забрать()
    assert retry.идентификатор == claim.идентификатор
    assert retry.claim_token != claim.claim_token
    assert queue.завершить(retry) is True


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
