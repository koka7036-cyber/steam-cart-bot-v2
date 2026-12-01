from decimal import Decimal

import pytest

from supplier_purchase import (
    СостояниеЗакупки,
    действие_восстановления,
    разобрать_ответ_закупки,
    собрать_план_закупки,
)
from supplier_purchase_journal import (
    SQLiteЖурналЗакупок,
    действие_восстановления_из_журнала,
)
from supplier_model import ТоварПоставщика
from tests.fakes.supplier import ЛокальныйПоставщик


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
    journal = SQLiteЖурналЗакупок(journal_path)
    request = план()
    journal.зарегистрировать(request)
    journal.обновить(request.ключ_идемпотентности, состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ)
    fake.потерять_следующий_ответ()

    with pytest.raises(TimeoutError, match="синтетический таймаут"):
        fake.создать_заказ(request)
    journal.обновить(request.ключ_идемпотентности, состояние=СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ)

    reopened = SQLiteЖурналЗакупок(journal_path)
    recovery = действие_восстановления_из_журнала(reopened, request.ключ_идемпотентности)
    restored_plan = reopened.получить_план(request.ключ_идемпотентности)
    assert recovery == действие_восстановления(request)
    assert restored_plan is not None
    replayed = fake.создать_заказ(restored_plan)
    result = разобрать_ответ_закупки(restored_plan, replayed)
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


def test_fake_supplier_api_rejection_leaves_order_and_stock_unchanged():
    fake = ЛокальныйПоставщик([товар()])
    fake.отклонить_следующий_заказ()

    with pytest.raises(RuntimeError, match="ошибку API"):
        fake.создать_заказ(план())

    assert fake.количество_заказов == 0
    assert fake.каталог()[0].доступно == 4
