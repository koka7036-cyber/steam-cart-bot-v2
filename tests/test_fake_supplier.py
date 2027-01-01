from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep

import pytest

from supplier_purchase import (
    СостояниеЗакупки,
    действие_восстановления,
    собрать_план_закупки,
)
from supplier_purchase_journal import (
    КонфликтЗакупки,
    SQLiteЖурналЗакупок,
    действие_восстановления_из_журнала,
)
from supplier_model import ТоварПоставщика
from tests.fakes.supplier import ЛокальнаяЗакупка, ЛокальныйПоставщик


def товар(*, доступно=4):
    return ТоварПоставщика("Локальный поставщик", "42", "Тестовая карта", Decimal("199.00"), "RUB", доступно)


def план(*, ключ="fake-order-0001", товар_id=42, количество=2, лимит=39800):
    return собрать_план_закупки(
        ключ_идемпотентности=ключ,
        товар_id=товар_id,
        количество=количество,
        цена_единицы_коп=19900,
        доступно=4,
        максимум_итого_коп=лимит,
        client_order_id="local-order-0001",
    )


def test_fake_supplier_replays_accepted_order_after_lost_response_and_journal_restart(tmp_path):
    fake = ЛокальныйПоставщик([товар()])
    journal_path = tmp_path / "purchase.sqlite3"
    now = [100.0]
    journal = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    request = план()
    initial_flow = ЛокальнаяЗакупка(fake, journal)
    fake.потерять_следующий_ответ()

    with pytest.raises(TimeoutError, match="синтетический таймаут"):
        initial_flow.создать(request)
    assert journal.получить(request.ключ_идемпотентности).состояние.value == "recovering"

    now[0] += 5
    reopened = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    recovery = действие_восстановления_из_журнала(reopened, request.ключ_идемпотентности)
    assert recovery == действие_восстановления(request)
    result = ЛокальнаяЗакупка(fake, reopened).восстановить(request.ключ_идемпотентности)
    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert result.идентификатор == "FAKE-ORDER-000001"
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2
    assert b"FAKE-DELIVERY-000001" not in journal_path.read_bytes()

    reopened.обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ВЫДАН,
        заказ_id=result.идентификатор,
    )
    assert reopened.получить(request.ключ_идемпотентности).состояние.value == "delivered"


def test_local_purchase_flow_registers_before_provider_and_saves_terminal_order(tmp_path):
    fake = ЛокальныйПоставщик([товар()])
    journal = SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3")
    flow = ЛокальнаяЗакупка(fake, journal)
    request = план()

    result = flow.создать(request)

    record = journal.получить(request.ключ_идемпотентности)
    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert record.состояние.value == "delivered"
    assert record.заказ_id == "FAKE-ORDER-000001"
    assert fake.количество_заказов == 1


def test_fake_supplier_rejects_reuse_of_key_with_changed_request_without_consuming_more_stock():
    fake = ЛокальныйПоставщик([товар()])
    first = план()
    changed = план(количество=1, лимит=19900)

    original_response = fake.создать_заказ(first)
    with pytest.raises(ValueError, match="уже связан"):
        fake.создать_заказ(changed)

    assert original_response["data"]["id"] == "FAKE-ORDER-000001"
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2


def test_fake_supplier_exact_replay_succeeds_after_original_order_exhausted_stock():
    fake = ЛокальныйПоставщик([товар(доступно=2)])
    request = план()

    first = fake.создать_заказ(request)
    replay = fake.создать_заказ(request)

    assert replay == first
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 0


def test_fake_supplier_refuses_insufficient_stock_before_creating_an_order():
    fake = ЛокальныйПоставщик([товар(доступно=1)])

    with pytest.raises(ValueError, match="недостаточно"):
        fake.создать_заказ(план())

    assert fake.количество_заказов == 0
    assert fake.каталог()[0].доступно == 1


def test_fake_supplier_atomically_sells_last_unit_to_only_one_concurrent_order():
    fake = ЛокальныйПоставщик([товар(доступно=1)])
    start = Barrier(2, timeout=15)
    verify_plan = fake._проверить_план

    def verify_plan_with_concurrency_window(request):
        checked = verify_plan(request)
        sleep(0.02)
        return checked

    fake._проверить_план = verify_plan_with_concurrency_window
    requests = (
        план(ключ="fake-race-order-01", количество=1, лимит=19900),
        план(ключ="fake-race-order-02", количество=1, лимит=19900),
    )

    def create(request):
        start.wait()
        try:
            return fake.создать_заказ(request)
        except ValueError as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            results = tuple(pool.map(create, requests))
        finally:
            start.abort()

    accepted = [item for item in results if isinstance(item, dict)]
    rejected = [item for item in results if isinstance(item, ValueError)]
    assert len(accepted) == 1
    assert len(rejected) == 1
    assert "недостаточно" in str(rejected[0])
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 0


def test_fake_supplier_keeps_unlimited_stock_unlimited_after_order():
    fake = ЛокальныйПоставщик([товар(доступно=None)])

    response = fake.создать_заказ(план())

    assert response["data"]["status"] == "delivered"
    assert fake.каталог()[0].доступно is None
    assert fake.количество_заказов == 1


def test_fake_supplier_get_returns_existing_order_without_creating_another():
    fake = ЛокальныйПоставщик([товар()])
    response = fake.создать_заказ(план())

    recovered = fake.получить_заказ(response["data"]["id"])

    assert recovered == response
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2


def test_fake_supplier_api_rejection_is_journaled_and_recovered_without_early_stock_change(tmp_path):
    fake = ЛокальныйПоставщик([товар()])
    now = [100.0]
    journal = SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3", clock=lambda: now[0])
    flow = ЛокальнаяЗакупка(fake, journal)
    request = план()
    fake.отклонить_следующий_заказ()

    with pytest.raises(RuntimeError, match="ошибку API"):
        flow.создать(request)

    assert fake.количество_заказов == 0
    assert fake.каталог()[0].доступно == 4
    assert journal.получить(request.ключ_идемпотентности).состояние.value == "recovering"

    now[0] += 5
    result = flow.восстановить(request.ключ_идемпотентности)

    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2


def test_local_purchase_flow_refuses_to_repeat_a_terminal_operation(tmp_path):
    fake = ЛокальныйПоставщик([товар()])
    journal = SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3")
    flow = ЛокальнаяЗакупка(fake, journal)
    request = план()
    flow.создать(request)

    with pytest.raises(КонфликтЗакупки, match="восстановление"):
        flow.создать(request)

    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2


def test_local_purchase_flow_uses_get_when_journal_has_provider_order_id(tmp_path):
    fake = ЛокальныйПоставщик([товар()])
    request = план()
    accepted = fake.создать_заказ(request)
    order_id = accepted["data"]["id"]
    now = [100.0]
    journal = SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3", clock=lambda: now[0])
    journal.зарегистрировать(request)
    journal.обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
        заказ_id=order_id,
    )
    journal.обновить(
        request.ключ_идемпотентности,
        состояние=СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ,
        заказ_id=order_id,
    )

    now[0] += 5
    result = ЛокальнаяЗакупка(fake, journal).восстановить(request.ключ_идемпотентности)

    assert result.идентификатор == order_id
    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2
    assert journal.получить(request.ключ_идемпотентности).состояние.value == "delivered"

def test_refunded_supplier_order_recovers_as_terminal_without_delivery_or_replay(tmp_path):
    fake = ЛокальныйПоставщик(
        [товар()], исходный_статус=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
    )
    journal_path = tmp_path / "purchase.sqlite3"
    now = [100.0]
    journal = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    flow = ЛокальнаяЗакупка(fake, journal)
    request = план()

    pending = flow.создать(request)
    assert pending.состояние is СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ
    order_id = journal.получить(request.ключ_идемпотентности).заказ_id
    assert order_id == "FAKE-ORDER-000001"

    fake.изменить_статус(order_id, СостояниеЗакупки.ВОЗВРАЩЁН)
    now[0] += 5
    reopened = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    recovered = ЛокальнаяЗакупка(fake, reopened).восстановить(
        request.ключ_идемпотентности,
    )

    assert recovered.состояние is СостояниеЗакупки.ВОЗВРАЩЁН
    assert recovered.данные_выдачи is None
    assert reopened.получить(request.ключ_идемпотентности).состояние.value == "refunded"
    assert fake.чтений_заказа == 1
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2
    assert b"FAKE-DELIVERY" not in journal_path.read_bytes()

    with pytest.raises(КонфликтЗакупки, match="восстановление не требуется"):
        ЛокальнаяЗакупка(fake, reopened).восстановить(
            request.ключ_идемпотентности,
        )
    assert fake.чтений_заказа == 1
    assert fake.количество_заказов == 1


def test_processing_supplier_order_recovers_by_get_without_duplicate_order(tmp_path):
    fake = ЛокальныйПоставщик(
        [товар()], исходный_статус=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
    )
    journal_path = tmp_path / "purchase.sqlite3"
    now = [100.0]
    journal = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    flow = ЛокальнаяЗакупка(fake, journal)
    request = план()

    first_result = flow.создать(request)
    record = journal.получить(request.ключ_идемпотентности)
    assert first_result.состояние is СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ
    assert record.состояние.value == "processing"
    assert record.заказ_id == "FAKE-ORDER-000001"
    assert first_result.данные_выдачи is None

    fake.изменить_статус(record.заказ_id, СостояниеЗакупки.ВЫДАН)
    now[0] += 5
    reopened = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    result = ЛокальнаяЗакупка(fake, reopened).восстановить(request.ключ_идемпотентности)

    assert result.состояние is СостояниеЗакупки.ВЫДАН
    assert result.данные_выдачи == "FAKE-DELIVERY-000001"
    assert fake.количество_заказов == 1
    assert fake.каталог()[0].доступно == 2
    assert b"FAKE-DELIVERY-000001" not in journal_path.read_bytes()


def test_invalid_quantity_does_not_partially_advance_fake_supplier_order():
    fake = ЛокальныйПоставщик(
        [товар()], исходный_статус=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
    )
    request = план(количество=1, лимит=19900)
    result = fake.создать_заказ(request)
    data = fake._заказы_по_id[result["data"]["id"]]["data"]
    data["quantity"] = True

    with pytest.raises(ValueError, match="недопустимое количество"):
        fake.изменить_статус(result["data"]["id"], СостояниеЗакупки.ВЫДАН)

    assert data["status"] == СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ.value
    assert "delivery_data" not in data
