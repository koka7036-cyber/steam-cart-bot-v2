from copy import deepcopy

import pytest

from services.steam_account_inventory_projection import проектировать_остаток_аккаунта
from services.steam_account_inventory_projection import проецировать_остатки_снимков
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard


STEAM_ID_A = "76561197960265729"
STEAM_ID_B = "76561197960265730"


def _cache(steamid64, *asset_ids):
    return {
        "steamid64": steamid64,
        "updated_at": 123,
        "total_cards": len(asset_ids),
        "games": {"Игра": {"Карточка": [str(asset_id) for asset_id in asset_ids]}},
    }


def test_projection_scopes_identical_numeric_asset_ids_to_their_steam_owner():
    orders = {"order-b": {
        "status": "delivery_uncertain",
        "reservation": {"steamid64": STEAM_ID_B, "asset_ids": ["1001"]},
    }}

    available_a = проектировать_остаток_аккаунта(_cache(STEAM_ID_A, "1001", "1002"), STEAM_ID_A, orders, {})
    available_b = проектировать_остаток_аккаунта(_cache(STEAM_ID_B, "1001", "1002"), STEAM_ID_B, orders, {})

    assert available_a["games"]["Игра"]["Карточка"] == ["1001", "1002"]
    assert available_b["games"]["Игра"]["Карточка"] == ["1002"]


def test_projection_scopes_consumed_asset_tombstones_to_owner():
    orders = {"sold-b": {
        "status": "completed",
        "reservation": None,
        "consumed_steamid64": STEAM_ID_B,
        "consumed_asset_ids": ["1001"],
    }}

    available_a = проектировать_остаток_аккаунта(_cache(STEAM_ID_A, "1001"), STEAM_ID_A, orders, {})
    available_b = проектировать_остаток_аккаунта(_cache(STEAM_ID_B, "1001"), STEAM_ID_B, orders, {})

    assert available_a["games"]["Игра"]["Карточка"] == ["1001"]
    assert available_b["games"]["Игра"]["Карточка"] == []


def test_projection_fails_closed_for_legacy_reservation_without_owner():
    orders = {"legacy": {
        "status": "sending",
        "reservation": {"asset_ids": ["1001"]},
    }}

    filtered = проектировать_остаток_аккаунта(_cache(STEAM_ID_A, "1001", "1002"), STEAM_ID_A, orders, {})

    assert filtered["games"]["Игра"]["Карточка"] == []
    assert filtered["total_cards"] == 0


def test_projection_fails_closed_for_legacy_consumed_tombstone_without_owner():
    orders = {"legacy-sold": {
        "status": "completed",
        "reservation": None,
        "consumed_asset_ids": ["1001"],
    }}

    filtered = проектировать_остаток_аккаунта(_cache(STEAM_ID_A, "1001"), STEAM_ID_A, orders, {})

    assert filtered["games"]["Игра"]["Карточка"] == []
    assert filtered["total_cards"] == 0


def test_projection_fails_closed_for_unscoped_ledger_tombstones():
    filtered = проектировать_остаток_аккаунта(
        _cache(STEAM_ID_A, "1001", "1002"), STEAM_ID_A, {}, {}, ["1001"],
    )

    assert filtered["games"]["Игра"]["Карточка"] == []
    assert filtered["total_cards"] == 0


def test_projection_accepts_flat_tombstones_only_when_owner_map_covers_them():
    available_a = проектировать_остаток_аккаунта(
        _cache(STEAM_ID_A, "1001"), STEAM_ID_A, {}, {}, ["1001"],
        {STEAM_ID_B: ["1001"]},
    )
    available_b = проектировать_остаток_аккаунта(
        _cache(STEAM_ID_B, "1001"), STEAM_ID_B, {}, {}, ["1001"],
        {STEAM_ID_B: ["1001"]},
    )

    assert available_a["games"]["Игра"]["Карточка"] == ["1001"]
    assert available_b["games"]["Игра"]["Карточка"] == []


def test_projection_rejects_flat_tombstones_missing_from_owner_map():
    filtered = проектировать_остаток_аккаунта(
        _cache(STEAM_ID_A, "1001"), STEAM_ID_A, {}, {}, ["1001"],
        {STEAM_ID_B: ["1002"]},
    )

    assert filtered["total_cards"] == 0


def test_projection_scopes_voucher_reservation_to_owner():
    vouchers = {"PIN": {
        "delivery_state": "uncertain",
        "steamid64": STEAM_ID_B,
        "reserved_asset_ids": ["1001"],
    }}

    available_a = проектировать_остаток_аккаунта(_cache(STEAM_ID_A, "1001"), STEAM_ID_A, {}, vouchers)
    available_b = проектировать_остаток_аккаунта(_cache(STEAM_ID_B, "1001"), STEAM_ID_B, {}, vouchers)

    assert available_a["games"]["Игра"]["Карточка"] == ["1001"]
    assert available_b["games"]["Игра"]["Карточка"] == []


def test_projection_fails_closed_for_legacy_voucher_without_owner():
    vouchers = {"PIN": {"delivery_state": "uncertain", "reserved_asset_ids": ["1001"]}}

    filtered = проектировать_остаток_аккаунта(_cache(STEAM_ID_A, "1001"), STEAM_ID_A, {}, vouchers)

    assert filtered["games"]["Игра"]["Карточка"] == []
    assert filtered["total_cards"] == 0


@pytest.mark.parametrize(
    "cache, owner, orders, vouchers, tombstones",
    [
        (_cache(STEAM_ID_A, "1"), STEAM_ID_B, {}, {}, []),
        (_cache(STEAM_ID_A, "1", "1"), STEAM_ID_A, {}, {}, []),
        (_cache(STEAM_ID_A, "١"), STEAM_ID_A, {}, {}, []),
        (_cache(STEAM_ID_A, "1"), STEAM_ID_A, {"bad": None}, {}, []),
        (_cache(STEAM_ID_A, "1"), STEAM_ID_A, {}, {"bad": None}, []),
    ],
)
def test_projection_fails_closed_on_invalid_inputs(cache, owner, orders, vouchers, tombstones):
    before = deepcopy(cache)

    filtered = проектировать_остаток_аккаунта(cache, owner, orders, vouchers, tombstones)

    assert filtered["total_cards"] == 0
    assert all(not assets for cards in filtered["games"].values() for assets in cards.values())
    assert cache == before


def test_projection_composes_multiple_read_only_steam_snapshots_with_shared_ledgers():
    snapshots = (
        SteamAccountInventorySnapshot(STEAM_ID_A, (
            SteamInventoryCard(f"steam-card:v1:{STEAM_ID_A}:1001", "1001", "Игра", "Карта"),
            SteamInventoryCard(f"steam-card:v1:{STEAM_ID_A}:1002", "1002", "Игра", "Карта"),
        )),
        SteamAccountInventorySnapshot(STEAM_ID_B, (
            SteamInventoryCard(f"steam-card:v1:{STEAM_ID_B}:1001", "1001", "Игра", "Карта"),
        )),
    )
    orders = {"order-b": {
        "status": "delivery_uncertain",
        "reservation": {"steamid64": STEAM_ID_B, "asset_ids": ["1001"]},
    }}

    caches = проецировать_остатки_снимков(snapshots, 123, orders=orders, vouchers={})

    assert tuple(caches) == (STEAM_ID_A, STEAM_ID_B)
    assert caches[STEAM_ID_A]["games"]["Игра"]["Карта"] == ["1001", "1002"]
    assert caches[STEAM_ID_B]["games"]["Игра"]["Карта"] == []


def test_projection_refuses_duplicate_snapshot_owner():
    snapshot = SteamAccountInventorySnapshot(STEAM_ID_A, ())

    with pytest.raises(ValueError, match="повтор"):
        проецировать_остатки_снимков((snapshot, snapshot), 123)
