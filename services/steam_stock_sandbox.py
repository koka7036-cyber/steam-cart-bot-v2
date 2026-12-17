"""Изолированный сценарий склада Steam на синтетических данных и SQLite в памяти."""
from __future__ import annotations

from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import НедостаточноЕдиниц, SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_account_inventory_projection import проецировать_остатки_снимков
from services.steam_account_routing import SteamAccountReservationRouter
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_session_registry import SteamSessionRegistry
from services.steam_set_product_rules import (
    SteamSetProductRules, SteamSetReservationService, SteamStockReconciliationService,
)
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи, ТорговоеСобытие


def выполнить_сценарий_склада_steam() -> tuple[str, ...]:
    """Проверить цепочку на временном ядре без файлов, сети и реальной выдачи."""
    owner = "76561198000000001"
    product = "demo-set"
    sessions = SteamSessionRegistry(lambda *_: True)
    sessions.register(owner, f"{owner}%7C%7CFAKE")
    cards = tuple(
        SteamInventoryCard(сформировать_идентификатор_единицы(owner, str(i + 1)), str(i + 1),
                           "Демо-игра", f"Карточка {i % 3 + 1}", str(i % 3 + 10), "0")
        for i in range(6)
    )
    snapshots = (SteamAccountInventorySnapshot(owner, cards),)
    caches = проецировать_остатки_снимков(snapshots, 1000)
    rules = SteamSetProductRules({"version": 1, "products": {product: [[str(i), "0"] for i in range(10, 13)]}}, [product])
    def order(platform, name, quantity):
        return Заказ(platform, name, product, quantity, СостояниеЗаказа.ОПЛАЧЕН, f"{platform}:{name}")
    def require(condition):
        if not condition:
            raise RuntimeError("Изолированный сценарий склада завершился с ошибкой")

    steps = []
    with SQLiteТорговоеХранилище(":memory:") as store:
        stock = SteamStockReconciliationService(store, sessions, rules, clock=lambda: 1001)
        preview = stock.сверить(caches)
        require(preview.новых == 6 and not store.свободные_единицы(product))
        require(stock.сверить(caches, применить=True).новых == 6)
        require(stock.сверить(caches, применить=True).новых == 0)
        steps.append("Шесть карточек сверены с временным складом без дубликатов.")
        queue = SQLiteОчередьЗадач(store, namespace="FunPay")
        event = ТорговоеСобытие("FunPay", "paid-1", "paid", "payment-1", "order-1")
        require(queue.поставить(event) and not queue.поставить(event))
        claim = queue.забрать(1)[0]
        router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001)
        sets = SteamSetReservationService(router, rules)
        first = sets.зарезервировать(order("FunPay", "order-1", 1), "reserve-1", (owner,), snapshots, caches)
        require(queue.завершить(claim))
        steps.append("Заказ FunPay зарезервирован, повтор события отклонён.")
        second = order("Playerok", "order-2", 2)
        try:
            sets.зарезервировать(second, "reserve-2", (owner,), snapshots, caches)
        except НедостаточноЕдиниц:
            pass
        else:
            raise RuntimeError("Конфликт резервов не обнаружен")
        store.освободить_резерв(first.reservation.идентификатор, подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН)
        steps.append("Конкурирующий заказ остановлен, отмена освободила резерв.")
        route = sets.зарезервировать(second, "reserve-2", (owner,), snapshots, caches)
        require(len(route.reservation.единицы) == 6)
        attempt, first_send = store.начать_выдачу(second, route.reservation.идентификатор, "demo-delivery-2")
        require(first_send and attempt.состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ)
        require(store.восстановить_прерванные_выдачи() == 1)
        recovered, resend = store.начать_выдачу(second, route.reservation.идентификатор, "demo-delivery-2")
        require(recovered.состояние is СостояниеВыдачи.НЕИЗВЕСТНО and not resend)
        require(store.проверить_целостность().здорово)
        steps.append("Два набора зарезервированы для Playerok. Прерванная попытка требует проверки, повтор заблокирован.")
    return tuple(steps)


def предпросмотреть_маршрут_склада_steam() -> dict[str, int | str | bool]:
    """Показать выбор профиля на синтетических остатках без резерва и сети."""
    accounts = ("76561198000000011", "76561198000000012")
    product = "demo-set"
    sessions = SteamSessionRegistry(lambda *_: True)
    for account in accounts:
        sessions.register(account, f"{account}%7C%7CFAKE")

    def cards(account: str, assets: tuple[str, ...]) -> SteamAccountInventorySnapshot:
        return SteamAccountInventorySnapshot(account, tuple(
            SteamInventoryCard(
                сформировать_идентификатор_единицы(account, asset), asset,
                "Демо-игра", f"Демо-карточка {index + 1}", str(index + 10), "0",
            )
            for index, asset in enumerate(assets)
        ))

    snapshots = (cards(accounts[0], ("1", "2", "3", "4", "5")),
                 cards(accounts[1], ("11", "12", "13", "14", "15", "16")))
    caches = проецировать_остатки_снимков(snapshots, 1000)
    mapping = {
        сформировать_идентификатор_единицы(accounts[0], asset): product
        for asset in ("1", "2", "3", "4")
    }
    mapping.update({
        сформировать_идентификатор_единицы(accounts[1], asset): product
        for asset in ("11", "12", "13", "14", "15")
    })
    order = Заказ(
        "FunPay", "demo-route-order", product, 1,
        СостояниеЗаказа.ОПЛАЧЕН, "demo-route-order",
    )

    with SQLiteТорговоеХранилище(":memory:") as store:
        router = SteamAccountReservationRouter(
            SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1001,
        )
        preview = router.предпросмотреть_маршрут(
            order, accounts, caches, mapping, карт_на_наборе=5,
        )
        if preview.steamid64 != accounts[1] or preview.required_units != 5 or len(preview.unit_ids) != 5:
            raise RuntimeError("Предпросмотр не выбрал полный синтетический набор")
        if store.получить_резерв("demo-route-reservation") is not None:
            raise RuntimeError("Предпросмотр неожиданно создал резерв")
        if store.проверить_целостность().здорово is not True:
            raise RuntimeError("Предпросмотр затронул временное торговое ядро")
        return {
            "профиль": "Демо-профиль №2",
            "необходимо": preview.required_units,
            "подобрано": len(preview.unit_ids),
            "резерв_создан": False,
            "внешние_запросы": 0,
        }


if __name__ == "__main__":
    for step in выполнить_сценарий_склада_steam():
        print(step)
