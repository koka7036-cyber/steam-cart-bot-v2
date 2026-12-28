"""Автоматические сценарии полного локального fake-магазина без внешнего IO."""
from concurrent.futures import ThreadPoolExecutor
import json
import time

import pytest
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра
from services.manual_delivery_reconciliation import (
    АдминистративнаяСверкаВыдачи,
    КатегорияРучнойПроверки,
)
from services.trading_core import Выдача, Заказ, СостояниеЗаказа, СостояниеВыдачи, ТорговоеСобытие
from tests.fakes.local_shop import (
    ЛокальнаяВыдача,
    ЛокальныйМагазин,
    ЛокальныйПлатёжныйШлюз,
    ЛокальнаяПлощадка,
    СобытиеЗаказа,
)
from services.steam_account_inventory import (
    SteamAccountInventoryReader,
    SteamAccountInventorySnapshot,
    SteamInventoryCard,
    сформировать_кэш_инвентаря,
)
from services.steam_account_inventory_projection import проецировать_остатки_снимков
from services.steam_account_routing import SteamAccountReservationRouter
from services.steam_asset_identity import (
    сформировать_идентификатор_единицы,
    разобрать_идентификатор_единицы,
)
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_session_registry import SteamSessionRegistry
from services.steam_profile_trade_transport import SteamProfileTradeTransport
from services.steam_set_product_rules import SteamSetProductRules, SteamSetReservationService
from services.steam_trade_adapter import SteamTradeAdapter


class _FakeSteamOfferResponse:
    status_code = 200

    @staticmethod
    def json():
        return {"tradeofferid": "9876543210"}


def событие(
    order_id: str,
    kind: str = "paid",
    state: СостояниеЗаказа = СостояниеЗаказа.ОПЛАЧЕН,
) -> СобытиеЗаказа:
    order = Заказ("FakeMarket", order_id, "steam-set", 1, state, f"order:{order_id}")
    event = ТорговоеСобытие(
        "FakeMarket", f"event:{order_id}:{kind}", kind, f"event:{order_id}:{kind}", order_id
    )
    return СобытиеЗаказа(event, order)


def магазин(path, *, outcomes=None, clock=None):
    store = (
        SQLiteТорговоеХранилище(path, clock=clock)
        if clock is not None
        else SQLiteТорговоеХранилище(path)
    )
    marketplace = ЛокальнаяПлощадка()
    delivery = ЛокальнаяВыдача(outcomes)
    return store, marketplace, delivery, ЛокальныйМагазин(store, marketplace, delivery)


def test_duplicate_paid_event_delivers_once_and_consumes_reserved_unit(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    assert isinstance(shop.очередь, SQLiteОчередьЗадач)
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("order-1")
    market.добавить(paid)

    assert shop.обработать_следующее() == "delivered"
    market.повторить(paid)
    assert shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert store.проверить_целостность().здорово is True


def test_fake_shop_routes_five_card_set_by_account_and_never_rereserves_after_restart(tmp_path):
    account_a = "76561198000000001"
    account_b = "76561198000000002"
    partial_a = ("101", "102", "103")
    full_b = tuple(str(value) for value in range(201, 206))
    database_path = tmp_path / "steam-routed-shop.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    units = tuple(
        сформировать_идентификатор_единицы(account, asset_id)
        for account, assets in ((account_a, partial_a), (account_b, full_b))
        for asset_id in assets
    )
    store.добавить_единицы("steam-set", units)
    sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    sessions.register(account_a, f"{account_a}%7C%7CFAKE-A")
    sessions.register(account_b, f"{account_b}%7C%7CFAKE-B")

    def cache(account, asset_ids):
        snapshot = SteamAccountInventorySnapshot(
            account,
            tuple(
                SteamInventoryCard(
                    сформировать_идентификатор_единицы(account, asset_id),
                    asset_id, "Игра", f"Карточка {asset_id}",
                )
                for asset_id in asset_ids
            ),
        )
        return сформировать_кэш_инвентаря(snapshot, time.time())

    account_caches = {
        account_a: cache(account_a, partial_a),
        account_b: cache(account_b, full_b),
    }
    product_map = {unit_id: "steam-set" for unit_id in units}
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), sessions,
    )
    routed_accounts = []

    def reserve_exact_units(order, reservation_id):
        route = router.зарезервировать_наборы(
            order,
            reservation_id,
            (account_a, account_b),
            account_caches,
            product_map,
        )
        routed_accounts.append(route.steamid64)
        return route.reservation

    market = ЛокальнаяПлощадка()
    delivery = ЛокальнаяВыдача()
    paid = событие("five-card-account-route")
    market.добавить(paid)
    shop = ЛокальныйМагазин(
        store, market, delivery,
        резервировать_точные_единицы=reserve_exact_units,
    )

    assert shop.обработать_следующее() == "delivered"
    assert routed_accounts == [account_b]
    assert delivery.вызовы == 1
    reservation = store.получить_резерв_заказа("FakeMarket", "five-card-account-route")
    assert reservation is not None
    assert reservation.состояние.value == "consumed"
    assert len(reservation.единицы) == 5
    assert {
        разобрать_идентификатор_единицы(unit_id).steamid64
        for unit_id in reservation.единицы
    } == {account_b}
    assert set(store.свободные_единицы("steam-set")) == set(units[:len(partial_a)])
    assert store.проверить_целостность().здорово is True

    restarted_store = SQLiteТорговоеХранилище(database_path)
    restarted_market = ЛокальнаяПлощадка()
    restarted_market.добавить(paid)
    retried_routes = []

    def should_not_reserve_again(order, reservation_id):
        retried_routes.append((order, reservation_id))
        raise AssertionError("Повтор после рестарта не должен создавать новый резерв")

    restarted_shop = ЛокальныйМагазин(
        restarted_store,
        restarted_market,
        ЛокальнаяВыдача(),
        резервировать_точные_единицы=should_not_reserve_again,
    )
    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    assert retried_routes == []
    assert restarted_store.проверить_целостность().здорово is True


@pytest.mark.parametrize(
    ("quantity", "expected_account"),
    [(1, "76561198000000001"), (5, "76561198000000002")],
)
def test_fake_shop_routes_complete_steam_sets_without_mixing_accounts_and_recovers(
    tmp_path, quantity, expected_account,
):
    account_a = "76561198000000001"
    account_b = "76561198000000002"
    classes = tuple(range(10, 16))
    sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    for account in (account_a, account_b):
        sessions.register(account, f"{account}%7C%7CFAKE")

    def fetch_inventory(account, _cookie, _cursor):
        sets = 2 if account == account_a else 5
        class_ids = classes * sets
        return {
            "success": 1,
            "assets": [
                {"assetid": str(index + 1000), "classid": str(class_id), "instanceid": "0"}
                for index, class_id in enumerate(class_ids)
            ],
            "descriptions": [
                {
                    "classid": str(class_id),
                    "instanceid": "0",
                    "market_hash_name": "Одинаковое название",
                    "tags": [
                        {"internal_name": "item_class_2"},
                        {"internal_name": "cardborder_0"},
                    ],
                }
                for class_id in classes
            ],
        }

    reader = SteamAccountInventoryReader(sessions, fetch_inventory)
    snapshots = reader.получить_несколько((account_a, account_b))
    caches = проецировать_остатки_снимков(snapshots, 1_000)
    product_id = "steam-set"
    rules = SteamSetProductRules(
        {"version": 1, "products": {product_id: [[str(value), "0"] for value in classes]}},
        [product_id],
    )
    all_units = tuple(card.unit_id for snapshot in snapshots for card in snapshot.cards)
    database_path = tmp_path / f"steam-full-sets-{quantity}.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы(product_id, all_units)
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), sessions, clock=lambda: 1_001,
    )
    reservation_service = SteamSetReservationService(router, rules)
    selected_routes = []

    def reserve_full_sets(order, reservation_id):
        route = reservation_service.зарезервировать_из_кэшей(
            order, reservation_id, (account_a, account_b), caches,
        )
        selected_routes.append(route)
        return route.reservation

    order_id = f"complete-steam-set-{quantity}"
    order = Заказ(
        "FakeMarket", order_id, product_id, quantity, СостояниеЗаказа.ОПЛАЧЕН,
        f"order:{order_id}",
    )
    event = ТорговоеСобытие(
        "FakeMarket", f"event:{order_id}:paid", "paid", f"event:{order_id}:paid", order_id,
    )
    paid = СобытиеЗаказа(event, order)
    market = ЛокальнаяПлощадка()
    market.добавить(paid)
    delivery = ЛокальнаяВыдача()
    shop = ЛокальныйМагазин(
        store, market, delivery, резервировать_точные_единицы=reserve_full_sets,
    )

    assert shop.обработать_следующее() == "delivered"
    assert delivery.вызовы == 1
    assert len(selected_routes) == 1
    route = selected_routes[0]
    assert route.steamid64 == expected_account
    reservation = store.получить_резерв_заказа("FakeMarket", order_id)
    assert reservation is not None and reservation.состояние.value == "consumed"
    assert len(reservation.единицы) == quantity * len(classes)
    assert {
        разобрать_идентификатор_единицы(unit_id).steamid64
        for unit_id in reservation.единицы
    } == {expected_account}
    assert set(store.свободные_единицы(product_id)) == set(all_units) - set(reservation.единицы)
    assert store.проверить_целостность().здорово

    market.повторить(paid)
    assert shop.обработать_следующее() == "повтор_игнорирован"
    assert len(selected_routes) == 1 and delivery.вызовы == 1

    recovered_store = SQLiteТорговоеХранилище(database_path)
    replay_market = ЛокальнаяПлощадка()
    replay_market.добавить(paid)
    retry_calls = []

    def do_not_route_again(order, reservation_id):
        retry_calls.append((order, reservation_id))
        raise AssertionError("Повтор после восстановления не должен менять маршрут")

    recovered_delivery = ЛокальнаяВыдача()
    recovered_shop = ЛокальныйМагазин(
        recovered_store, replay_market, recovered_delivery,
        резервировать_точные_единицы=do_not_route_again,
    )
    assert recovered_shop.обработать_следующее() == "повтор_игнорирован"
    assert retry_calls == [] and recovered_delivery.вызовы == 0
    assert recovered_store.проверить_целостность().здорово


def test_fake_shop_uses_reserved_account_session_and_reconciles_steam_offer_once(tmp_path):
    account_a = "76561198000000001"
    account_b = "76561198000000002"
    partial_a = ("101", "102", "103")
    full_b = tuple(str(value) for value in range(201, 206))
    database_path = tmp_path / "steam-profile-delivery.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    unit_ids = tuple(
        сформировать_идентификатор_единицы(account, asset_id)
        for account, assets in ((account_a, partial_a), (account_b, full_b))
        for asset_id in assets
    )
    store.добавить_единицы("steam-set", unit_ids)
    sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    cookie_a = f"{account_a}||FAKE-A"
    cookie_b = f"{account_b}||FAKE-B"
    sessions.register(account_a, cookie_a)
    sessions.register(account_b, cookie_b)

    def cache(account, asset_ids):
        snapshot = SteamAccountInventorySnapshot(
            account,
            tuple(
                SteamInventoryCard(
                    сформировать_идентификатор_единицы(account, asset_id),
                    asset_id, "Игра", f"Карточка {asset_id}",
                )
                for asset_id in asset_ids
            ),
        )
        return сформировать_кэш_инвентаря(snapshot, time.time())

    account_caches = {
        account_a: cache(account_a, partial_a),
        account_b: cache(account_b, full_b),
    }
    product_map = {unit_id: "steam-set" for unit_id in unit_ids}
    reservation_adapter = SteamInventoryReservationAdapter(store)
    router = SteamAccountReservationRouter(reservation_adapter, sessions)
    routes = []

    def reserve_exact_units(order, reservation_id):
        route = router.зарезервировать_наборы(
            order,
            reservation_id,
            (account_a, account_b),
            account_caches,
            product_map,
        )
        routes.append(route)
        return route.reservation

    requests = []

    def fake_post(url, **kwargs):
        requests.append((url, kwargs))
        return _FakeSteamOfferResponse()

    class FakeSteamDelivery:
        вызовы = 0

        def выполнить(self, attempt):
            self.вызовы += 1
            route = routes[0]
            assets = reservation_adapter.asset_ids_для_резерва_сессии(
                route.reservation, sessions, route.steamid64,
            )
            session_id = "a" * 24
            trade_offer = {
                "newversion": True,
                "version": 2,
                "me": {
                    "assets": [
                        {"appid": 753, "contextid": "6", "amount": 1, "assetid": asset}
                        for asset in assets
                    ],
                    "currency": [],
                    "ready": False,
                },
                "them": {"assets": [], "currency": [], "ready": False},
            }
            response = SteamTradeAdapter(
                SteamProfileTradeTransport(fake_post, sessions, allow_live_offers=True)
            ).create_offer_for_account(
                steamid64=route.steamid64,
                expected_recipient_steamid64="76561197960265851",
                data={
                    "sessionid": session_id,
                    "partner": "76561197960265851",
                    "json_tradeoffer": json.dumps(trade_offer),
                    "trade_offer_create_params": json.dumps({"trade_offer_access_token": "FAKE-TOKEN"}),
                },
                headers={"Referer": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=FAKE-TOKEN"},
            )
            assert response.исход == "created"
            store.привязать_внешнюю_ссылку(
                attempt.идентификатор, "steam_trade_offer", response.offer_id,
            )
            # Offer creation is not proof of accepted delivery: quarantine the
            # exact reserve until a read-only Steam status is checked.
            return Выдача(
                attempt.идентификатор,
                attempt.заказ_id,
                attempt.резерв_id,
                attempt.ключ_идемпотентности,
                СостояниеВыдачи.НЕИЗВЕСТНО,
                "steam_trade_offer",
                response.offer_id,
            )

    delivery = FakeSteamDelivery()
    paid = событие("profile-bound-steam-offer")
    market = ЛокальнаяПлощадка()
    market.добавить(paid)
    shop = ЛокальныйМагазин(
        store, market, delivery,
        резервировать_точные_единицы=reserve_exact_units,
    )

    assert shop.обработать_следующее() == "unknown"
    assert routes[0].steamid64 == account_b
    assert delivery.вызовы == 1
    assert len(requests) == 1
    url, request = requests[0]
    assert url == "https://steamcommunity.com/tradeoffer/new/send"
    assert request["cookies"] == {"sessionid": "a" * 24, "steamLoginSecure": cookie_b}
    assert cookie_a not in str(request["cookies"])
    sent_assets = tuple(
        item["assetid"]
        for item in json.loads(request["data"]["json_tradeoffer"])["me"]["assets"]
    )
    assert sent_assets == tuple(asset for asset in full_b)
    saved_delivery = store.получить_выдачу_заказа("FakeMarket", paid.заказ.идентификатор)
    assert saved_delivery.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert saved_delivery.внешняя_ссылка == "9876543210"
    assert cookie_b.encode() not in database_path.read_bytes()

    recovery_store = SQLiteТорговоеХранилище(database_path)
    recovered_reservation = recovery_store.получить_резерв_заказа(
        "FakeMarket", paid.заказ.идентификатор,
    )
    recovery_sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    recovery_sessions.register(account_b, cookie_b)
    recovered_profile = SteamInventoryReservationAdapter(
        recovery_store,
    ).восстановить_профиль_резерва(recovered_reservation, recovery_sessions)
    assert recovered_profile.steamid64 == account_b
    assert recovered_profile.asset_ids == full_b
    assert recovery_store.свободные_единицы("steam-set") == tuple(
        сформировать_идентификатор_единицы(account_a, asset_id)
        for asset_id in partial_a
    )
    assert len(requests) == 1

    reconciliation = АдминистративнаяСверкаВыдачи(store, lambda actor: actor == 42)
    assert reconciliation.сверить(
        operator_id=42,
        delivery_id=saved_delivery.идентификатор,
        provider="steam_trade_offer",
        reference="9876543210",
        result=СостояниеВыдачи.ВЫПОЛНЕНА,
        evidence_source=КатегорияРучнойПроверки.STEAM_HISTORY,
    ) is True
    assert store.получить_резерв_заказа("FakeMarket", paid.заказ.идентификатор).состояние.value == "consumed"
    assert store.проверить_целостность().здорово is True

    restarted_store = SQLiteТорговоеХранилище(database_path)
    replay_market = ЛокальнаяПлощадка()
    replay_market.добавить(paid)
    retried_routes = []

    def should_not_reserve_again(order, reservation_id):
        retried_routes.append((order, reservation_id))
        raise AssertionError("Повтор события не должен выбирать профиль или создавать резерв")

    replay_delivery = FakeSteamDelivery()
    replay_shop = ЛокальныйМагазин(
        restarted_store,
        replay_market,
        replay_delivery,
        резервировать_точные_единицы=should_not_reserve_again,
    )
    assert replay_shop.обработать_следующее() == "повтор_игнорирован"
    assert retried_routes == []
    assert replay_delivery.вызовы == 0
    assert len(requests) == 1


def test_payment_pending_does_not_reserve_and_later_paid_event_delivers(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    pending = событие("payment-flow", "payment_pending", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ)
    market.добавить(pending)

    assert shop.обработать_следующее() == "ожидает_оплаты"
    assert store.получить_заказ("FakeMarket", "payment-flow") is None
    assert store.свободные_единицы("steam-set") == ("fake-asset",)
    assert delivery.вызовы == 0

    market.добавить(событие("payment-flow", "paid", СостояниеЗаказа.ОПЛАЧЕН))
    assert shop.обработать_следующее() == "delivered"
    assert store.получить_заказ("FakeMarket", "payment-flow") is not None
    assert store.свободные_единицы("steam-set") == ()
    assert delivery.вызовы == 1


def test_fake_payment_gateway_emits_idempotent_payment_lifecycle(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "fake-payment.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    gateway = ЛокальныйПлатёжныйШлюз()
    order = событие("gateway-flow", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ

    pending = gateway.создать_платёж(order, "payment-1", "12.50", "RUB")
    assert gateway.создать_платёж(order, "payment-1", "12.50", "RUB") == pending
    market.добавить(pending)
    assert shop.обработать_следующее() == "ожидает_оплаты"
    assert store.свободные_единицы("steam-set") == ("fake-asset",)
    assert delivery.вызовы == 0

    paid = gateway.подтвердить_оплату("payment-1")
    assert gateway.подтвердить_оплату("payment-1") == paid
    market.добавить(paid)
    assert shop.обработать_следующее() == "delivered"
    market.повторить(paid)
    assert shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1


def test_fake_payment_decline_keeps_order_retryable_without_reserving(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "fake-payment-decline.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    gateway = ЛокальныйПлатёжныйШлюз()
    order = событие("payment-retry", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ

    market.добавить(gateway.создать_платёж(order, "payment-declined", "5.00", "RUB"))
    assert shop.обработать_следующее() == "ожидает_оплаты"
    market.добавить(gateway.отклонить_оплату("payment-declined"))
    assert shop.обработать_следующее() == "оплата_не_прошла"
    assert store.получить_заказ("FakeMarket", "payment-retry") is None
    assert store.свободные_единицы("steam-set") == ("fake-asset",)
    assert delivery.вызовы == 0

    market.добавить(gateway.создать_платёж(order, "payment-retry-2", "5.00", "RUB"))
    assert shop.обработать_следующее() == "ожидает_оплаты"
    market.добавить(gateway.подтвердить_оплату("payment-retry-2"))
    assert shop.обработать_следующее() == "delivered"
    assert delivery.вызовы == 1


def test_fake_payment_gateway_rejects_conflicting_replay_and_terminal_reversal():
    gateway = ЛокальныйПлатёжныйШлюз()
    order = событие("payment-conflict", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ
    gateway.создать_платёж(order, "payment-1", "12.50", "RUB")

    with pytest.raises(ValueError, match="не совпадает"):
        gateway.создать_платёж(order, "payment-1", "13.00", "RUB")

    gateway.отклонить_оплату("payment-1")
    with pytest.raises(ValueError, match="завершён"):
        gateway.подтвердить_оплату("payment-1")


@pytest.mark.parametrize("paid", [True, False])
def test_fake_payment_creation_replay_returns_current_terminal_event(tmp_path, paid):
    store, market, delivery, shop = магазин(tmp_path / "payment-replay.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    gateway = ЛокальныйПлатёжныйШлюз()
    order = событие("payment-replay", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ
    gateway.создать_платёж(order, "payment-replay", "12.50", "RUB")
    terminal = (gateway.подтвердить_оплату if paid else gateway.отклонить_оплату)("payment-replay")
    market.добавить(terminal)
    assert shop.обработать_следующее() == ("delivered" if paid else "оплата_не_прошла")

    replay = gateway.создать_платёж(order, "payment-replay", "12.50", "RUB")
    assert replay == terminal
    market.повторить(replay)
    assert shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == int(paid)
    assert len(store.свободные_единицы("steam-set")) == int(not paid)
    with pytest.raises(ValueError, match="не совпадает"):
        gateway.создать_платёж(order, "payment-replay", "13.00", "RUB")


@pytest.mark.parametrize("amount", [True, 0, -1, 1.5, "NaN", "Infinity", "bad"])
def test_fake_payment_gateway_rejects_invalid_amount(amount):
    gateway = ЛокальныйПлатёжныйШлюз()
    order = событие("invalid-payment-amount", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ

    with pytest.raises(ValueError, match="Сумма"):
        gateway.создать_платёж(order, "payment-amount", amount, "RUB")


def test_fake_payment_gateway_validates_unknown_payment_and_currency():
    gateway = ЛокальныйПлатёжныйШлюз()
    order = событие("invalid-payment-currency", state=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ).заказ

    with pytest.raises(ValueError, match="Валюта"):
        gateway.создать_платёж(order, "payment-currency", "1.00", "rub")
    with pytest.raises(ValueError, match="не найден"):
        gateway.подтвердить_оплату("payment-missing")
    with pytest.raises(ValueError, match="некорректно"):
        gateway.отклонить_оплату([])


def test_payment_pending_for_paid_order_goes_to_manual_review(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("contradictory-payment", "payment_pending", СостояниеЗаказа.ОПЛАЧЕН))

    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.получить_заказ("FakeMarket", "contradictory-payment") is None
    assert store.свободные_единицы("steam-set") == ("fake-asset",)
    assert delivery.вызовы == 0


@pytest.mark.parametrize("state", [СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, СостояниеЗаказа.В_ОБРАБОТКЕ])
def test_paid_snapshot_cannot_deliver_even_if_reservation_already_exists(tmp_path, state):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("reserved-unpaid")
    reserve = store.создать(paid.заказ, 1)
    conflicting = СобытиеЗаказа(
        ТорговоеСобытие("FakeMarket", f"event:reserved-unpaid:{state.value}", "paid",
                        f"event:reserved-unpaid:{state.value}", "reserved-unpaid"),
        Заказ("FakeMarket", "reserved-unpaid", "steam-set", 1, state, "order:reserved-unpaid"),
    )
    market.добавить(conflicting)

    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"
    assert store.получить_выдачу_заказа("FakeMarket", "reserved-unpaid") is None
    assert delivery.вызовы == 0


def test_queued_pending_then_paid_events_use_their_own_order_snapshots(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    pending = событие("queued-payment-flow", "payment_pending", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ)
    paid = событие("queued-payment-flow", "paid", СостояниеЗаказа.ОПЛАЧЕН)
    market.добавить(pending)
    market.добавить(paid)

    assert shop.обработать_следующее() == "ожидает_оплаты"
    assert shop.обработать_следующее() == "delivered"
    assert delivery.вызовы == 1


def test_late_pending_after_delivery_goes_to_manual_review(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("late-pending"))
    assert shop.обработать_следующее() == "delivered"
    market.повторить(событие("late-pending", "payment_pending", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ))

    assert shop.обработать_следующее() == "требуется_проверка"
    assert delivery.вызовы == 1


@pytest.mark.parametrize("transition", ["processed", "manual_review", "deferred"])
def test_expired_event_lease_is_reported_as_claim_lost(tmp_path, monkeypatch, transition):
    now = [100.0]
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3", clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(
        событие(
            f"lease-{transition}",
            "payment_pending" if transition != "deferred" else "unsupported",
            СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ,
        )
    )
    finalize = {
        "processed": "завершить_событие",
        "manual_review": "отправить_событие_на_проверку",
        "deferred": "отложить_событие",
    }[transition]

    original_claim = store.забрать_события

    def claim_then_expire(*args, **kwargs):
        claims = original_claim(*args, **kwargs)
        now[0] += 61.0
        return claims

    original_finalize = getattr(store, finalize)

    monkeypatch.setattr(store, "забрать_события", claim_then_expire)
    monkeypatch.setattr(store, finalize, original_finalize)

    assert shop.обработать_следующее() == "аренда_события_утеряна"
    assert delivery.вызовы == 0


def test_cancel_before_reservation_leaves_inventory_available(tmp_path):
    store, market, _, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("cancelled-order", "cancelled", СостояниеЗаказа.ОТМЕНЁН))

    assert shop.обработать_следующее() == "отмена_без_резерва"
    assert store.свободные_единицы("steam-set") == ("fake-asset",)


def test_confirmed_refund_before_delivery_releases_reservation(tmp_path):
    store, market, _, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("refund-order")
    reserve = store.создать(paid.заказ, 1)
    market.добавить(событие("refund-order", "refunded", СостояниеЗаказа.ВОЗВРАТ))

    assert shop.обработать_следующее() == "резерв_освобождён"
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "released"
    assert store.свободные_единицы("steam-set") == ("fake-asset",)


def test_cancelled_reservation_is_released_and_late_paid_event_cannot_redeliver(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("cancelled-order")
    reserve = store.создать(paid.заказ, 1)
    market.добавить(событие("cancelled-order", "cancelled", СостояниеЗаказа.ОТМЕНЁН))

    assert shop.обработать_следующее() == "резерв_освобождён"
    market.повторить(paid)
    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.получить_резерв(reserve.идентификатор).единицы == ("fake-asset",)
    assert delivery.вызовы == 0


def test_cancellation_after_delivery_intent_keeps_stock_locked(tmp_path):
    store, market, _, shop = магазин(tmp_path / "shop.sqlite3", outcomes=[СостояниеВыдачи.НЕИЗВЕСТНО])
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("uncertain-order"))
    assert shop.обработать_следующее() == "unknown"
    market.добавить(событие("uncertain-order", "cancelled", СостояниеЗаказа.ОТМЕНЁН))

    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.свободные_единицы("steam-set") == ()


@pytest.mark.parametrize(
    "kind",
    [
        "cancelled",
        "refunded",
    ],
)
def test_contradictory_cancel_or_refund_does_not_release_reservation(
    tmp_path, kind,
):
    store, market, _, shop = магазин(tmp_path / f"{kind}.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие(f"contradictory-{kind}")
    reserve = store.создать(paid.заказ, 1)
    market.добавить(событие(f"contradictory-{kind}", kind))

    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"
    assert store.свободные_единицы("steam-set") == ()


def test_insufficient_inventory_then_replay_after_stock_arrives(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    paid = событие("wait-stock")
    market.добавить(paid)
    assert shop.обработать_следующее() == "недостаточно_товара"
    assert store.получить_заказ("FakeMarket", "wait-stock") is None
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.повторить(paid)

    assert shop.обработать_следующее() == "delivered"
    assert delivery.вызовы == 1


def test_marketplace_timeout_does_not_mutate_order_or_inventory(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.сорвать_следующий_опрос()

    with pytest.raises(TimeoutError, match="Локальный таймаут"):
        shop.обработать_следующее()
    assert store.свободные_единицы("steam-set") == ("fake-asset",)
    assert delivery.вызовы == 0


def test_delivery_adapter_exception_is_quarantined_after_restart_without_retry(tmp_path):
    path = tmp_path / "delivery-exception.sqlite3"
    now = [100.0]
    store, market, delivery, shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("adapter-exception")
    market.добавить(paid)

    def adapter_crash(_attempt):
        delivery.вызовы += 1
        raise TimeoutError("synthetic adapter timeout after intent")

    delivery.выполнить = adapter_crash
    assert shop.обработать_следующее() == "unknown"

    attempt = store.получить_выдачу_заказа("FakeMarket", "adapter-exception")
    assert attempt.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert store.свободные_единицы("steam-set") == ()
    assert delivery.вызовы == 1

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    assert restarted_store.восстановить_прерванные_выдачи() == 0
    restarted_market.повторить(paid)

    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    recovered = restarted_store.получить_выдачу_заказа("FakeMarket", "adapter-exception")
    assert recovered.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert restarted_store.свободные_единицы("steam-set") == ()
    assert restarted_delivery.вызовы == 0
    assert restarted_store.проверить_целостность().здорово is True


def test_unknown_delivery_is_never_retried_after_restart(tmp_path):
    path = tmp_path / "shop.sqlite3"
    store, market, delivery, shop = магазин(path, outcomes=[СостояниеВыдачи.НЕИЗВЕСТНО])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("unknown-restart")
    market.добавить(paid)
    assert shop.обработать_следующее() == "unknown"

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(path)
    restarted_store.восстановить_прерванные_выдачи()
    restarted_market.повторить(paid)
    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert restarted_delivery.вызовы == 0


def test_delivery_transport_crash_is_recovered_without_a_second_attempt(tmp_path):
    path = tmp_path / "shop.sqlite3"
    now = [100.0]
    store, market, delivery, shop = магазин(path, clock=lambda: now[0])

    def crash(_attempt):
        delivery.вызовы += 1
        raise SystemExit("synthetic crash after request start")

    delivery.выполнить = crash
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("delivery-crash")
    market.добавить(paid)

    with pytest.raises(SystemExit, match="synthetic crash after request start"):
        shop.обработать_следующее()

    assert delivery.вызовы == 1
    assert store.получить_выдачу_заказа("FakeMarket", "delivery-crash").состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] = 161.0
    recovery_report = МенеджерВосстановленияТорговогоЯдра(
        restarted_store, пространства=("FakeMarket",),
    ).восстановить_перед_запуском(старый_процесс_остановлен=True)
    assert recovery_report.незавершённых_выдач_переведено_в_unknown == 1
    assert recovery_report.истёкших_событий == (("FakeMarket", 1),)
    restarted_market.повторить(paid)

    assert restarted_shop.обработать_следующее() == "требуется_проверка"
    assert restarted_store.получить_заказ("FakeMarket", "delivery-crash").состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert restarted_store.получить_резерв_заказа("FakeMarket", "delivery-crash").состояние.value == "manual_review"
    assert restarted_store.свободные_единицы("steam-set") == ()
    assert delivery.вызовы == 1
    assert restarted_delivery.вызовы == 0


def test_confirmed_delivery_is_not_repeated_when_queue_ack_is_lost(tmp_path):
    path = tmp_path / "ack-lost.sqlite3"
    now = [100.0]
    store, market, delivery, shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("ack-lost")
    market.добавить(paid)
    acknowledge = shop.очередь.завершить
    shop.очередь.завершить = lambda task: False

    assert shop.обработать_следующее() == "аренда_события_утеряна"
    assert delivery.вызовы == 1
    shop.очередь.завершить = acknowledge

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] += 61.0
    restarted_market.повторить(paid)
    assert restarted_shop.очередь.восстановить_истёкшие() == 1

    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert restarted_delivery.вызовы == 0
    assert restarted_store.проверить_целостность().здорово is True


def test_persisted_unprocessed_marketplace_event_resumes_after_restart(tmp_path):
    path = tmp_path / "shop.sqlite3"
    now = [100.0]
    store, _, _, initial_shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("pending-restart")
    assert initial_shop.очередь.поставить(paid.событие) is True
    (old_claim,) = initial_shop.очередь.забрать(1)
    assert old_claim == paid.событие

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] = 161.0
    assert restarted_shop.очередь.восстановить_истёкшие() == 1
    restarted_market.повторить(paid)

    assert restarted_shop.обработать_следующее() == "delivered"
    assert restarted_delivery.вызовы == 1
    assert restarted_shop.очередь.завершить(old_claim) is False


def test_restart_recovers_event_from_saved_order_without_platform_replay(tmp_path):
    path = tmp_path / "shop.sqlite3"
    now = [100.0]
    store, _, _, initial_shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("order-saved-before-crash")
    store.создать(paid.заказ, 1)
    initial_shop.очередь.поставить(paid.событие)
    (old_claim,) = initial_shop.очередь.забрать()
    assert old_claim == paid.событие

    restarted_store, _, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] = 161.0
    restarted_shop.очередь.восстановить_истёкшие()

    assert restarted_shop.обработать_следующее() == "delivered"
    assert restarted_delivery.вызовы == 1


def test_funpay_and_playerok_cannot_reserve_the_same_last_unit_concurrently(tmp_path):
    path = tmp_path / "shared-shop.sqlite3"
    first_store = SQLiteТорговоеХранилище(path)
    second_store = SQLiteТорговоеХранилище(path)
    first_store.добавить_единицы("steam-set", ["shared-fake-asset"])

    shops = []
    for platform, store in (("FunPay", first_store), ("Playerok", second_store)):
        marketplace = ЛокальнаяПлощадка()
        delivery = ЛокальнаяВыдача()
        order_id = f"{platform.lower()}-race"
        order = Заказ(platform, order_id, "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН,
                      f"order:{platform}:{order_id}")
        event = ТорговоеСобытие(platform, f"event:{order_id}", "paid",
                                f"event:{platform}:{order_id}", order_id)
        marketplace.добавить(СобытиеЗаказа(event, order))
        shops.append((ЛокальныйМагазин(store, marketplace, delivery, namespace=platform), delivery))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda item: item[0].обработать_следующее(), shops))

    assert sorted(results) == ["delivered", "недостаточно_товара"]
    assert sum(delivery.вызовы for _, delivery in shops) == 1
    assert sum(
        first_store.получить_резерв_заказа(platform, f"{platform.lower()}-race") is not None
        for platform in ("FunPay", "Playerok")
    ) == 1
    assert first_store.проверить_целостность().здорово is True
    assert first_store.свободные_единицы("steam-set") == ()


def test_restart_after_delivery_result_before_receipt_ack_does_not_send_twice(tmp_path):
    path = tmp_path / "shop.sqlite3"
    now = [100.0]
    store, market, delivery, shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("crash-after-result")
    market.добавить(paid)

    def crash_before_ack(*_args, **_kwargs):
        raise RuntimeError("synthetic crash before receipt ack")

    store.завершить_событие = crash_before_ack
    with pytest.raises(RuntimeError, match="synthetic crash"):
        shop.обработать_следующее()
    assert delivery.вызовы == 1
    assert store.получить_выдачу_заказа("FakeMarket", "crash-after-result").состояние is СостояниеВыдачи.ВЫПОЛНЕНА

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] = 161.0
    assert restarted_store.восстановить_прерванные_события() == 1
    restarted_market.повторить(paid)

    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert restarted_delivery.вызовы == 0


def test_paid_event_with_different_idempotency_key_after_delivery_needs_review(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("delivered-key-conflict"))
    assert shop.обработать_следующее() == "delivered"

    conflicting = событие("delivered-key-conflict")
    different_key = СобытиеЗаказа(
        ТорговоеСобытие(
            "FakeMarket", "event:delivered-key-conflict:second-paid", "paid",
            "different-idempotency-key", "delivered-key-conflict",
        ),
        conflicting.заказ,
    )
    market.добавить(different_key)

    assert shop.обработать_следующее() == "требуется_проверка"
    assert delivery.вызовы == 1
