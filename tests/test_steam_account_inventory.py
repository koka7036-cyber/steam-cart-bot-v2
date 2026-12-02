import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_session_registry import SteamSessionRegistry
from services.steam_account_inventory import (
    SteamAccountInventoryReader,
    сформировать_кэш_инвентаря,
)
from services.trading_core import Заказ, СостояниеЗаказа
from steam_inventory import SteamInventoryPaginationError


STEAM_ID = "76561197960265729"
COOKIE = f"{STEAM_ID}%7C%7CFAKE-INVENTORY-COOKIE"
STEAM_ID_B = "76561197960265730"
COOKIE_B = f"{STEAM_ID_B}%7C%7CFAKE-INVENTORY-COOKIE-B"


def _asset(asset_id, class_id="100", instance_id="0"):
    return {"assetid": str(asset_id), "classid": class_id, "instanceid": instance_id}


def _description(class_id, *, card=True, normal=True, game="Test Game", name="Test Card"):
    tags = []
    if card:
        tags.append({"internal_name": "item_class_2"})
    if normal:
        tags.append({"internal_name": "cardborder_0"})
    tags.append({"category": "Game", "localized_tag_name": game})
    return {
        "classid": class_id,
        "instanceid": "0",
        "market_hash_name": name,
        "tags": tags,
    }


def test_reader_returns_account_scoped_cards_using_only_registered_session():
    registry = SteamSessionRegistry(lambda steam_id, cookie: steam_id == STEAM_ID and cookie == COOKIE)
    registry.register(STEAM_ID, COOKIE)
    calls = []

    def fetch_page(steam_id, cookie, cursor):
        calls.append((steam_id, cookie, cursor))
        return {
            "success": 1,
            "assets": [_asset("1001"), _asset("1002", "200"), _asset("1003", "300")],
            "descriptions": [
                _description("100"),
                _description("200", card=False),
                _description("300", normal=False),
            ],
            "more_items": 0,
        }

    snapshot = SteamAccountInventoryReader(registry, fetch_page).получить(STEAM_ID)

    assert calls == [(STEAM_ID, COOKIE, None)]
    assert snapshot.steamid64 == STEAM_ID
    assert len(snapshot.cards) == 1
    assert snapshot.cards[0].unit_id == f"steam-card:v1:{STEAM_ID}:1001"
    assert snapshot.cards[0].asset_id == "1001"
    assert snapshot.cards[0].game_name == "Test Game"
    assert COOKIE not in repr(snapshot)


def test_reader_follows_pagination_and_keeps_each_asset_bound_to_same_account():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    cursors = []

    def fetch_page(_steam_id, _cookie, cursor):
        cursors.append(cursor)
        if cursor is None:
            return {
                "success": 1,
                "assets": [_asset("2001")],
                "descriptions": [_description("100")],
                "more_items": 1,
                "last_assetid": "2001",
            }
        return {
            "success": 1,
            "assets": [_asset("2002")],
            "descriptions": [_description("100")],
            "more_items": 0,
        }

    snapshot = SteamAccountInventoryReader(registry, fetch_page).получить(STEAM_ID)

    assert cursors == [None, "2001"]
    assert tuple(card.unit_id for card in snapshot.cards) == (
        f"steam-card:v1:{STEAM_ID}:2001",
        f"steam-card:v1:{STEAM_ID}:2002",
    )


def test_reader_loads_multiple_accounts_as_separate_owner_scoped_snapshots():
    registry = SteamSessionRegistry(
        lambda steam_id, cookie: (steam_id, cookie) in {
            (STEAM_ID, COOKIE), (STEAM_ID_B, COOKIE_B),
        }
    )
    registry.register(STEAM_ID, COOKIE)
    registry.register(STEAM_ID_B, COOKIE_B)
    calls = []

    def fetch_page(steam_id, cookie, cursor):
        calls.append((steam_id, cookie, cursor))
        return {
            "success": 1,
            "assets": [_asset("9001")],
            "descriptions": [_description("100")],
            "more_items": 0,
        }

    snapshots = SteamAccountInventoryReader(registry, fetch_page).получить_несколько(
        (STEAM_ID_B, STEAM_ID),
    )

    assert tuple(snapshot.steamid64 for snapshot in snapshots) == (STEAM_ID_B, STEAM_ID)
    assert tuple(snapshot.cards[0].unit_id for snapshot in snapshots) == (
        f"steam-card:v1:{STEAM_ID_B}:9001",
        f"steam-card:v1:{STEAM_ID}:9001",
    )
    assert calls == [(STEAM_ID_B, COOKIE_B, None), (STEAM_ID, COOKIE, None)]
    assert COOKIE not in repr(snapshots)
    assert COOKIE_B not in repr(snapshots)


def test_reader_preflights_every_account_before_any_multi_account_fetch():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    calls = []
    reader = SteamAccountInventoryReader(registry, lambda *_args: calls.append(True))

    with pytest.raises(ValueError, match="сессия не подтверждена"):
        reader.получить_несколько((STEAM_ID, STEAM_ID_B))

    assert calls == []


def test_reader_rejects_duplicate_multi_account_ids_before_fetch():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    calls = []
    reader = SteamAccountInventoryReader(registry, lambda *_args: calls.append(True))

    with pytest.raises(ValueError, match="повторяется"):
        reader.получить_несколько((STEAM_ID, STEAM_ID))

    assert calls == []


def test_reader_returns_multi_account_available_caches_after_owner_scoped_ledger_projection():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    registry.register(STEAM_ID_B, COOKIE_B)

    def fetch_page(_steam_id, _cookie, _cursor):
        return {
            "success": 1,
            "assets": [_asset("9101")],
            "descriptions": [_description("100")],
            "more_items": 0,
        }

    reader = SteamAccountInventoryReader(registry, fetch_page)
    orders = {"order-b": {
        "status": "delivery_uncertain",
        "reservation": {"steamid64": STEAM_ID_B, "asset_ids": ["9101"]},
    }}

    caches = reader.получить_несколько_остатков(
        (STEAM_ID, STEAM_ID_B), 123, orders=orders, vouchers={},
    )

    assert caches[STEAM_ID]["games"]["Test Game"]["Test Card"] == ["9101"]
    assert caches[STEAM_ID_B]["games"]["Test Game"]["Test Card"] == []
    assert caches[STEAM_ID]["steamid64"] == STEAM_ID
    assert caches[STEAM_ID_B]["steamid64"] == STEAM_ID_B
    assert COOKIE not in repr(caches)
    assert COOKIE_B not in repr(caches)


def test_reader_does_not_return_partial_multi_account_batch_on_fetch_failure():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    registry.register(STEAM_ID_B, COOKIE_B)

    def fetch_page(steam_id, _cookie, _cursor):
        if steam_id == STEAM_ID_B:
            raise RuntimeError("synthetic fetch failure")
        return {
            "success": 1,
            "assets": [_asset("9101")],
            "descriptions": [_description("100")],
            "more_items": 0,
        }

    with pytest.raises(SteamInventoryPaginationError):
        SteamAccountInventoryReader(registry, fetch_page).получить_несколько(
            (STEAM_ID, STEAM_ID_B),
        )


def test_reader_does_not_fetch_without_a_validated_session():
    calls = []
    reader = SteamAccountInventoryReader(
        SteamSessionRegistry(lambda _steam_id, _cookie: True),
        lambda *_args: calls.append(True),
    )

    with pytest.raises(ValueError, match="сессия не подтверждена"):
        reader.получить(STEAM_ID)

    assert calls == []


def test_reader_sanitizes_transport_errors_instead_of_leaking_cookie():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    reader = SteamAccountInventoryReader(
        registry,
        lambda *_args: (_ for _ in ()).throw(RuntimeError(f"transport leaked {COOKIE}")),
    )

    with pytest.raises(SteamInventoryPaginationError) as error:
        reader.получить(STEAM_ID)

    assert COOKIE not in str(error.value)
    assert error.value.__cause__ is None


def test_read_inventory_to_exact_reservation_keeps_selected_account_binding(tmp_path):
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    page = {
        "success": 1,
        "assets": [_asset(str(asset_id)) for asset_id in range(3001, 3006)],
        "descriptions": [_description("100")],
        "more_items": 0,
    }
    snapshot = SteamAccountInventoryReader(registry, lambda *_args: page).получить(STEAM_ID)
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", (card.unit_id for card in snapshot.cards))
    adapter = SteamInventoryReservationAdapter(store)
    order = Заказ(
        "FunPay", "inventory-account-order", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "FunPay:inventory-account-order",
    )

    reservation = adapter.зарезервировать_наборы_для_сессии(
        order, "inventory-account-reservation", registry, STEAM_ID,
        (card.asset_id for card in snapshot.cards),
    )

    assert adapter.asset_ids_для_резерва_сессии(
        reservation, registry, STEAM_ID,
    ) == tuple(card.asset_id for card in snapshot.cards)
    assert store.проверить_целостность().здорово


def test_snapshot_cache_conversion_keeps_profile_and_preserves_every_card():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(STEAM_ID, COOKIE)
    page = {
        "success": 1,
        "assets": [_asset(str(asset_id), str(index + 1)) for index, asset_id in enumerate(range(4001, 4006))],
        "descriptions": [
            _description(str(index + 1), name=f"Card {index + 1}")
            for index in range(5)
        ],
        "more_items": 0,
    }
    snapshot = SteamAccountInventoryReader(registry, lambda *_args: page).получить(STEAM_ID)

    cache = сформировать_кэш_инвентаря(snapshot, updated_at=123.5)

    assert cache["steamid64"] == STEAM_ID
    assert cache["updated_at"] == 123.5
    assert cache["total_cards"] == 5
    assert cache["games"]["Test Game"] == {
        f"Card {index}": [str(4000 + index)] for index in range(1, 6)
    }
