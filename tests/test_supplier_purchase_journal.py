from dataclasses import replace
import sqlite3
import threading

import pytest

from supplier_purchase import СостояниеЗакупки, собрать_план_закупки
from supplier_purchase_journal import (
    КонфликтЗакупки,
    SQLiteЖурналЗакупок,
    СостояниеЖурналаЗакупок,
    действие_восстановления_из_журнала,
)


def plan(**changes):
    values = {
        "ключ_идемпотентности": "shop-order_0001",
        "товар_id": 42,
        "количество": 2,
        "цена_единицы_коп": 19900,
        "доступно": 5,
        "максимум_итого_коп": 39800,
        "client_order_id": "local-0001",
    }
    values.update(changes)
    return собрать_план_закупки(**values)


def test_journal_persists_exact_operation_before_network_and_recovers_after_restart(tmp_path):
    now = [100.0]
    path = tmp_path / "littlefox-journal.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    saved = journal.зарегистрировать(plan())
    assert saved.состояние is СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА
    assert journal.получить_план(saved.ключ_идемпотентности) == plan()

    now[0] = 125.0
    assert journal.обновить(saved.ключ_идемпотентности, состояние=СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ)
    reopened = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    restored = reopened.получить(saved.ключ_идемпотентности)
    assert restored.состояние is СостояниеЖурналаЗакупок.ВОССТАНАВЛИВАЕТСЯ
    assert restored.обновлено_в == 125.0
    assert reopened.получить_план(saved.ключ_идемпотентности) == plan()
    instruction = действие_восстановления_из_журнала(reopened, saved.ключ_идемпотентности)
    assert instruction.метод == "POST"
    assert instruction.ключ_идемпотентности == saved.ключ_идемпотентности
    assert instruction.тело == plan().тело

    assert reopened.обновить(
        saved.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
        заказ_id="LF-ORDER-1",
    )
    instruction = действие_восстановления_из_журнала(reopened, saved.ключ_идемпотентности)
    assert (instruction.метод, instruction.заказ_id, instruction.минимальный_интервал_сек) == (
        "GET", "LF-ORDER-1", 5,
    )


def test_journal_exact_replay_is_idempotent_but_key_rebinding_fails_closed(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    first = journal.зарегистрировать(plan())
    replay = journal.зарегистрировать(plan())
    assert replay == first
    assert journal.количество() == 1
    with pytest.raises(КонфликтЗакупки) as error:
        journal.зарегистрировать(plan(количество=1, максимум_итого_коп=19900))
    assert "local-0001" not in str(error.value)
    assert journal.количество() == 1


def test_journal_revalidates_plan_instead_of_trusting_dataclass_flags(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    forged = replace(plan(), режим="live", закупка_разрешена=True)
    with pytest.raises(ValueError, match="повторную проверку"):
        journal.зарегистрировать(forged)
    assert journal.количество() == 0


def test_journal_rejects_terminal_regression_and_provider_order_rebinding(tmp_path):
    journal = SQLiteЖурналЗакупок(tmp_path / "journal.sqlite")
    key = plan().ключ_идемпотентности
    journal.зарегистрировать(plan())
    assert journal.обновить(key, состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ, заказ_id="LF-ORDER-1")
    assert journal.обновить(key, состояние=СостояниеЗакупки.ВЫДАН)
    assert journal.обновить(key, состояние=СостояниеЗакупки.ВЫДАН) is False
    with pytest.raises(КонфликтЗакупки):
        journal.обновить(key, состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ)
    with pytest.raises(КонфликтЗакупки):
        journal.обновить(key, состояние=СостояниеЗакупки.ВЫДАН, заказ_id="LF-ORDER-2")


def test_journal_does_not_store_delivery_data_or_reveal_operation_ids(tmp_path):
    path = tmp_path / "journal.sqlite"
    journal = SQLiteЖурналЗакупок(path)
    saved = journal.зарегистрировать(plan())
    journal.обновить(saved.ключ_идемпотентности, состояние=СостояниеЗакупки.ВЫДАН, заказ_id="LF-ORDER-1")
    assert "shop-order_0001" not in repr(journal.получить(saved.ключ_идемпотентности))
    assert "LF-ORDER-1" not in repr(journal.получить(saved.ключ_идемпотентности))
    assert b"delivery_data" not in path.read_bytes()
    assert b"synthetic-secret" not in path.read_bytes()


def test_journal_refuses_to_initialize_nonempty_unversioned_database(tmp_path):
    path = tmp_path / "not-ours.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE unrelated(value TEXT)")
    with pytest.raises(ValueError, match="не является журналом"):
        SQLiteЖурналЗакупок(path)


def test_concurrent_exact_registration_creates_one_operation(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    journals = [SQLiteЖурналЗакупок(path), SQLiteЖурналЗакупок(path)]
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def register(journal):
        try:
            barrier.wait(timeout=2)
            results.append(journal.зарегистрировать(plan()))
        except Exception as exc:  # captured for assertion in the parent test
            errors.append(exc)

    workers = [threading.Thread(target=register, args=(journal,)) for journal in journals]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=5)
    assert all(not worker.is_alive() for worker in workers)
    assert errors == []
    assert len(results) == 2 and results[0] == results[1]
    assert journals[0].количество() == 1
