import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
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
    store.добавить_единицы("steam-card", [first, second])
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
    store.добавить_единицы("steam-card", units)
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
    store.добавить_единицы("steam-card", units)
    adapter = SteamInventoryReservationAdapter(store)

    with pytest.raises(ValueError, match="пять Steam asset ID на каждый набор"):
        adapter.зарезервировать_наборы(
            _order("order-1"), "reservation-1", ACCOUNT_A, assets
        )

    assert store.получить_заказ("FunPay", "order-1") is None
    assert store.получить_резерв("reservation-1") is None
    assert store.свободные_единицы("steam-card") == units
    assert store.проверить_целостность().здорово


def test_adapter_rejects_duplicate_asset_within_set_without_reserving(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in range(100, 105))
    store.добавить_единицы("steam-card", units)
    adapter = SteamInventoryReservationAdapter(store)

    with pytest.raises(ValueError, match="повторяется asset ID"):
        adapter.зарезервировать_наборы(
            _order("order-1"), "reservation-1", ACCOUNT_A, ("100", "101", "102", "103", "100")
        )

    assert store.получить_заказ("FunPay", "order-1") is None
    assert store.получить_резерв("reservation-1") is None
    assert store.свободные_единицы("steam-card") == units
    assert store.проверить_целостность().здорово


def test_same_asset_id_on_different_accounts_reserves_distinct_stock_units(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_a = f"steam-card:v1:{ACCOUNT_A}:700"
    unit_b = f"steam-card:v1:{ACCOUNT_B}:700"
    store.добавить_единицы("steam-card", [unit_a, unit_b])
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
    store.добавить_единицы("steam-card", [unit])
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
            Резерв("legacy-reserve", "order-a", "steam-card", ("700",)), ACCOUNT_A
        )
