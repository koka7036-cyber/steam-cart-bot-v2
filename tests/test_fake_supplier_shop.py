"""Сквозной fake-сценарий пополнения изолированного SQLite-магазина."""
from decimal import Decimal

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, ТорговоеСобытие
from supplier_model import ТоварПоставщика
from supplier_purchase import СостояниеЗакупки, собрать_план_закупки
from supplier_purchase_journal import SQLiteЖурналЗакупок
from tests.fakes.supplier_shop import ЛокальнаяИнтеграцияПоставщика
from tests.fakes.local_shop import (
    ЛокальнаяВыдача,
    ЛокальныйМагазин,
    ЛокальнаяПлощадка,
    СобытиеЗаказа,
)
from tests.fakes.supplier import ЛокальнаяЗакупка, ЛокальныйПоставщик


def событие(order_id: str):
    order = Заказ(
        "FakeMarket", order_id, "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, f"order:{order_id}",
    )
    event = ТорговоеСобытие(
        "FakeMarket", f"event:{order_id}:paid", "paid",
        f"event:{order_id}:paid", order_id,
    )
    return СобытиеЗаказа(event, order)


def товар(*, доступно: int) -> ТоварПоставщика:
    return ТоварПоставщика(
        "Локальный поставщик", "42", "Тестовая карта",
        Decimal("199.00"), "RUB", доступно,
    )


def test_processing_supplier_recovery_replenishes_waiting_order_once(tmp_path):
    shop_path = tmp_path / "shop.sqlite3"
    journal_path = tmp_path / "purchase.sqlite3"
    store = SQLiteТорговоеХранилище(shop_path)
    market = ЛокальнаяПлощадка()
    delivery = ЛокальнаяВыдача()
    shop = ЛокальныйМагазин(store, market, delivery)
    paid = событие("supplier-restock")
    market.добавить(paid)

    assert shop.обработать_следующее() == "недостаточно_товара"
    assert delivery.вызовы == 0

    provider = ЛокальныйПоставщик(
        [товар(доступно=2)], исходный_статус=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
    )
    journal = SQLiteЖурналЗакупок(journal_path)
    purchase = ЛокальнаяЗакупка(provider, journal)
    request = собрать_план_закупки(
        ключ_идемпотентности="restock-0001",
        товар_id=42,
        количество=1,
        цена_единицы_коп=19900,
        доступно=2,
        максимум_итого_коп=19900,
        client_order_id="supplier-restock",
    )
    created = purchase.создать(request)
    assert created.состояние is СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ
    replenishment = ЛокальнаяИнтеграцияПоставщика(purchase, store, "steam-set")
    processing = replenishment.восстановить_и_пополнить(request.ключ_идемпотентности)
    assert processing.состояние is СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ
    assert store.свободные_единицы("steam-set") == ()

    provider.изменить_статус(created.идентификатор, СостояниеЗакупки.ВЫДАН)
    register_receipt = store.зачислить_поступление

    def commit_then_crash(key, sku, unit_ids):
        assert register_receipt(key, sku, unit_ids) is True
        raise RuntimeError("синтетический сбой после фиксации поступления")

    store.зачислить_поступление = commit_then_crash
    with pytest.raises(RuntimeError, match="после фиксации поступления"):
        replenishment.восстановить_и_пополнить(request.ключ_идемпотентности)
    assert store.свободные_единицы("steam-set") == ("fake-supplier:FAKE-ORDER-000001:001",)

    restarted_store = SQLiteТорговоеХранилище(shop_path)
    restarted_journal = SQLiteЖурналЗакупок(journal_path)
    restarted_purchase = ЛокальнаяЗакупка(provider, restarted_journal)
    restarted_replenishment = ЛокальнаяИнтеграцияПоставщика(
        restarted_purchase, restarted_store, "steam-set",
    )
    recovered = restarted_replenishment.восстановить_и_пополнить(
        request.ключ_идемпотентности,
    )
    assert recovered.состояние is СостояниеЗакупки.ВЫДАН
    assert len(restarted_store.свободные_единицы("steam-set")) == 1
    assert provider.чтений_заказа == 3
    assert shop.обработать_следующее() == "delivered"
    assert shop.обработать_следующее() in {"очередь_пуста", "повтор_игнорирован"}
    assert delivery.вызовы == 1
    assert provider.количество_заказов == 1
    assert restarted_store.проверить_целостность().здорово is True
    assert b"FAKE-DELIVERY-000001" not in journal_path.read_bytes()
    assert b"FAKE-DELIVERY-000001" not in shop_path.read_bytes()


@pytest.mark.parametrize(
    "terminal_state",
    [СостояниеЗакупки.ОШИБКА, СостояниеЗакупки.ВОЗВРАЩЁН],
)
def test_failed_or_refunded_supplier_order_never_replenishes_stock(tmp_path, terminal_state):
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite3")
    provider = ЛокальныйПоставщик(
        [товар(доступно=2)], исходный_статус=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
    )
    journal = SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3")
    purchase = ЛокальнаяЗакупка(provider, journal)
    request = собрать_план_закупки(
        ключ_идемпотентности="supplier-final-0001",
        товар_id=42,
        количество=1,
        цена_единицы_коп=19900,
        доступно=2,
        максимум_итого_коп=19900,
        client_order_id="supplier-final-order",
    )
    created = purchase.создать(request)
    provider.изменить_статус(created.идентификатор, terminal_state)

    result = ЛокальнаяИнтеграцияПоставщика(
        purchase, store, "steam-set",
    ).восстановить_и_пополнить(request.ключ_идемпотентности)

    assert result.состояние is terminal_state
    assert store.свободные_единицы("steam-set") == ()
    assert store.проверить_целостность().здорово is True
