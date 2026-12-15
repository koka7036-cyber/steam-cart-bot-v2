import time

import pytest

from services.sqlite_trading_store import НедостаточноЕдиниц, SQLiteТорговоеХранилище
from services.steam_account_inventory import (
    SteamAccountInventorySnapshot,
    SteamInventoryCard,
    сформировать_кэш_инвентаря,
)
from services.steam_account_routing import (
    SteamAccountReservationRouter,
    SteamAccountRoutePreview,
)
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_session_registry import SteamSessionRegistry
from services.trading_core import Заказ, СостояниеЗаказа


ACCOUNT_A = "76561198000000001"
ACCOUNT_B = "76561198000000002"
PRODUCT_ID = "steam-set"


def _order(order_id: str = "route-order") -> Заказ:
    return Заказ(
        площадка="FunPay",
        идентификатор=order_id,
        товар_id=PRODUCT_ID,
        количество=1,
        состояние=СостояниеЗаказа.ОПЛАЧЕН,
        ключ_идемпотентности=f"FunPay:{order_id}",
    )


def _cache(account: str, asset_ids: tuple[str, ...], *, updated_at: float | None = None):
    snapshot = SteamAccountInventorySnapshot(
        account,
        tuple(
            SteamInventoryCard(
                unit_id=f"steam-card:v1:{account}:{asset_id}",
                asset_id=asset_id,
                game_name="Игра",
                card_name="Карточка",
            )
            for asset_id in asset_ids
        ),
    )
    return сформировать_кэш_инвентаря(snapshot, time.time() if updated_at is None else updated_at)


def _sessions(*accounts: str, validator=None) -> SteamSessionRegistry:
    registry = SteamSessionRegistry(validator or (lambda _account, _cookie: True))
    for account in accounts:
        registry.register(account, f"{account}%7C%7CFAKE-SESSION")
    return registry


def _product_mapping(*account_assets: tuple[str, tuple[str, ...]]) -> dict[str, str]:
    return {
        сформировать_идентификатор_единицы(account, asset_id): PRODUCT_ID
        for account, asset_ids in account_assets
        for asset_id in asset_ids
    }


def test_preview_selects_first_registered_account_without_reserving(tmp_path):
    assets_a = tuple(str(value) for value in range(100, 105))
    assets_b = tuple(str(value) for value in range(200, 205))
    units = tuple(
        f"steam-card:v1:{account}:{asset_id}"
        for account, asset_ids in ((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b))
        for asset_id in asset_ids
    )
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы(PRODUCT_ID, units)
    class _ReservationForbidden(SteamInventoryReservationAdapter):
        def зарезервировать_наборы_для_сессии(self, *args, **kwargs):
            raise AssertionError("Предпросмотр не должен вызывать адаптер резерва")

    router = SteamAccountReservationRouter(
        _ReservationForbidden(store), _sessions(ACCOUNT_A, ACCOUNT_B),
    )

    preview = router.предпросмотреть_маршрут(
        _order(),
        (ACCOUNT_A, ACCOUNT_B),
        {ACCOUNT_A: _cache(ACCOUNT_A, assets_a), ACCOUNT_B: _cache(ACCOUNT_B, assets_b)},
        _product_mapping((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b)),
    )

    assert preview == SteamAccountRoutePreview(
        ACCOUNT_A,
        tuple(f"steam-card:v1:{ACCOUNT_A}:{asset_id}" for asset_id in assets_a),
        5,
    )
    assert store.получить_заказ("FunPay", "route-order") is None
    assert store.свободные_единицы(PRODUCT_ID) == units
    assert store.проверить_целостность().здорово


def test_preview_does_not_revalidate_or_evict_registered_session(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    validator_calls = 0

    def validator(_account, _cookie):
        nonlocal validator_calls
        validator_calls += 1
        return validator_calls == 1

    sessions = _sessions(ACCOUNT_A, validator=validator)
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions)

    preview = router.предпросмотреть_маршрут(
        _order(), (ACCOUNT_A,), {ACCOUNT_A: _cache(ACCOUNT_A, assets)},
        _product_mapping((ACCOUNT_A, assets)),
    )

    assert preview.steamid64 == ACCOUNT_A
    assert validator_calls == 1
    assert sessions.содержит_зарегистрированную_сессию(ACCOUNT_A) is True
    assert validator_calls == 1


def test_preview_skips_stale_snapshot_before_considering_next_account(tmp_path):
    assets_a = tuple(str(value) for value in range(100, 105))
    assets_b = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store),
        _sessions(ACCOUNT_A, ACCOUNT_B),
        max_snapshot_age_seconds=120,
        clock=lambda: 1_000,
    )

    preview = router.предпросмотреть_маршрут(
        _order(),
        (ACCOUNT_A, ACCOUNT_B),
        {
            ACCOUNT_A: _cache(ACCOUNT_A, assets_a, updated_at=800),
            ACCOUNT_B: _cache(ACCOUNT_B, assets_b, updated_at=999),
        },
        _product_mapping((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b)),
    )

    assert preview.steamid64 == ACCOUNT_B
    assert preview.unit_ids == tuple(
        f"steam-card:v1:{ACCOUNT_B}:{asset_id}" for asset_id in assets_b
    )


def test_preview_skips_missing_snapshot_before_considering_next_account(tmp_path):
    assets = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A, ACCOUNT_B), clock=lambda: 1_000,
    )

    preview = router.предпросмотреть_маршрут(
        _order(), (ACCOUNT_A, ACCOUNT_B), {ACCOUNT_B: _cache(ACCOUNT_B, assets, updated_at=999)},
        _product_mapping((ACCOUNT_B, assets)),
    )

    assert preview.steamid64 == ACCOUNT_B


def test_preview_rejects_mismatched_snapshot_owner(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A), clock=lambda: 1_000,
    )

    with pytest.raises(ValueError, match="Владелец Steam-снимка"):
        router.предпросмотреть_маршрут(
            _order(),
            (ACCOUNT_A,),
            {ACCOUNT_A: _cache(ACCOUNT_B, assets, updated_at=999)},
            _product_mapping((ACCOUNT_B, assets)),
        )


def test_preview_requires_exact_product_mapping(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A), clock=lambda: 1_000,
    )
    mapping = _product_mapping((ACCOUNT_A, assets[:-1]))

    with pytest.raises(НедостаточноЕдиниц):
        router.предпросмотреть_маршрут(
            _order(), (ACCOUNT_A,), {ACCOUNT_A: _cache(ACCOUNT_A, assets, updated_at=999)}, mapping,
        )


def test_preview_skips_account_without_registered_session(tmp_path):
    assets_a = tuple(str(value) for value in range(100, 105))
    assets_b = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_B), clock=lambda: 1_000,
    )

    preview = router.предпросмотреть_маршрут(
        _order(),
        (ACCOUNT_A, ACCOUNT_B),
        {
            ACCOUNT_A: _cache(ACCOUNT_A, assets_a, updated_at=999),
            ACCOUNT_B: _cache(ACCOUNT_B, assets_b, updated_at=999),
        },
        _product_mapping((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b)),
    )

    assert preview.steamid64 == ACCOUNT_B


def test_preview_rejects_future_dated_snapshot(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A), clock=lambda: 1_000,
    )

    with pytest.raises(НедостаточноЕдиниц):
        router.предпросмотреть_маршрут(
            _order(),
            (ACCOUNT_A,),
            {ACCOUNT_A: _cache(ACCOUNT_A, assets, updated_at=1_001)},
            _product_mapping((ACCOUNT_A, assets)),
        )


def test_preview_skips_unrepresentably_large_snapshot_timestamp(tmp_path):
    assets_a = tuple(str(value) for value in range(100, 105))
    assets_b = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A, ACCOUNT_B), clock=lambda: 1_000,
    )
    cache_a = _cache(ACCOUNT_A, assets_a, updated_at=999)
    cache_a["updated_at"] = 10**400

    preview = router.предпросмотреть_маршрут(
        _order(),
        (ACCOUNT_A, ACCOUNT_B),
        {
            ACCOUNT_A: cache_a,
            ACCOUNT_B: _cache(ACCOUNT_B, assets_b, updated_at=999),
        },
        _product_mapping((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b)),
    )

    assert preview.steamid64 == ACCOUNT_B


def test_preview_validates_every_ordered_account_before_selection(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A), clock=lambda: 1_000,
    )

    with pytest.raises(ValueError, match="некорректный SteamID64"):
        router.предпросмотреть_маршрут(
            _order(),
            (ACCOUNT_A, "invalid"),
            {ACCOUNT_A: _cache(ACCOUNT_A, assets, updated_at=999)},
            _product_mapping((ACCOUNT_A, assets)),
        )


def test_preview_rejects_duplicate_accounts_before_selection(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A), clock=lambda: 1_000,
    )

    with pytest.raises(ValueError, match="повторяется SteamID64"):
        router.предпросмотреть_маршрут(
            _order(),
            (ACCOUNT_A, ACCOUNT_A),
            {ACCOUNT_A: _cache(ACCOUNT_A, assets, updated_at=999)},
            _product_mapping((ACCOUNT_A, assets)),
        )


def test_router_selects_first_ready_account_and_reserves_exact_mapped_units(tmp_path):
    assets_a = tuple(str(value) for value in range(100, 105))
    assets_b = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units_a = [сформировать_идентификатор_единицы(ACCOUNT_A, value) for value in assets_a]
    units_b = [сформировать_идентификатор_единицы(ACCOUNT_B, value) for value in assets_b]
    store.добавить_единицы(PRODUCT_ID, (*units_a, *units_b))
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A, ACCOUNT_B))

    route = router.зарезервировать_наборы(
        _order(),
        "route-reservation",
        (ACCOUNT_A, ACCOUNT_B),
        {ACCOUNT_A: _cache(ACCOUNT_A, assets_a), ACCOUNT_B: _cache(ACCOUNT_B, assets_b)},
        _product_mapping((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b)),
    )

    assert route.steamid64 == ACCOUNT_A
    assert route.reservation.единицы == tuple(units_a)
    assert store.получить_резерв("route-reservation") == route.reservation
    assert store.проверить_целостность().здорово


def test_router_skips_account_without_enough_product_mapped_units(tmp_path):
    partial_a = ("100", "101", "102", "103")
    assets_b = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units_b = [сформировать_идентификатор_единицы(ACCOUNT_B, value) for value in assets_b]
    store.добавить_единицы(PRODUCT_ID, units_b)
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A, ACCOUNT_B))

    route = router.зарезервировать_наборы(
        _order(),
        "route-reservation",
        (ACCOUNT_A, ACCOUNT_B),
        {ACCOUNT_A: _cache(ACCOUNT_A, partial_a), ACCOUNT_B: _cache(ACCOUNT_B, assets_b)},
        _product_mapping((ACCOUNT_A, partial_a), (ACCOUNT_B, assets_b)),
    )

    assert route.steamid64 == ACCOUNT_B
    assert route.reservation.единицы == tuple(units_b)


def test_router_skips_stale_snapshot_before_considering_next_account(tmp_path):
    stale_assets = tuple(str(value) for value in range(100, 105))
    fresh_assets = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units_b = [сформировать_идентификатор_единицы(ACCOUNT_B, value) for value in fresh_assets]
    store.добавить_единицы(PRODUCT_ID, units_b)
    router = SteamAccountReservationRouter(
        SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A, ACCOUNT_B),
    )

    route = router.зарезервировать_наборы(
        _order(),
        "route-reservation",
        (ACCOUNT_A, ACCOUNT_B),
        {
            ACCOUNT_A: _cache(ACCOUNT_A, stale_assets, updated_at=time.time() - 121),
            ACCOUNT_B: _cache(ACCOUNT_B, fresh_assets),
        },
        _product_mapping((ACCOUNT_A, stale_assets), (ACCOUNT_B, fresh_assets)),
    )

    assert route.steamid64 == ACCOUNT_B
    assert route.reservation.единицы == tuple(units_b)


def test_router_revalidates_session_before_atomic_reservation(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    calls = 0

    def validator(_account, _cookie):
        nonlocal calls
        calls += 1
        return calls < 2

    sessions = _sessions(ACCOUNT_A, validator=validator)
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = [сформировать_идентификатор_единицы(ACCOUNT_A, value) for value in assets]
    store.добавить_единицы(PRODUCT_ID, units)
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), sessions)

    with pytest.raises(ValueError, match="сессия не подтверждена"):
        router.зарезервировать_наборы(
            _order(),
            "route-reservation",
            (ACCOUNT_A,),
            {ACCOUNT_A: _cache(ACCOUNT_A, assets)},
            _product_mapping((ACCOUNT_A, assets)),
        )

    assert store.получить_заказ("FunPay", "route-order") is None
    assert store.получить_резерв("route-reservation") is None
    assert store.свободные_единицы(PRODUCT_ID) == tuple(units)


def test_router_requires_explicit_product_mapping_and_does_not_create_partial_reserve(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = [сформировать_идентификатор_единицы(ACCOUNT_A, value) for value in assets]
    store.добавить_единицы(PRODUCT_ID, units)
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A))

    with pytest.raises(НедостаточноЕдиниц):
        router.зарезервировать_наборы(
            _order(), "route-reservation", (ACCOUNT_A,), {ACCOUNT_A: _cache(ACCOUNT_A, assets)}, {},
        )

    assert store.получить_заказ("FunPay", "route-order") is None
    assert store.получить_резерв("route-reservation") is None
    assert store.свободные_единицы(PRODUCT_ID) == tuple(units)


def test_router_does_not_infer_product_mapping_from_inventory_names(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = [сформировать_идентификатор_единицы(ACCOUNT_A, value) for value in assets]
    store.добавить_единицы(PRODUCT_ID, units)
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A))
    wrong_product_mapping = {
        unit_id: "another-product"
        for unit_id in units
    }

    with pytest.raises(НедостаточноЕдиниц):
        router.зарезервировать_наборы(
            _order(),
            "route-reservation",
            (ACCOUNT_A,),
            {ACCOUNT_A: _cache(ACCOUNT_A, assets)},
            wrong_product_mapping,
        )

    assert store.получить_заказ("FunPay", "route-order") is None


def test_router_rejects_cache_owned_by_different_account_before_reserving(tmp_path):
    assets = tuple(str(value) for value in range(100, 105))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    router = SteamAccountReservationRouter(SteamInventoryReservationAdapter(store), _sessions(ACCOUNT_A))

    with pytest.raises(ValueError, match="не совпадает с владельцем"):
        router.зарезервировать_наборы(
            _order(), "route-reservation", (ACCOUNT_A,), {ACCOUNT_A: _cache(ACCOUNT_B, assets)}, {},
        )

    assert store.получить_заказ("FunPay", "route-order") is None


def test_updater_deploys_steam_account_routing_gate():
    from pathlib import Path
    import re

    root = Path(__file__).resolve().parents[1]
    source = (root / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)

    assert manifest
    assert "services/steam_account_routing.py" in re.findall(r"'([^']+)'", manifest.group(1))
    assert "services/steam_product_mapping.py" in re.findall(r"'([^']+)'", manifest.group(1))
    assert "services/steam_mapping_preview.py" in re.findall(r"'([^']+)'", manifest.group(1))


def test_router_does_not_fallback_after_atomic_reservation_conflict(tmp_path):
    assets_a = tuple(str(value) for value in range(100, 105))
    assets_b = tuple(str(value) for value in range(200, 205))
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units_a = [сформировать_идентификатор_единицы(ACCOUNT_A, value) for value in assets_a]
    units_b = [сформировать_идентификатор_единицы(ACCOUNT_B, value) for value in assets_b]
    store.добавить_единицы(PRODUCT_ID, (*units_a, *units_b))
    adapter = SteamInventoryReservationAdapter(store)
    adapter.зарезервировать_активы(_order("other-order"), "other-reservation", ACCOUNT_A, assets_a)
    router = SteamAccountReservationRouter(adapter, _sessions(ACCOUNT_A, ACCOUNT_B))

    with pytest.raises(НедостаточноЕдиниц):
        router.зарезервировать_наборы(
            _order(),
            "route-reservation",
            (ACCOUNT_A, ACCOUNT_B),
            {ACCOUNT_A: _cache(ACCOUNT_A, assets_a), ACCOUNT_B: _cache(ACCOUNT_B, assets_b)},
            _product_mapping((ACCOUNT_A, assets_a), (ACCOUNT_B, assets_b)),
        )

    assert store.получить_резерв("route-reservation") is None
    assert store.свободные_единицы(PRODUCT_ID) == tuple(units_b)
