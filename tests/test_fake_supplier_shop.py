"""Сквозной fake-сценарий пополнения изолированного SQLite-магазина."""
from decimal import Decimal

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
    provider.изменить_статус(created.идентификатор, СостояниеЗакупки.ВЫДАН)

    replenishment = ЛокальнаяИнтеграцияПоставщика(purchase, store, "steam-set")
    recovered = replenishment.восстановить_и_пополнить(request.ключ_идемпотентности)

    assert recovered.состояние is СостояниеЗакупки.ВЫДАН
    assert len(store.свободные_единицы("steam-set")) == 1
    assert replenishment.восстановить_и_пополнить(request.ключ_идемпотентности) == recovered
    assert len(store.свободные_единицы("steam-set")) == 1
    assert shop.обработать_следующее() == "delivered"
    assert shop.обработать_следующее() in {"очередь_пуста", "повтор_игнорирован"}
    assert delivery.вызовы == 1
    assert provider.количество_заказов == 1
    assert store.проверить_целостность().здорово is True
    assert b"FAKE-DELIVERY-000001" not in journal_path.read_bytes()
    assert b"FAKE-DELIVERY-000001" not in shop_path.read_bytes()
