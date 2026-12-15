import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_session_registry import SteamSessionRegistry
from services.trading_core import Заказ, Резерв, СостояниеЗаказа


ACCOUNT_A = "76561198000000001"
ACCOUNT_B = "76561198000000002"


def _order(order_id: str, *, quantity: int = 1) -> Заказ:
    return Заказ(
        площадка="FunPay",
        идентификатор=order_id,
        товар_id="steam-card-set",
        количество=quantity,
        состояние=СостояниеЗаказа.ОПЛАЧЕН,
        ключ_идемпотентности=f"FunPay:{order_id}",
    )


def test_adapter_reserves_exact_assets_and_restores_ids_for_same_account(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    first = f"steam-card:v1:{ACCOUNT_A}:700"
    second = f"steam-card:v1:{ACCOUNT_A}:701"
    store.добавить_единицы("steam-card-set", [first, second])
    adapter = SteamInventoryReservationAdapter(store)

    reservation = adapter.зарезервировать_активы(
        _order("order-a"), "reservation-a", ACCOUNT_A, ("700", "701")
    )

    assert reservation.единицы == (first, second)
    assert adapter.asset_ids_для_резерва(reservation, ACCOUNT_A) == ("700", "701")
    assert store.проверить_целостность().здорово is True


@pytest.mark.parametrize("sets", [1, 5])
def test_adapter_reserves_exactly_five_assets_per_steam_set(tmp_path, sets):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    assets = tuple(str(asset_id) for asset_id in range(100, 100 + sets * 5))
    units = tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in assets)
    store.добавить_единицы("steam-card-set", units)
    adapter = SteamInventoryReservationAdapter(store)

    reservation = adapter.зарезервировать_наборы(
        _order(f"order-{sets}", quantity=sets), f"reservation-{sets}", ACCOUNT_A, assets
    )

    assert reservation.единицы == units
    assert len(adapter.asset_ids_для_резерва(reservation, ACCOUNT_A)) == sets * 5
    assert store.проверить_целостность().здорово


@pytest.mark.parametrize("assets", [("100",) * 4, ("100",) * 6])
def test_adapter_rejects_steam_set_with_wrong_asset_count_without_reserving(tmp_path, assets):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in range(100, 106))
    store.добавить_единицы("steam-card-set", units)
    adapter = SteamInventoryReservationAdapter(store)

    with pytest.raises(ValueError, match="пять Steam asset ID на каждый набор"):
        adapter.зарезервировать_наборы(
            _order("order-1"), "reservation-1", ACCOUNT_A, assets
        )

    assert store.получить_заказ("FunPay", "order-1") is None
    assert store.получить_резерв("reservation-1") is None
    assert store.свободные_единицы("steam-card-set") == units
    assert store.проверить_целостность().здорово


def test_adapter_rejects_duplicate_asset_within_set_without_reserving(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in range(100, 105))
    store.добавить_единицы("steam-card-set", units)
    adapter = SteamInventoryReservationAdapter(store)

    with pytest.raises(ValueError, match="повторяется asset ID"):
        adapter.зарезервировать_наборы(
            _order("order-1"), "reservation-1", ACCOUNT_A, ("100", "101", "102", "103", "100")
        )

    assert store.получить_заказ("FunPay", "order-1") is None
    assert store.получить_резерв("reservation-1") is None
    assert store.свободные_единицы("steam-card-set") == units
    assert store.проверить_целостность().здорово


def test_same_asset_id_on_different_accounts_reserves_distinct_stock_units(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_a = f"steam-card:v1:{ACCOUNT_A}:700"
    unit_b = f"steam-card:v1:{ACCOUNT_B}:700"
    store.добавить_единицы("steam-card-set", [unit_a, unit_b])
    adapter = SteamInventoryReservationAdapter(store)

    reservation_a = adapter.зарезервировать_активы(
        _order("order-a"), "reservation-a", ACCOUNT_A, ("700",)
    )
    reservation_b = adapter.зарезервировать_активы(
        _order("order-b"), "reservation-b", ACCOUNT_B, ("700",)
    )

    assert reservation_a.единицы == (unit_a,)
    assert reservation_b.единицы == (unit_b,)
    assert adapter.asset_ids_для_резерва(reservation_b, ACCOUNT_B) == ("700",)


def test_adapter_refuses_to_extract_assets_for_a_different_account(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit = f"steam-card:v1:{ACCOUNT_A}:700"
    store.добавить_единицы("steam-card-set", [unit])
    adapter = SteamInventoryReservationAdapter(store)
    reservation = adapter.зарезервировать_активы(
        _order("order-a"), "reservation-a", ACCOUNT_A, ("700",)
    )

    with pytest.raises(ValueError, match="не принадлежит выбранному Steam-аккаунту"):
        adapter.asset_ids_для_резерва(reservation, ACCOUNT_B)


def test_adapter_rejects_noncanonical_or_legacy_stock_ids(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    adapter = SteamInventoryReservationAdapter(store)

    with pytest.raises(ValueError):
        adapter.asset_ids_для_резерва(
            Резерв("legacy-reserve", "order-a", "steam-card-set", ("700",)), ACCOUNT_A
        )


def test_adapter_reserves_and_reads_assets_only_through_a_validated_session(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    assets = tuple(str(asset_id) for asset_id in range(100, 105))
    units = tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in assets)
    store.добавить_единицы("steam-card-set", units)
    sessions = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    sessions.register(ACCOUNT_A, f"{ACCOUNT_A}%7C%7CFAKE-SESSION")
    adapter = SteamInventoryReservationAdapter(store)

    reservation = adapter.зарезервировать_наборы_для_сессии(
        _order("session-order"), "session-reservation", sessions, ACCOUNT_A, assets,
    )

    assert reservation.единицы == units
    assert adapter.asset_ids_для_резерва_сессии(
        reservation, sessions, ACCOUNT_A,
    ) == assets


def test_adapter_fails_closed_when_session_is_missing_or_revoked(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    assets = tuple(str(asset_id) for asset_id in range(100, 105))
    units = tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in assets)
    store.добавить_единицы("steam-card-set", units)
    revoked = False
    sessions = SteamSessionRegistry(lambda _steam_id, _cookie: not revoked)
    sessions.register(ACCOUNT_A, f"{ACCOUNT_A}%7C%7CFAKE-SESSION")
    adapter = SteamInventoryReservationAdapter(store)

    with pytest.raises(ValueError, match="не подтверждена"):
        adapter.зарезервировать_наборы_для_сессии(
            _order("missing-session"), "missing-reservation", sessions, ACCOUNT_B, assets,
        )
    revoked = True
    with pytest.raises(ValueError, match="не подтверждена"):
        adapter.зарезервировать_наборы_для_сессии(
            _order("revoked-session"), "revoked-reservation", sessions, ACCOUNT_A, assets,
        )

    assert store.получить_заказ("FunPay", "missing-session") is None
    assert store.получить_заказ("FunPay", "revoked-session") is None
    assert store.свободные_единицы("steam-card-set") == units


def test_adapter_recovers_reserved_profile_from_sqlite_after_restart(tmp_path):
    database_path = tmp_path / "trading.sqlite3"
    assets = ("700", "701", "702", "703", "704")
    units = tuple(f"steam-card:v1:{ACCOUNT_B}:{asset_id}" for asset_id in assets)
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы("steam-card-set", units)
    sessions = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    sessions.register(ACCOUNT_B, f"{ACCOUNT_B}%7C%7CRESTART-SESSION")
    reservation = SteamInventoryReservationAdapter(store).зарезервировать_наборы_для_сессии(
        _order("restart-order"), "restart-reservation", sessions, ACCOUNT_B, assets,
    )

    reopened_store = SQLiteТорговоеХранилище(database_path)
    durable_reservation = reopened_store.получить_резерв("restart-reservation")
    assert durable_reservation is not None
    recovered = SteamInventoryReservationAdapter(reopened_store).восстановить_профиль_резерва(
        durable_reservation, sessions,
    )

    assert recovered.steamid64 == ACCOUNT_B
    assert recovered.asset_ids == assets
    assert durable_reservation.единицы == units


def test_adapter_refuses_to_recover_legacy_unit_ids(tmp_path):
    reservation = Резерв(
        "legacy-reservation", "order-legacy", "steam-card-set", ("700",),
    )
    sessions = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    sessions.register(ACCOUNT_A, f"{ACCOUNT_A}%7C%7CFAKE-A")
    adapter = SteamInventoryReservationAdapter(
        SQLiteТорговоеХранилище(tmp_path / "legacy.sqlite3")
    )

    with pytest.raises(ValueError, match="некорректный unit ID"):
        adapter.восстановить_профиль_резерва(reservation, sessions)


def test_adapter_refuses_to_recover_reservation_split_across_profiles(tmp_path):
    reservation = Резерв(
        "mixed-reservation", "order-mixed", "steam-card-set",
        (f"steam-card:v1:{ACCOUNT_A}:700", f"steam-card:v1:{ACCOUNT_B}:701"),
    )
    sessions = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    sessions.register(ACCOUNT_A, f"{ACCOUNT_A}%7C%7CFAKE-A")
    sessions.register(ACCOUNT_B, f"{ACCOUNT_B}%7C%7CFAKE-B")

    with pytest.raises(ValueError, match="нескольким Steam-аккаунтам"):
        adapter = SteamInventoryReservationAdapter(
            SQLiteТорговоеХранилище(tmp_path / "mixed.sqlite3")
        )
        adapter.восстановить_профиль_резерва(reservation, sessions)


def test_adapter_refuses_recovery_when_reserved_profile_session_is_missing(tmp_path):
    reservation = Резерв(
        "profile-reservation", "order-profile", "steam-card-set",
        (f"steam-card:v1:{ACCOUNT_A}:700",),
    )
    sessions = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    sessions.register(ACCOUNT_B, f"{ACCOUNT_B}%7C%7CFAKE-B")

    with pytest.raises(ValueError, match="не подтверждена"):
        adapter = SteamInventoryReservationAdapter(
            SQLiteТорговоеХранилище(tmp_path / "missing-session.sqlite3")
        )
        adapter.восстановить_профиль_резерва(reservation, sessions)
