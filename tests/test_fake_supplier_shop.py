"""Сквозной fake-сценарий пополнения изолированного SQLite-магазина."""
from decimal import Decimal

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import (
    ОшибкаХранилищаВыдачи,
    ЗашифрованноеХранилищеВыдачи,
)
from services.supplier_littlefox_decoder import ДекодерПоставкиLittleFox
from services.trading_core import (
    Выдача,
    Заказ,
    СостояниеЗаказа,
    СостояниеВыдачи,
    ТорговоеСобытие,
)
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


def _vault(store):
    return ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": b"K" * 32},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )


def _decoder():
    return ДекодерПоставкиLittleFox(товар_поставщика_id=42)


class _ВыдачаЧерезVault:
    def __init__(self, vault):
        self.vault = vault
        self.материалы = []
        self.вызовы = 0

    def выполнить(self, выдача):
        self.вызовы += 1
        материалы = self.vault.получить_для_выдачи(
            выдача.резерв_id, actor="fake-delivery-adapter",
        )
        self.материалы.append(tuple(item.материал for item in материалы))
        return Выдача(
            выдача.идентификатор,
            выдача.заказ_id,
            выдача.резерв_id,
            выдача.ключ_идемпотентности,
            СостояниеВыдачи.ВЫПОЛНЕНА,
        )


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
    now = [100.0]
    journal = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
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
    vault = _vault(store)
    replenishment = ЛокальнаяИнтеграцияПоставщика(
        purchase, vault, "steam-set", товар_поставщика_id=42,
        декодер=_decoder(),
    )
    now[0] += 5
    processing = replenishment.восстановить_и_пополнить(request.ключ_идемпотентности)
    assert processing.состояние is СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ
    assert store.свободные_единицы("steam-set") == ()

    provider.изменить_статус(created.идентификатор, СостояниеЗакупки.ВЫДАН)
    now[0] += 5
    register_receipt = store.импортировать_зашифрованную_поставку

    def commit_then_crash(*args, **kwargs):
        assert register_receipt(*args, **kwargs) is True
        raise RuntimeError("синтетический сбой после фиксации поступления")

    store.импортировать_зашифрованную_поставку = commit_then_crash
    with pytest.raises(ОшибкаХранилищаВыдачи, match="не импортирована"):
        replenishment.восстановить_и_пополнить(request.ключ_идемпотентности)
    assert len(store.свободные_единицы("steam-set")) == 1
    assert b"FAKE-DELIVERY-000001" not in shop_path.read_bytes()

    restarted_store = SQLiteТорговоеХранилище(shop_path)
    now[0] += 5
    restarted_journal = SQLiteЖурналЗакупок(journal_path, clock=lambda: now[0])
    restarted_purchase = ЛокальнаяЗакупка(provider, restarted_journal)
    restarted_vault = _vault(restarted_store)
    restarted_replenishment = ЛокальнаяИнтеграцияПоставщика(
        restarted_purchase, restarted_vault, "steam-set",
        товар_поставщика_id=42, декодер=_decoder(),
    )
    recovered = restarted_replenishment.восстановить_и_пополнить(
        request.ключ_идемпотентности,
    )
    assert recovered.состояние is СостояниеЗакупки.ВЫДАН
    assert len(restarted_store.свободные_единицы("steam-set")) == 1
    assert provider.чтений_заказа == 3
    delivery = _ВыдачаЧерезVault(restarted_vault)
    restarted_shop = ЛокальныйМагазин(restarted_store, market, delivery)
    assert restarted_shop.обработать_следующее() == "delivered"
    assert restarted_shop.обработать_следующее() in {"очередь_пуста", "повтор_игнорирован"}
    assert delivery.вызовы == 1
    assert delivery.материалы == [("FAKE-DELIVERY-000001",)]
    assert provider.количество_заказов == 1
    assert restarted_store.проверить_целостность().здорово is True
    assert b"FAKE-DELIVERY-000001" not in journal_path.read_bytes()
    assert b"FAKE-DELIVERY-000001" not in shop_path.read_bytes()
    audit = restarted_store.аудит_заказа("FakeMarket", "supplier-restock")
    assert audit.count("supplier_delivery_access_allowed") == 1
    assert "FAKE-DELIVERY-000001" not in repr(audit)
    assert len(restarted_store.свободные_единицы("steam-set")) == 0


@pytest.mark.parametrize(
    "terminal_state",
    [СостояниеЗакупки.ОШИБКА, СостояниеЗакупки.ВОЗВРАЩЁН],
)
def test_failed_or_refunded_supplier_order_never_replenishes_stock(tmp_path, terminal_state):
    store = SQLiteТорговоеХранилище(tmp_path / "shop.sqlite3")
    provider = ЛокальныйПоставщик(
        [товар(доступно=2)], исходный_статус=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
    )
    now = [100.0]
    journal = SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3", clock=lambda: now[0])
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
    now[0] += 5

    result = ЛокальнаяИнтеграцияПоставщика(
        purchase, _vault(store), "steam-set", товар_поставщика_id=42,
        декодер=_decoder(),
    ).восстановить_и_пополнить(request.ключ_идемпотентности)

    assert result.состояние is terminal_state
    assert store.свободные_единицы("steam-set") == ()
    assert store.проверить_целостность().здорово is True
