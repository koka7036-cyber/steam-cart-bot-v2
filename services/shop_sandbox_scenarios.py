"""Исполняемые сценарии магазина. Все площадки и выдача синтетические."""
from __future__ import annotations

from contextlib import closing
from decimal import Decimal
from sqlite3 import connect
import json

from product_model import Product
from services.checked_delivery import ШлюзПровереннойВыдачи
from services.delivery_material_adapter import (
    АдаптерЗащищённойЦифровойВыдачи, КвитанцияЦифровойВыдачи,
    ПодтверждённыйПолучательМатериала,
)
from services.delivery_plan import СпособВыдачи
from services.digital_marketplace_binding import ПодтверждённаяПокупка, проецировать_цифровую_покупку
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки
from services.local_shop_sandbox import (
    ЛокальнаяВыдача, ЛокальныйМагазин, ЛокальныйПлатёжныйШлюз,
    ЛокальнаяПлощадка, ЛокальныйПоставщик, СобытиеЗаказа, СостояниеВыдачи,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище, КонфликтРезервирования
from services.manual_delivery_reconciliation import АдминистративнаяСверкаВыдачи, КатегорияРучнойПроверки
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеРезерва, ТорговоеСобытие
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра
from supplier_model import СостояниеКаталога, ТоварПоставщика, получить_каталог_безопасно

КОЛИЧЕСТВО_СЦЕНАРИЕВ_МАГАЗИНА = 20


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _повторить_неподтверждённый_возврат(store, event):
    """Повторить только проверенный оператором отказ, без изменения резерва."""
    with store._транзакция() as db:
        rows = db.execute(
            "SELECT receipt_id, state FROM marketplace_events WHERE source=? AND event_id=?",
            (event.источник, event.идентификатор),
        ).fetchall()
    _require(len(rows) == 1 and rows[0]["state"] == "manual_review", "Возврат не ожидает ручной проверки")
    receipt = rows[0]["receipt_id"]
    _require(store.повторить_сверку_возврата(event.источник, receipt), "Повтор возврата не поставлен")
    _require(not store.повторить_сверку_возврата(event.источник, receipt), "Повтор возврата поставлен дважды")


def _проверить_восстановление_steam_резерва_playerok():
    """Проверить ручной резерв пяти наборов и возврат после восстановления."""
    from services.playerok_event_adapter import нормализовать_playerok_событие
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.playerok_steam_reservation import спланировать_резерв_steam_playerok
    from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok
    from services.steam_asset_identity import сформировать_идентификатор_единицы
    from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
    from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
    from services.steam_set_product_rules import SteamSetProductRules

    owner = "76561198000000001"
    cards = tuple(
        SteamInventoryCard(сформировать_идентификатор_единицы(owner, str(i)), str(i),
                           "Демо", "Карта", str(10 + i % 2), "0", True)
        for i in range(101, 111)
    )
    snapshots = ПодтверждённыеСнимкиПрофилейSteam(
        ("demo",), (SteamAccountInventorySnapshot(owner, cards),), (owner,), {owner: "Демо"},
    )
    rules = SteamSetProductRules({"version": 1, "products": {"steam-set": [["10", "0"], ["11", "0"]]}},
                                 ["steam-set"])
    product = Product("steam-set", "Steam", "Демо", "manual", "steam-set", 1, 2, "RUB", 1,
                      "steam_trade", "low", playerok_item_id="demo-item",
                      playerok_sets_per_item=5, catalog_active=True)
    record = {"deal_id": "demo-steam", "item_id": "demo-item", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    paid = нормализовать_playerok_событие({
        "deal_id": "demo-steam", "item_id": "demo-item", "event_type": "ITEM_PAID", "status": "paid",
    })
    quantity = ПодтверждённоеКоличествоPlayerok("demo-steam", "demo-item", 1)
    with closing(connect(":memory:")) as backup:
        with SQLiteТорговоеХранилище(":memory:") as store:
            store.добавить_единицы("steam-set", tuple(card.unit_id for card in cards))
            store.принять_событие(paid)
            plan = спланировать_резерв_steam_playerok(
                record=record, event=paid, quantity=quantity, catalog=(product,), rules=rules,
                snapshots=snapshots, store=store, legacy=({}, {}, (), {}),
            )
            _require(plan.заказ.количество == 5 and len(plan.единицы) == 10, "Неполный Steam-план")
            store.подтвердить_локальный_steam_резерв_playerok(
                plan.заказ, paid, plan.единицы, PlayerokInboxConsumer._paid_reservation_id(plan.заказ),
                ожидаемая_ревизия=None,
            )
            with closing(store._подключиться()) as source:
                source.backup(backup)
        with SQLiteТорговоеХранилище(":memory:") as restored:
            with closing(restored._подключиться()) as target:
                backup.backup(target)
            refund = нормализовать_playerok_событие({
                "deal_id": "demo-steam", "item_id": "demo-item",
                "event_type": "DEAL_ROLLED_BACK", "status": "rolled_back",
            })
            restored.принять_событие(refund)
            record.update(platform_status="rolled_back", fulfillment_status="rolled_back")
            verified = [False]
            worker = PlayerokInboxConsumer(
                restored, загрузить_ledger=lambda: {"orders": {"demo-steam": record}},
                загрузить_каталог=lambda: (product,), проверить_возврат=lambda *_: verified[0],
            )
            _require(worker.обработать(1).ручная_проверка == 1, "Непроверенный возврат принят")
            _require(not restored.свободные_единицы("steam-set"), "Резерв освобождён до проверки")
            _повторить_неподтверждённый_возврат(restored, refund)
            verified[0] = True
            _require(worker.обработать(1).завершено == 1, "Подтверждённый возврат не обработан")
            _require(worker.обработать(1).проверено == 0, "Возврат обработан повторно")
            _require(set(restored.свободные_единицы("steam-set")) == set(plan.единицы),
                     "Steam-карты не восстановлены")
            _require(restored.проверить_целостность().здорово, "Нарушена целостность Steam-резерва")


def _event(platform, identity, kind="paid", state=СостояниеЗаказа.ОПЛАЧЕН, product="demo-product"):
    order = Заказ(platform, identity, product, 1, state, f"order:{platform}:{identity}")
    event_id = f"{identity}:{kind}"
    return СобытиеЗаказа(
        ТорговоеСобытие(platform, event_id, kind, f"{platform}:{event_id}", identity), order,
    )


def _проверить_отказ_оплаты():
    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы("demo-product", ["payment-unit"])
        market, delivery, gateway = ЛокальнаяПлощадка(), ЛокальнаяВыдача(), ЛокальныйПлатёжныйШлюз()
        shop = ЛокальныйМагазин(store, market, delivery, namespace="FunPay")
        order = _event("FunPay", "failed-payment", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ
        pending = gateway.создать_платёж(order, "failed-payment", "10", "RUB")
        market.добавить(pending)
        _require(shop.обработать_следующее() == "ожидает_оплаты", "Ожидание оплаты потеряно")
        failed = gateway.отклонить_оплату("failed-payment")
        _require(gateway.создать_платёж(order, "failed-payment", "10", "RUB") == failed,
                 "Повтор создания изменил результат отказанной оплаты")
        market.добавить(failed)
        _require(shop.обработать_следующее() == "оплата_не_прошла", "Отказ оплаты потерян")
        market.повторить(failed)
        _require(shop.обработать_следующее() == "повтор_игнорирован", "Повтор отказа не распознан")
        _require(delivery.вызовы == 0 and store.свободные_единицы("demo-product") == ("payment-unit",),
                 "Неуспешная оплата изменила склад")


def _проверить_поставщика_и_не_steam_товар():
    with SQLiteТорговоеХранилище(":memory:") as store:
        market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
        shop = ЛокальныйМагазин(store, market, delivery, namespace="Playerok")
        market.добавить(_event("Playerok", "digital-order", product="digital-key"))
        _require(shop.обработать_следующее() == "недостаточно_товара", "Заказ без остатка выдан")
        failed = получить_каталог_безопасно(ЛокальныйПоставщик("demo", ошибка=TimeoutError()))
        _require(failed.состояние == СостояниеКаталога.ОШИБКА and not failed.товары,
                 "Таймаут поставщика принят за успешный каталог")
        item = ТоварПоставщика("demo", "digital-key", "Демо ключ", Decimal("10"), "RUB", 3)
        catalog = получить_каталог_безопасно(ЛокальныйПоставщик("demo", (item,)))
        _require(catalog.состояние == СостояниеКаталога.УСПЕХ and not store.свободные_единицы("digital-key")
                 and delivery.вызовы == 0, "Каталог поставщика изменил склад")
        store.добавить_единицы("digital-key", ["local-digital-unit"])
        _require(shop.обработать_следующее() == "delivered" and delivery.вызовы == 1,
                 "Локальный цифровой товар не обработан")
        _require(store.проверить_целостность().здорово, "Нарушена целостность цифрового склада")


def _проверить_перезапуск_очереди():
    now = [100.0]
    paid = _event("FunPay", "restart-pending")
    with closing(connect(":memory:")) as backup:
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as store:
            store.добавить_единицы("demo-product", ["restart-unit"])
            store.создать(paid.заказ, 1)
            shop = ЛокальныйМагазин(store, ЛокальнаяПлощадка(), ЛокальнаяВыдача(), namespace="FunPay")
            _require(shop.очередь.поставить(paid.событие), "Событие не сохранено")
            (claim,) = shop.очередь.забрать(1)
            with closing(store._подключиться()) as source:
                source.backup(backup)
        now[0] = 161.0
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as restored:
            with closing(restored._подключиться()) as target:
                backup.backup(target)
            delivery = ЛокальнаяВыдача()
            shop = ЛокальныйМагазин(restored, ЛокальнаяПлощадка(), delivery, namespace="FunPay")
            _require(shop.очередь.восстановить_истёкшие() == 1, "Аренда не восстановлена")
            _require(shop.обработать_следующее() == "delivered" and delivery.вызовы == 1,
                     "Событие не обработано после перезапуска")
            _require(not shop.очередь.завершить(claim) and restored.проверить_целостность().здорово,
                     "Старая аренда принята или нарушена целостность")


def _проверить_восстановление_двух_площадок():
    now = [100.0]
    platforms = ("FunPay", "Playerok")
    with closing(connect(":memory:")) as backup:
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as store:
            store.добавить_единицы("demo-product", ["multi-unit-1", "multi-unit-2"])
            claims = {}
            for platform in platforms:
                event = _event(platform, "shared-id")
                store.создать(event.заказ, 1)
                shop = ЛокальныйМагазин(store, ЛокальнаяПлощадка(), ЛокальнаяВыдача(), namespace=platform)
                _require(shop.очередь.поставить(event.событие), "События площадок смешались")
                (claims[platform],) = shop.очередь.забрать(1)
            with closing(store._подключиться()) as source:
                source.backup(backup)
        now[0] = 161.0
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as restored:
            with closing(restored._подключиться()) as target:
                backup.backup(target)
            report = МенеджерВосстановленияТорговогоЯдра(
                restored, пространства=platforms,
            ).восстановить_перед_запуском(старый_процесс_остановлен=True)
            _require(report.истёкших_событий == (("FunPay", 1), ("Playerok", 1)),
                     "Не восстановлены обе очереди")
            for platform in platforms:
                delivery = ЛокальнаяВыдача()
                shop = ЛокальныйМагазин(restored, ЛокальнаяПлощадка(), delivery, namespace=platform)
                _require(shop.обработать_следующее() == "delivered" and delivery.вызовы == 1,
                         "Заказ площадки не обработан после восстановления")
                _require(not shop.очередь.завершить(claims[platform]), "Старая аренда принята")
                _require(shop.обработать_следующее() == "очередь_пуста", "Заказ обработан повторно")
            _require(not restored.свободные_единицы("demo-product")
                     and restored.проверить_целостность().здорово, "Нарушена целостность общего склада")


def _проверить_возврат_после_выдачи():
    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы("demo-product", ["consumed-unit"])
        market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
        shop = ЛокальныйМагазин(store, market, delivery, namespace="Playerok")
        market.добавить(_event("Playerok", "delivered-refund"))
        _require(shop.обработать_следующее() == "delivered", "Начальная выдача не завершена")
        market.добавить(_event("Playerok", "delivered-refund", "refunded", СостояниеЗаказа.ВОЗВРАТ))
        _require(shop.обработать_следующее() == "требуется_проверка", "Поздний возврат не направлен на проверку")
        _require(delivery.вызовы == 1 and not store.свободные_единицы("demo-product")
                 and store.проверить_целостность().здорово, "Выданный товар возвращён в свободный остаток")


def _проверить_защищённую_цифровую_выдачу(способ: СпособВыдачи, *, таймаут: bool = False):
    """Проверить реальный шлюз и vault исключительно на синтетических данных."""
    class Декодер:
        поставщик_id = "FakeSupplier"
        товар_поставщика_id = 42
        схема_id = "fake-codes-v1"

        def декодировать(self, данные, количество):
            values = json.loads(данные)
            _require(len(values) == количество, "Неверное число fake материалов")
            return values

    with SQLiteТорговоеХранилище(":memory:") as store:
        vault = ЗашифрованноеХранилищеВыдачи(
            store, keyring={"test-v1": b"T" * 32}, текущий_ключ_id="test-v1",
            проверить_доступ=lambda actor, platform, order_id: (
                actor == "fake-adapter" and platform == "FakeMarket" and order_id == "sale-1"
            ),
        )
        purchase = ОтветЗакупки(
            "fake-purchase", СостояниеЗакупки.ВЫДАН, 42, 1, 100,
            json.dumps(["SYNTHETIC-SECRET-MATERIAL"]),
        )
        vault.импортировать_поставку(
            "FakeSupplier", purchase, товар_поставщика_id=42,
            локальный_товар_id="digital", декодер=Декодер(),
        )
        order = Заказ("FakeMarket", "sale-1", "digital", 1, СостояниеЗаказа.ОПЛАЧЕН, "order-key")
        _require(store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None), "Снимок оплаты не сохранён")
        store.создать(order, 1)
        product = Product(
            "digital", "Демо материал", "Тест", "fake", "42",
            Decimal("1"), Decimal("2"), "RUB", 1, способ.value, "low", catalog_active=True,
        )
        sends = []

        def получатель(current, snapshot):
            return ПодтверждённыйПолучательМатериала(
                current.площадка, current.идентификатор, snapshot.ревизия, "fake-chat",
            )

        def отправить(recipient, materials, attempt):
            _require(recipient.адресат_id == "fake-chat"
                     and len(materials) == 1
                     and materials[0].материал == "SYNTHETIC-SECRET-MATERIAL",
                     "Адресат или материал fake выдачи не совпал")
            sends.append(attempt.идентификатор)
            if таймаут:
                raise TimeoutError("Синтетический таймаут после передачи")
            return КвитанцияЦифровойВыдачи(
                attempt.идентификатор, recipient, attempt.ключ_идемпотентности,
                "FakeMarket", "fake-message",
            )

        adapter = АдаптерЗащищённойЦифровойВыдачи(
            store, vault, lambda _: product, получатель, отправить,
            способ=способ, actor="fake-adapter", разрешить_передачу=True,
        )
        gateway = ШлюзПровереннойВыдачи(
            store, lambda _: product, адаптеры={способ: adapter}, разрешить_исполнение=True,
        )
        plan = gateway.составить("FakeMarket", "sale-1")
        result, first = gateway.выполнить(plan)
        expected = СостояниеВыдачи.НЕИЗВЕСТНО if таймаут else СостояниеВыдачи.ВЫПОЛНЕНА
        _require(first and result.состояние is expected and len(sends) == 1,
                 "Результат fake цифровой выдачи не подтверждён")
        reserve = store.получить_резерв(result.резерв_id)
        _require(reserve is not None and reserve.состояние.value == ("manual_review" if таймаут else "consumed"),
                 "Резерв fake цифровой выдачи имеет неверное состояние")
        try:
            gateway.выполнить(plan)
        except ValueError:
            pass
        else:
            raise RuntimeError("Повторная цифровая выдача не отклонена")
        _require(len(sends) == 1 and store.проверить_целостность().здорово,
                 "Повторная отправка или нарушение целостности склада")
        with closing(store._подключиться()) as db:
            _require("SYNTHETIC-SECRET-MATERIAL" not in "\n".join(db.iterdump()),
                     "Материал попал в журнал открытым текстом")


def _проверить_цифровые_привязки_площадок():
    product = Product(
        "digital-bundle", "Ключи", "Демо пакет", "fake", "bundle",
        1, 2, "RUB", 9, СпособВыдачи.KEY.value, "low",
        funpay_lot_id="900004", funpay_units_per_item=3,
        playerok_item_id="demo-item-004", playerok_units_per_item=3, catalog_active=True,
    )
    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы(product.product_id, [f"key-{i}" for i in range(9)])
        for platform, listing, sales in (("FunPay", "900004", 2), ("Playerok", "demo-item-004", 1)):
            purchase = ПодтверждённаяПокупка(platform, "DIGITAL1", listing, sales, True)
            order = проецировать_цифровую_покупку(purchase, (product,))
            _require(order.количество == sales * 3, "Количество цифрового товара не совпало")
            event_id = platform + ":digital-1:paid"
            event = СобытиеЗаказа(ТорговоеСобытие(platform, event_id, "paid", event_id, "DIGITAL1"), order)
            market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
            shop = ЛокальныйМагазин(store, market, delivery, namespace=platform)
            market.добавить(event)
            _require(shop.обработать_следующее() == "delivered", "Цифровой заказ не обработан")
            market.повторить(event)
            _require(shop.обработать_следующее() == "повтор_игнорирован" and delivery.вызовы == 1,
                     "Повтор цифрового заказа не заблокирован")
        _require(not store.свободные_единицы(product.product_id) and store.проверить_целостность().здорово,
                 "Общий цифровой склад не совпал")


def _проверить_возвраты_funpay():
    from services.funpay_inbox_consumer import (
        FunPayInboxConsumer, событие_оплаты_funpay, событие_возврата_funpay,
    )
    from services.funpay_order_reader import (
        проверить_цифровой_ответ_funpay, проверить_ответ_возврата_funpay,
    )
    from services.sqlite_task_queue import SQLiteОчередьЗадач

    product = Product(
        "refund-bundle", "Ключи", "Демо пакет", "fake", "bundle",
        1, 2, "RUB", 4, СпособВыдачи.KEY.value, "low",
        funpay_lot_id="900004", funpay_units_per_item=2, catalog_active=True,
    )
    def ответ(identity, status):
        offer = {"WRONGLOT": 900005, "NOLOT": None}.get(identity, 900004)
        return {"status": "SUCCESS", "data": {identity: {
            "order_uid": identity, "status": status, "seller": {"user_id": 42},
            "type_data": {"offer_id": offer, "amount": 1},
        }}}

    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы(product.product_id, ["refund-unit-" + str(i) for i in range(4)])
        queue = SQLiteОчередьЗадач(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
        refund_confirmed = [False]
        consumer = FunPayInboxConsumer(
            store, очередь=queue, загрузить_каталог=lambda: (product,),
            проверить_покупку=lambda identity: проверить_цифровой_ответ_funpay(
                ответ(identity, "paid"), identity, 42, использовать_поле_лота=True,
            ),
            проверить_возврат=lambda identity: проверить_ответ_возврата_funpay(
                ответ(identity, "refunded"), identity, 42, использовать_поле_лота=True,
            ) if refund_confirmed[0] else None,
        )
        for identity in ("WRONGLOT", "NOLOT"):
            _require(queue.поставить(событие_оплаты_funpay(identity)), "Событие не поставлено в очередь")
            result = consumer.обработать()
            _require(result.ручная_проверка == 1
                     and store.получить_резерв_заказа("FunPay", identity) is None,
                     "Заказ без подходящего лота изменил склад")
        for identity in ("REFUND01", "REFUND02"):
            _require(queue.поставить(событие_оплаты_funpay(identity)), "Оплата не поставлена в очередь")
            _require(consumer.обработать().завершено == 1, "Оплаченный заказ не зарезервирован")
        first = store.получить_резерв_заказа("FunPay", "REFUND01")
        second = store.получить_резерв_заказа("FunPay", "REFUND02")
        snapshot = store.получить_снимок_заказа("FunPay", "REFUND02")
        _require(first is not None and second is not None and snapshot is not None,
                 "Резервы не найдены")
        # Записываем только намерение. Транспорт выдачи не вызывается.
        _, started = store.начать_выдачу(
            snapshot.заказ, second.идентификатор, "fake-refund-attempt", ожидаемый_снимок=snapshot,
        )
        _require(started, "Не создано намерение тестовой выдачи")
        for identity, expected in (("REFUND01", "released"), ("REFUND02", "review")):
            event = событие_возврата_funpay(identity)
            _require(queue.поставить(event), "Возврат не поставлен в очередь")
            if identity == "REFUND01":
                _require(consumer.обработать().ручная_проверка == 1, "Неподтверждённый возврат принят")
                _повторить_неподтверждённый_возврат(store, event)
                _require(consumer.обработать().ручная_проверка == 1,
                         "Повтор без подтверждения возврата принят")
                _повторить_неподтверждённый_возврат(store, event)
                _require(store.получить_резерв_заказа("FunPay", identity) == first
                         and not store.свободные_единицы(product.product_id),
                         "Повтор сверки изменил резерв до подтверждения")
                refund_confirmed[0] = True
            result = consumer.обработать()
            if expected == "released":
                _require(result.завершено == 1, "Возврат не обработан")
            else:
                _require(result.ручная_проверка == 1, "Возврат после начала выдачи не заблокирован")
            _require(not queue.поставить(event) and consumer.обработать().проверено == 0,
                     "Повтор возврата обработан дважды")
        _require(store.получить_резерв_заказа("FunPay", "REFUND01").состояние is СостояниеРезерва.ОСВОБОЖДЁН,
                 "Безопасный резерв не освобождён")
        _require(store.получить_резерв_заказа("FunPay", "REFUND02").состояние is СостояниеРезерва.СОЗДАН
                 and len(store.свободные_единицы(product.product_id)) == 2,
                 "Товар с начатой выдачей вернулся на склад")
        _require(store.проверить_целостность().здорово, "Нарушена целостность склада после возврата")


def _проверить_аттестации_funpay():
    from services.funpay_inbox_consumer import (
        FunPayInboxConsumer, событие_оплаты_funpay, событие_возврата_funpay,
    )
    from services.funpay_order_reader import (
        проверить_цифровой_ответ_funpay, проверить_ответ_возврата_funpay,
    )
    from services.funpay_reviewed_bindings import FunPayReviewedBindings
    from services.sqlite_task_queue import SQLiteОчередьЗадач

    product = Product(
        "reviewed-bundle", "Ключи", "Демо пакет", "fake", "bundle",
        1, 2, "RUB", 4, СпособВыдачи.KEY.value, "low",
        funpay_lot_id="900004", funpay_units_per_item=2, catalog_active=True,
    )
    bindings = FunPayReviewedBindings()

    def attest(identity, quantity=1, seller=42):
        bindings.change({"action": "attest", "order_id": identity, "seller_id": seller,
                         "lot_id": "900004", "quantity": quantity, "reference": "demo-review",
                         "revision": bindings.status()["revision"], "confirm": True})

    def payload(identity, status):
        # Намеренно противоречивое поле лота не используется режимом аттестации.
        return {"status": "SUCCESS", "data": {identity: {
            "order_uid": identity, "status": status, "seller": {"user_id": 42},
            "type_data": {"offer_id": 999999, "amount": 1},
        }}}

    attest("REVIEW01")
    attest("WRONGQTY", quantity=2)
    attest("WRONGUSR", seller=99)
    attest("REVOKED1")
    bindings.change({"action": "revoke", "order_id": "REVOKED1", "seller_id": 42,
                     "revision": bindings.status()["revision"], "confirm": True})
    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы(product.product_id, ["review-unit-1", "review-unit-2"])
        queue = SQLiteОчередьЗадач(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
        consumer = FunPayInboxConsumer(
            store, очередь=queue, загрузить_каталог=lambda: (product,),
            проверить_покупку=lambda identity: проверить_цифровой_ответ_funpay(
                payload(identity, "paid"), identity, 42, источник_связи=bindings.lookup),
            проверить_возврат=lambda identity: проверить_ответ_возврата_funpay(
                payload(identity, "refunded"), identity, 42, источник_связи=bindings.lookup),
        )
        for identity in ("WRONGQTY", "WRONGUSR", "REVOKED1", "NOATTEST"):
            event = событие_оплаты_funpay(identity)
            _require(queue.поставить(event), "Проверочное событие не поставлено")
            _require(consumer.обработать().ручная_проверка == 1
                     and store.получить_резерв_заказа("FunPay", identity) is None,
                     "Неподтверждённая аттестация изменила резерв")
            _require(not queue.поставить(event), "Повтор события принят")
        paid = событие_оплаты_funpay("REVIEW01")
        _require(queue.поставить(paid) and consumer.обработать().завершено == 1,
                 "Аттестованный заказ не зарезервирован")
        reservation = store.получить_резерв_заказа("FunPay", "REVIEW01")
        _require(reservation is not None and not store.свободные_единицы(product.product_id),
                 "Количество резерва не совпало")
        _require(not queue.поставить(paid) and consumer.обработать().проверено == 0,
                 "Повтор оплаты создал новый резерв")
        refund = событие_возврата_funpay("REVIEW01")
        _require(queue.поставить(refund) and consumer.обработать().завершено == 1,
                 "Подтверждённый возврат не обработан")
        _require(not queue.поставить(refund) and len(store.свободные_единицы(product.product_id)) == 2
                 and store.проверить_целостность().здорово, "Возврат нарушил целостность склада")


def _проверить_повтор_playerok_и_общий_склад():
    from types import SimpleNamespace
    from services.playerok_deal_reader import PlayerokDealReader
    from services.playerok_event_adapter import нормализовать_playerok_событие
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.playerok_reviewed_quantities import PlayerokReviewedQuantities
    from services.funpay_inbox_consumer import FunPayInboxConsumer, событие_оплаты_funpay
    from services.funpay_order_reader import проверить_цифровой_ответ_funpay
    from services.funpay_reviewed_bindings import FunPayReviewedBindings

    product = Product("shared-review", "Ключи", "Демо", "fake", "bundle", 1, 2, "RUB", 2,
                      СпособВыдачи.KEY.value, "low", catalog_active=True,
                      funpay_lot_id="900004", funpay_units_per_item=2,
                      playerok_item_id="listing-1", playerok_units_per_item=2)
    record = {"deal_id": "deal-1", "item_id": "listing-1", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    event = нормализовать_playerok_событие(dict(record, event_type="ITEM_PAID", status="paid"))
    quantities = PlayerokReviewedQuantities()
    bindings = FunPayReviewedBindings()
    bindings.change(dict(action="attest", order_id="REVIEW01", seller_id=42, lot_id="900004",
                         quantity=1, reference="demo-review", revision=0, confirm=True))
    paid, outgoing = object(), object()
    deal = SimpleNamespace(id="deal-1", direction=outgoing, status=paid, has_problem=False,
                           item=SimpleNamespace(id="listing-1", user=SimpleNamespace(id="seller-1")))
    calls = []

    class Client:
        async def get_me(self, *, force_reload):
            calls.append("account")
            return SimpleNamespace(id="seller-1")

        async def get_deal(self, identity):
            calls.append(identity)
            return deal

        async def close(self):
            calls.append("close")

    reader = PlayerokDealReader(lambda _: Client(), token="synthetic-only")

    def quantity(identity):
        proof = quantities.lookup(identity, record["item_id"])
        if proof is None:
            return None
        result = reader.сверить(identity, record, deal_type=SimpleNamespace,
                              paid_status=paid, out_direction=outgoing)
        return proof if result["подтверждено"] else None

    refund_status = object()

    def refund(identity, local_record):
        return reader.сверить_возврат(identity, local_record, deal_type=SimpleNamespace,
                                      refund_status=refund_status, out_direction=outgoing)

    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы(product.product_id, ["shared-1", "shared-2"])
        player = PlayerokInboxConsumer(store, загрузить_ledger=lambda: {"orders": {"deal-1": record}},
            загрузить_каталог=lambda: (product,), загрузить_количество=quantity)
        _require(store.принять_событие(event) and player.обработать().ручная_проверка == 1,
                 "Оплата без подтверждения не остановлена")
        _require(not calls and store.получить_резерв_заказа("Playerok", "deal-1") is None,
                 "Без подтверждения выполнена проверка SDK или резерв")
        quantities.change(dict(action="attest", deal_id="deal-1", item_id="listing-1", quantity=1,
                               reference="demo-review", revision=0, confirm=True))
        deal.item.user.id = "another-seller"
        try:
            reader.сверить("deal-1", record, deal_type=SimpleNamespace,
                          paid_status=paid, out_direction=outgoing)
        except ValueError:
            pass
        else:
            raise RuntimeError("Чужой владелец сделки принят")
        _require(store.получить_резерв_заказа("Playerok", "deal-1") is None,
                 "Чужая сделка изменила резерв")
        deal.item.user.id = "seller-1"
        calls.clear()
        _require(store.повторить_сверку_оплаты_playerok(event), "Повтор сверки не поставлен")
        _require(player.обработать().завершено == 1 and calls == ["account", "deal-1", "close"],
                 "Сделка Playerok не сверена")
        _require(store.получить_выдачу_заказа("Playerok", "deal-1") is None,
                 "Сверка запустила выдачу")
        payload = {"status": "SUCCESS", "data": {"REVIEW01": {
            "order_uid": "REVIEW01", "status": "paid", "seller": {"user_id": 42},
            "type_data": {"amount": 1},
        }}}
        funpay = FunPayInboxConsumer(store, загрузить_каталог=lambda: (product,),
            проверить_покупку=lambda identity: проверить_цифровой_ответ_funpay(
                payload, identity, 42, источник_связи=bindings.lookup))
        _require(store.принять_событие(событие_оплаты_funpay("REVIEW01"))
                 and funpay.обработать().ручная_проверка == 1,
                 "FunPay повторно зарезервировал занятый склад")
        _require(store.получить_резерв_заказа("FunPay", "REVIEW01") is None
                 and not store.свободные_единицы(product.product_id)
                 and store.проверить_целостность().здорово, "Нарушена целостность общего склада")
        record.update(platform_status="rolled_back", fulfillment_status="rolled_back")
        _require(not refund("deal-1", record), "Оплаченная сделка ошибочно подтверждена как возврат")
        player = PlayerokInboxConsumer(store, загрузить_ledger=lambda: {"orders": {"deal-1": record}},
            загрузить_каталог=lambda: (product,), проверить_возврат=refund)
        refund_event = нормализовать_playerok_событие(
            dict(record, event_type="DEAL_ROLLED_BACK", status="rolled_back"))
        _require(store.принять_событие(refund_event) and player.обработать().ручная_проверка == 1,
                 "Неподтверждённый возврат Playerok не остановлен")
        _повторить_неподтверждённый_возврат(store, refund_event)
        _require(player.обработать().ручная_проверка == 1,
                 "Повтор без подтверждения возврата Playerok принят")
        _повторить_неподтверждённый_возврат(store, refund_event)
        _require(not store.свободные_единицы(product.product_id)
                 and store.получить_резерв_заказа("Playerok", "deal-1").состояние is СостояниеРезерва.СОЗДАН,
                 "Повтор возврата Playerok изменил резерв до подтверждения")
        deal.status = refund_status
        deal.item.user.id = "another-seller"
        try:
            refund("deal-1", record)
        except ValueError:
            pass
        else:
            raise RuntimeError("Возврат чужой сделки принят")
        deal.item.user.id = "seller-1"
        _require(player.обработать().завершено == 1,
                 "Подтверждённый возврат Playerok не обработан")
        _require(not store.принять_событие(refund_event)
                 and len(store.свободные_единицы(product.product_id)) == 2
                 and store.проверить_целостность().здорово, "Повтор возврата нарушил общий склад")


def _проверить_профильный_steam_в_песочнице():
    """Проверить реальный профильный барьер на подставном HTTP и копии SQLite."""
    from dataclasses import replace
    from services.delivery_execution import ИсполнительВыдачи
    from services.marketplace_order_adapter import проецировать_funpay_заказ
    from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
    from services.steam_asset_identity import сформировать_идентификатор_единицы
    from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
    from services.steam_profile_delivery import создать_предложение_для_подтверждённого_резерва
    from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
    from services.steam_profile_trade_transport import SteamProfileTradeTransport
    from services.steam_session_registry import SteamSessionRegistry
    from services.steam_set_product_rules import SteamSetProductRules
    from services.steam_trade_adapter import SteamTradeAdapter

    owner, buyer = "76561198000000001", "76561197960265851"
    assets = ("101", "102", "103", "104")
    units = tuple(сформировать_идентификатор_единицы(owner, a) for a in assets)
    cards = tuple(SteamInventoryCard(unit, asset, "Демо", "Карта", str(10 + i % 2), "0")
                  for i, (unit, asset) in enumerate(zip(units, assets, strict=True)))
    rules = SteamSetProductRules({"version": 1, "products": {"steam-set": [["10", "0"], ["11", "0"]]}},
                                 ["steam-set"])
    snapshots = ПодтверждённыеСнимкиПрофилейSteam(
        ("demo",), (SteamAccountInventorySnapshot(owner, cards),), (owner,), {owner: "Демо"},
    )
    sessions = SteamSessionRegistry(lambda _owner, _cookie: True)
    sessions.register(owner, f"{owner}||synthetic-cookie")
    form = {"partner": buyer, "sessionid": "a" * 24,
            "trade_offer_create_params": '{"trade_offer_access_token":"demo"}',
            "json_tradeoffer": json.dumps({"me": {"assets": [
                {"appid": 753, "contextid": "6", "amount": 1, "assetid": a} for a in assets
            ], "currency": []}, "them": {"assets": [], "currency": []}})}
    headers = {"Referer": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=demo"}

    class Ответ:
        status_code = 200

        @staticmethod
        def json():
            return {"tradeofferid": "9876543210"}

    for timeout in (False, True):
        calls = []

        def fake_post(*args, **kwargs):
            calls.append(1)
            _require(kwargs["data"]["partner"] == buyer and kwargs["cookies"]["steamLoginSecure"] ==
                     f"{owner}||synthetic-cookie", "Подставной транспорт получил чужого адресата или профиль")
            if timeout:
                raise TimeoutError("synthetic")
            return Ответ()

        record = {"key": "fp-order-ABCD1234", "funpay_order_number": "ABCD1234", "sets_total": 2,
                  "status": "awaiting_input", "steam_trade_partner_id": "123", "expected_steam_partner_id": "123",
                  "expected_recipient_verification": {"source": "admin_independent_attestation",
                      "expected_partner_id": "123", "verified_by": 7, "verified_at": 100},
                  "reservation": {"steamid64": owner, "asset_ids": list(assets)}}
        order = проецировать_funpay_заказ(record, товар_id="steam-set").заказ
        adapter = SteamTradeAdapter(SteamProfileTradeTransport(fake_post, sessions, allow_live_offers=True))
        with SQLiteТорговоеХранилище(":memory:") as store:
            store.добавить_единицы("steam-set", units)
            reservations = SteamInventoryReservationAdapter(store)
            reserve = reservations.зарезервировать_наборы(order, "demo-steam-reserve", owner, assets, карт_на_наборе=2)
            record.update(core_reservation_id=reserve.идентификатор, status="sending")
            order = проецировать_funpay_заказ(record, товар_id="steam-set").заказ

            def send(attempt):
                return создать_предложение_для_подтверждённого_резерва(
                    заказ=order, запись_funpay=record, хранилище=store, адаптер_резерва=reservations,
                    реестр_сессий=sessions, адаптер_выдачи=adapter, данные_формы=form, заголовки=headers,
                    правила_steam=rules, снимки_steam=snapshots, попытка=attempt, сейчас=200,
                )

            if timeout:
                attempt, allowed = store.начать_выдачу(order, reserve.идентификатор, "demo-steam-delivery")
                _require(allowed and send(attempt).исход == "unknown", "Таймаут Steam не распознан")
                # Имитируем остановку до записи ответа, затем восстанавливаем копию.
                with closing(connect(":memory:")) as backup:
                    with closing(store._подключиться()) as source:
                        source.backup(backup)
                    with SQLiteТорговоеХранилище(":memory:") as restored:
                        with closing(restored._подключиться()) as target:
                            backup.backup(target)
                        report = МенеджерВосстановленияТорговогоЯдра(
                            restored, пространства=("FunPay",),
                        ).восстановить_перед_запуском(старый_процесс_остановлен=True)
                        _require(report.незавершённых_выдач_переведено_в_unknown == 1,
                                 "Неопределённая выдача Steam не восстановлена")
                        _, repeated = ИсполнительВыдачи(restored).выполнить(
                            order, reserve, "demo-steam-delivery", lambda _: _require(False, "Повтор Steam"),
                        )
                        _require(not repeated, "Повтор Steam разрешён")
            else:
                def deliver(attempt):
                    result = send(attempt)
                    _require(result.исход == "created" and result.offer_id, "Предложение Steam не создано в демо")
                    return replace(attempt, состояние=СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА,
                                   внешний_провайдер="steam", внешняя_ссылка=result.offer_id)

                result, first = ИсполнительВыдачи(store).выполнить(order, reserve, "demo-steam-delivery", deliver)
                _require(first and result.состояние is СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА,
                         "Предложение Steam не создано или не оставлено на ручной проверке")
                _, repeated = ИсполнительВыдачи(store).выполнить(order, reserve, "demo-steam-delivery", deliver)
                _require(not repeated, "Повтор Steam разрешён")
            _require(len(calls) == 1 and store.проверить_целостность().здорово,
                     "Повторный вызов Steam или повреждение склада")


def выполнить_сценарии_магазина() -> tuple[str, ...]:
    """Запустить проверки на SQLite в памяти без доступа к данным магазина."""
    steps = []
    with SQLiteТорговоеХранилище(":memory:") as store:
        market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
        shop = ЛокальныйМагазин(store, market, delivery, namespace="FunPay")
        gateway = ЛокальныйПлатёжныйШлюз()
        pending = gateway.создать_платёж(
            Заказ(
                "FunPay", "fp-1", "demo-product", 1, СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, "order:FunPay:fp-1"
            ), "payment-1", "10", "RUB",
        )
        store.добавить_единицы("demo-product", ["demo-unit-1"])
        market.добавить(pending)
        _require(shop.обработать_следующее() == "ожидает_оплаты" and delivery.вызовы == 0,
                 "Неоплаченный заказ дошёл до выдачи")
        paid = gateway.подтвердить_оплату("payment-1")
        _require(gateway.создать_платёж(pending.заказ, "payment-1", "10", "RUB") == paid,
                 "Повтор создания изменил результат оплаты")
        market.добавить(paid)
        _require(shop.обработать_следующее() == "delivered", "Оплаченный заказ не обработан")
        market.повторить(paid)
        _require(shop.обработать_следующее() == "повтор_игнорирован" and delivery.вызовы == 1,
                 "Повтор события привёл к повторной выдаче")
        steps.append("FunPay · оплата, повтор создания и повтор события проверены, выдача выполнена один раз.")

        other_market = ЛокальнаяПлощадка()
        other_delivery = ЛокальнаяВыдача([
            СостояниеВыдачи.ВЫПОЛНЕНА,
            СостояниеВыдачи.ВЫПОЛНЕНА,
        ])
        other = ЛокальныйМагазин(store, other_market, other_delivery, namespace="Playerok")
        order = _event("Playerok", "po-1")
        other_market.добавить(order)
        _require(other.обработать_следующее() == "недостаточно_товара" and other_delivery.вызовы == 0,
                 "Один остаток зарезервирован дважды")
        store.добавить_единицы("demo-product", ["demo-unit-2"])
        _require(other.обработать_следующее() == "delivered", "Отложенный заказ не обработан")
        _require(other_delivery.вызовы == 1, "Повторная выдача Playerok")
        steps.append("Playerok · общий остаток защищён, после пополнения заказ обработан.")

        for kind, state in (("cancelled", СостояниеЗаказа.ОТМЕНЁН), ("refunded", СостояниеЗаказа.ВОЗВРАТ)):
            identity = f"po-{kind}"
            store.добавить_единицы("demo-product", [f"unit-{kind}"])
            order = _event("Playerok", identity)
            reserve = store.создать(order.заказ, 1)
            other_market.добавить(_event("Playerok", identity, kind, state))
            _require(other.обработать_следующее() == "резерв_освобождён", "Резерв не освобождён")
            _require(store.получить_резерв(reserve.идентификатор).состояние.value == "released",
                     "Состояние резерва не изменилось")
        steps.append("Отмена и возврат до выдачи освободили подтверждённые резервы.")
        retry_after_timeout = _event("Playerok", "timeout-retry")
        other_market.добавить(retry_after_timeout)
        free_units_before_timeout = store.свободные_единицы("demo-product")
        other_market.сорвать_следующий_опрос()
        try:
            other.обработать_следующее()
        except TimeoutError:
            pass
        else:
            raise RuntimeError("Таймаут площадки не обнаружен")
        _require(
            store.свободные_единицы("demo-product") == free_units_before_timeout
            and other_delivery.вызовы == 1,
            "Таймаут изменил склад или запустил выдачу",
        )
        retry_status = other.обработать_следующее()
        _require(
            retry_status == "delivered" and other_delivery.вызовы == 2,
            f"Заказ после временного таймаута не обработан ровно один раз ({retry_status})",
        )
        _require(
            other.обработать_следующее() == "очередь_пуста"
            and other_delivery.вызовы == 2
            and len(store.свободные_единицы("demo-product")) == len(free_units_before_timeout) - 1
            and store.проверить_целостность().здорово,
            "Повторный опрос потерял или повторно выдал заказ",
        )
        steps.append(
            "Временный таймаут площадки не потерял заказ: повторный опрос выдал его ровно один раз."
        )

    _проверить_цифровые_привязки_площадок()
    steps.append("Цифровые пакеты FunPay и Playerok списали точное число единиц общего fake-склада. Повторы заблокированы.")
    _проверить_аттестации_funpay()
    steps.append("FunPay · аттестации, повторы и возврат сверены с общим складом.")
    _проверить_повтор_playerok_и_общий_склад()
    steps.append("Playerok · повторная сверка подтверждена, конфликт склада с FunPay заблокирован. Возврат повторно проверен.")
    _проверить_возвраты_funpay()
    steps.append("Возвраты FunPay освобождают только безопасный резерв. Повтор сверки и блокировка начатой выдачи проверены.")
    _проверить_отказ_оплаты()
    steps.append("Неуспешная оплата и её повтор не привели к выдаче.")
    _проверить_поставщика_и_не_steam_товар()
    steps.append("Таймаут поставщика не изменил склад. Локальный цифровой товар обработан без ASF.")
    _проверить_перезапуск_очереди()
    steps.append("Очередь восстановлена из копии. Старая аренда отклонена, выдача выполнена один раз.")
    _проверить_восстановление_двух_площадок()
    steps.append("Очереди FunPay и Playerok восстановлены с одинаковыми ID. Общий склад остался целым.")
    _проверить_возврат_после_выдачи()
    steps.append("Возврат после выдачи направлен на проверку. Использованный товар остался заблокирован.")
    for method, label in (
        (СпособВыдачи.KEY, "Ключи"),
        (СпособВыдачи.DIGITAL_MATERIAL, "Цифровые материалы"),
        (СпособВыдачи.INSTRUCTIONS, "Инструкции"),
    ):
        _проверить_защищённую_цифровую_выдачу(method)
        steps.append(label + " · адресат и квитанция подтверждены, повтор заблокирован.")
    _проверить_защищённую_цифровую_выдачу(СпособВыдачи.KEY, таймаут=True)
    steps.append("Таймаут цифровой выдачи требует сверки. Повторная отправка заблокирована.")

    _проверить_восстановление_и_сверку()
    steps.append("Резервная копия восстановлена. Неопределённая выдача подтверждена оператором без повторной отправки.")
    _проверить_профильный_steam_в_песочнице()
    steps.append("Steam · предложение и таймаут проверены подставным транспортом. После восстановления повтор заблокирован.")
    _проверить_восстановление_steam_резерва_playerok()
    steps.append("Playerok · Steam-резерв пяти наборов восстановлен. Возврат освобождает карты только после проверки.")
    return tuple(steps)


def _проверить_восстановление_и_сверку():
    now = [100.0]
    sent = []
    with closing(connect(":memory:")) as backup:
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as store:
            store.добавить_единицы("demo-product", ["uncertain-unit"])
            market = ЛокальнаяПлощадка()
            class АварийнаяВыдача(ЛокальнаяВыдача):
                def выполнить(self, attempt):
                    # Fake-провайдер принял запрос и сохранил ссылку до обрыва.
                    sent.append(attempt.идентификатор)
                    store.привязать_внешнюю_ссылку(attempt.идентификатор, "fake-provider", "fake-reference")
                    raise SystemExit("Синтетический обрыв выдачи")

            delivery = АварийнаяВыдача()
            shop = ЛокальныйМагазин(store, market, delivery, namespace="FunPay")
            paid = _event("FunPay", "uncertain")
            market.добавить(paid)
            try:
                shop.обработать_следующее()
            except SystemExit as exc:
                _require(str(exc) == "Синтетический обрыв выдачи", "Неожиданная ошибка выдачи")
            else:
                raise RuntimeError("Обрыв выдачи не воспроизведён")
            with closing(store._подключиться()) as source:
                source.backup(backup)
        now[0] = 161.0
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as restored:
            with closing(restored._подключиться()) as target:
                backup.backup(target)
            report = МенеджерВосстановленияТорговогоЯдра(
                restored, пространства=("FunPay",),
            ).восстановить_перед_запуском(старый_процесс_остановлен=True)
            _require(report.незавершённых_выдач_переведено_в_unknown == 1, "Выдача не восстановлена")
            market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
            market.повторить(paid)
            shop = ЛокальныйМагазин(restored, market, delivery, namespace="FunPay")
            _require(shop.обработать_следующее() == "требуется_проверка" and delivery.вызовы == 0,
                     "Неопределённая выдача повторена")
            _require(restored.свободные_единицы("demo-product") == () and restored.проверить_целостность().здорово,
                     "Восстановленный резерв потерян")
            attempt = restored.получить_выдачу_заказа("FunPay", paid.заказ.идентификатор)
            _require(attempt is not None and attempt.состояние is СостояниеВыдачи.НЕИЗВЕСТНО,
                     "Неопределённая попытка не найдена")
            service = АдминистративнаяСверкаВыдачи(restored, lambda actor: actor == 42)
            arguments = dict(operator_id=42, delivery_id=attempt.идентификатор,
                             provider="fake-provider", reference="fake-reference",
                             result=СостояниеВыдачи.ВЫПОЛНЕНА,
                             evidence_source=КатегорияРучнойПроверки.OTHER_READ_ONLY)
            try:
                service.сверить(**dict(arguments, reference="foreign-reference"))
            except КонфликтРезервирования:
                pass
            else:
                raise RuntimeError("Чужая ссылка принята при сверке")
            _require(service.сверить(**arguments), "Подтверждённая fake выдача не сверена")
            _require(not service.сверить(**arguments), "Повторная сверка изменила состояние")
            reserve = restored.получить_резерв(attempt.резерв_id)
            _require(reserve is not None and reserve.состояние.value == "consumed",
                     "Подтверждённый резерв не списан")
            market.повторить(paid)
            _require(shop.обработать_следующее() in {"повтор_игнорирован", "требуется_проверка"}
                     and delivery.вызовы == 0 and len(sent) == 1,
                     "После сверки выполнена повторная отправка")
            _require(restored.проверить_целостность().здорово, "Нарушена целостность после сверки")


if __name__ == "__main__":
    for step in выполнить_сценарии_магазина():
        print(step)
