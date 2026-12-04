from dataclasses import replace
import sqlite3
import threading

import pytest

from supplier_purchase import СостояниеЗакупки, собрать_план_закупки
from supplier_purchase_journal import (
    КонфликтЗакупки,
    ОжиданиеИнтервалаПовтора,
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



def create_v1_journal(path, *, state="recovering", updated_at=100.0):
    request = plan()
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE supplier_purchase_operations (
                idempotency_key TEXT PRIMARY KEY,
                product_id INTEGER NOT NULL CHECK(product_id > 0),
                quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 100),
                unit_price_kopeks INTEGER NOT NULL CHECK(unit_price_kopeks > 0),
                max_total_kopeks INTEGER NOT NULL CHECK(max_total_kopeks BETWEEN 1 AND 100000000),
                quoted_total_kopeks INTEGER NOT NULL CHECK(quoted_total_kopeks BETWEEN 1 AND 100000000),
                client_order_id TEXT,
                provider_order_id TEXT UNIQUE,
                state TEXT NOT NULL CHECK(state IN (
                    'prepared', 'processing', 'recovering', 'delivered', 'failed', 'refunded'
                )),
                updated_at REAL NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO supplier_purchase_operations (
                idempotency_key, product_id, quantity, unit_price_kopeks,
                max_total_kopeks, quoted_total_kopeks, client_order_id,
                provider_order_id, state, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                request.ключ_идемпотентности,
                request.товар_id,
                request.количество,
                request.цена_единицы_коп,
                request.максимум_итого_коп,
                request.итого_по_снимку_коп,
                request.тело_для_запроса()["client_order_id"],
                "LF-ORDER-1",
                state,
                updated_at,
            ),
        )
        connection.execute("PRAGMA user_version = 1")
    return request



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


def test_journal_persists_request_interval_and_exclusive_request_lease(tmp_path):
    now = [100.0]
    path = tmp_path / "request-lease.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    key = plan().ключ_идемпотентности
    journal.зарегистрировать(plan())

    token = journal.занять_попытку(key, минимальный_интервал_сек=0)
    with pytest.raises(КонфликтЗакупки, match="уже выполняется"):
        SQLiteЖурналЗакупок(path, clock=lambda: now[0]).занять_попытку(
            key, минимальный_интервал_сек=0,
        )
    assert journal.освободить_попытку(key, token)

    with pytest.raises(КонфликтЗакупки, match="интервал"):
        journal.занять_попытку(key, минимальный_интервал_сек=5)
    now[0] = 105.0
    reopened = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    token = reopened.занять_попытку(key, минимальный_интервал_сек=5)
    reopened.освободить_попытку(key, token)


def test_expired_request_lease_can_be_reclaimed_after_restart(tmp_path):
    now = [100.0]
    path = tmp_path / "expired-request-lease.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    key = plan().ключ_идемпотентности
    journal.зарегистрировать(plan())
    journal.занять_попытку(key, минимальный_интервал_сек=0, срок_аренды_сек=10)

    now[0] = 110.0
    reopened = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    token = reopened.занять_попытку(key, минимальный_интервал_сек=5, срок_аренды_сек=10)
    reopened.освободить_попытку(key, token)


def test_stale_request_owner_cannot_release_a_reclaimed_lease(tmp_path):
    now = [100.0]
    path = tmp_path / "fenced-request-lease.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    key = plan().ключ_идемпотентности
    journal.зарегистрировать(plan())
    old_token = journal.занять_попытку(key, минимальный_интервал_сек=0, срок_аренды_сек=5)
    now[0] = 105.0
    new_token = journal.занять_попытку(key, минимальный_интервал_сек=5, срок_аренды_сек=10)

    assert journal.освободить_попытку(key, old_token) is False
    with pytest.raises(КонфликтЗакупки, match="уже выполняется"):
        journal.занять_попытку(key, минимальный_интервал_сек=5)
    assert journal.освободить_попытку(key, new_token)


def test_v1_journal_migrates_without_losing_operation_state(tmp_path):
    path = tmp_path / "old-journal.sqlite"
    request = plan()
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE supplier_purchase_operations (
                idempotency_key TEXT PRIMARY KEY,
                product_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price_kopeks INTEGER NOT NULL,
                max_total_kopeks INTEGER NOT NULL,
                quoted_total_kopeks INTEGER NOT NULL,
                client_order_id TEXT,
                provider_order_id TEXT UNIQUE,
                state TEXT NOT NULL,
                updated_at REAL NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO supplier_purchase_operations VALUES
               (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                request.ключ_идемпотентности, request.товар_id, request.количество,
                request.цена_единицы_коп, request.максимум_итого_коп,
                request.итого_по_снимку_коп, "local-0001", "LF-ORDER-1",
                "processing", 90.0,
            ),
        )
        connection.execute("PRAGMA user_version = 1")

    reopened = SQLiteЖурналЗакупок(path, clock=lambda: 100.0)
    saved = reopened.получить(request.ключ_идемпотентности)
    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]

    assert version == 3
    assert saved.состояние is СостояниеЖурналаЗакупок.ОБРАБАТЫВАЕТСЯ
    assert saved.заказ_id == "LF-ORDER-1"
    assert saved.последний_запрос_в is None
    token = reopened.занять_попытку(request.ключ_идемпотентности, минимальный_интервал_сек=5)
    reopened.освободить_попытку(request.ключ_идемпотентности, token)


def test_v2_journal_migrates_retry_after_column_and_rate_limit_table(tmp_path):
    path = tmp_path / "v2-journal.sqlite"
    journal = SQLiteЖурналЗакупок(path)
    request = plan()
    journal.зарегистрировать(request)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_purchase_rate_limits")
        connection.execute(
            "ALTER TABLE supplier_purchase_operations DROP COLUMN retry_after_at"
        )
        connection.execute("PRAGMA user_version = 2")

    reopened = SQLiteЖурналЗакупок(path)
    record = reopened.получить(request.ключ_идемпотентности)
    with sqlite3.connect(path) as connection:
        connection.row_factory = sqlite3.Row
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(supplier_purchase_operations)"
            ).fetchall()
        }
        tables = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    assert version == 3
    assert "retry_after_at" in columns
    assert "supplier_purchase_rate_limits" in tables
    assert record.состояние is СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА
    assert record.повторить_не_раньше is None


def test_recovery_attempt_gate_persists_cooldown_across_reopen(tmp_path):
    now = [100.0]
    path = tmp_path / "rate-limited.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    request = plan()
    journal.зарегистрировать(request)

    first = journal.начать_попытку(request.ключ_идемпотентности)

    assert first.метод == "POST"
    assert journal.получить(request.ключ_идемпотентности).состояние is СостояниеЖурналаЗакупок.ОБРАБАТЫВАЕТСЯ
    with pytest.raises(ОжиданиеИнтервалаПовтора) as early:
        SQLiteЖурналЗакупок(path, clock=lambda: now[0]).начать_попытку(
            request.ключ_идемпотентности,
        )
    assert early.value.повторить_через_секунд == pytest.approx(5.0)

    now[0] = 104.9
    with pytest.raises(ОжиданиеИнтервалаПовтора) as nearly_ready:
        SQLiteЖурналЗакупок(path, clock=lambda: now[0]).начать_попытку(
            request.ключ_идемпотентности,
        )
    assert nearly_ready.value.повторить_через_секунд == pytest.approx(0.1)

    now[0] = 105.0
    retry = SQLiteЖурналЗакупок(path, clock=lambda: now[0]).начать_попытку(
        request.ключ_идемпотентности,
    )
    assert (retry.метод, retry.ключ_идемпотентности, retry.тело) == (
        "POST", request.ключ_идемпотентности, request.тело,
    )




def test_v1_active_operation_migrates_conservatively_and_keeps_cooldown(tmp_path):
    now = [104.9]
    path = tmp_path / "legacy-v1.sqlite"
    request = create_v1_journal(path, updated_at=100.0)

    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])

    assert journal.получить(request.ключ_идемпотентности).состояние is СостояниеЖурналаЗакупок.ВОССТАНАВЛИВАЕТСЯ
    assert journal.получить_план(request.ключ_идемпотентности) == request
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
    with pytest.raises(ОжиданиеИнтервалаПовтора) as early:
        journal.начать_попытку(request.ключ_идемпотентности)
    assert early.value.повторить_через_секунд == pytest.approx(0.1)

    now[0] = 105.0
    action = journal.начать_попытку(request.ключ_идемпотентности)
    assert (action.метод, action.заказ_id) == ("GET", "LF-ORDER-1")




def test_concurrent_recovery_attempts_claim_one_rate_limit_slot(tmp_path):
    now = [100.0]
    path = tmp_path / "concurrent-recovery.sqlite"
    journals = [
        SQLiteЖурналЗакупок(path, clock=lambda: now[0])
        for _ in range(2)
    ]
    request = plan()
    journals[0].зарегистрировать(request)
    journals[0].начать_попытку(request.ключ_идемпотентности)
    journals[0].обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
        заказ_id="LF-ORDER-1",
    )
    now[0] = 105.0
    barrier = threading.Barrier(2)
    actions = []
    errors = []

    def claim(journal):
        try:
            barrier.wait(timeout=2)
            actions.append(journal.начать_попытку(request.ключ_идемпотентности))
        except Exception as exc:  # captured for assertion in the parent test
            errors.append(exc)

    workers = [threading.Thread(target=claim, args=(journal,)) for journal in journals]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=5)

    assert all(not worker.is_alive() for worker in workers)
    assert len(actions) == 1
    assert (actions[0].метод, actions[0].заказ_id) == ("GET", "LF-ORDER-1")
    assert len(errors) == 1 and isinstance(errors[0], ОжиданиеИнтервалаПовтора)




def test_terminal_delivery_verification_uses_same_durable_get_cooldown(tmp_path):
    now = [100.0]
    path = tmp_path / "terminal-verification.sqlite"
    journal = SQLiteЖурналЗакупок(path, clock=lambda: now[0])
    request = plan()
    journal.зарегистрировать(request)
    journal.начать_попытку(request.ключ_идемпотентности)
    journal.обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ВЫДАН,
        заказ_id="LF-ORDER-1",
    )

    with pytest.raises(КонфликтЗакупки, match="восстановление не требуется"):
        journal.начать_попытку(request.ключ_идемпотентности)
    with pytest.raises(ОжиданиеИнтервалаПовтора):
        journal.начать_попытку(
            request.ключ_идемпотентности, проверка_выданного=True,
        )

    now[0] = 105.0
    action = journal.начать_попытку(
        request.ключ_идемпотентности, проверка_выданного=True,
    )
    assert (action.метод, action.заказ_id) == ("GET", "LF-ORDER-1")
