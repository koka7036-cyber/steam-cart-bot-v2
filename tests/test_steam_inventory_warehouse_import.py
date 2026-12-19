from dataclasses import replace
import time

import pytest

from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.sqlite_trading_store import КонфликтРезервирования, SQLiteТорговоеХранилище
from services.steam_inventory_warehouse_import import импортировать_снимки_steam_в_общий_склад


STEAM_ID_A = "76561197960265729"
STEAM_ID_B = "76561197960265730"


def _card(owner: str, asset_id: str) -> SteamInventoryCard:
    return SteamInventoryCard(
        unit_id=f"steam-card:v1:{owner}:{asset_id}",
        asset_id=asset_id,
        game_name="Игра",
        card_name=f"Карточка {asset_id}",
    )


def _batch(*snapshots: SteamAccountInventorySnapshot):
    owners = tuple(snapshot.steamid64 for snapshot in snapshots)
    return ПодтверждённыеСнимкиПрофилейSteam(
        tuple(f"profile-{index}" for index, _ in enumerate(snapshots)),
        snapshots,
        owners,
        {owner: f"Профиль {index}" for index, owner in enumerate(owners)},
    )


def test_import_preview_only_maps_observed_units_and_does_not_change_stock(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    snapshot = SteamAccountInventorySnapshot(
        STEAM_ID_A, (_card(STEAM_ID_A, "101"), _card(STEAM_ID_A, "102")),
    )
    mapping = {
        f"steam-card:v1:{STEAM_ID_A}:101": "steam-set",
        f"steam-card:v1:{STEAM_ID_A}:999": "steam-set",
    }

    report = импортировать_снимки_steam_в_общий_склад(
        _batch(snapshot), mapping, store,
    )

    assert report.наблюдалось_единиц == 2
    assert report.сопоставлено_единиц == 1
    assert report.без_сопоставления == 1
    assert report.сверка.новых == 1
    assert report.сверка.применено is False
    assert store.свободные_единицы("steam-set") == ()


def test_import_requires_explicit_apply_and_repeat_is_idempotent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    snapshot = SteamAccountInventorySnapshot(STEAM_ID_A, (_card(STEAM_ID_A, "101"),))
    mapping = {f"steam-card:v1:{STEAM_ID_A}:101": "steam-set"}

    first = импортировать_снимки_steam_в_общий_склад(
        _batch(snapshot), mapping, store, применить=True,
    )
    repeated = импортировать_снимки_steam_в_общий_склад(
        _batch(snapshot), mapping, store, применить=True,
    )

    assert first.сверка.новых == 1
    assert first.сверка.применено is True
    assert repeated.сверка.новых == 0
    assert repeated.сверка.свободных == 1
    assert store.свободные_единицы("steam-set") == (f"steam-card:v1:{STEAM_ID_A}:101",)


def test_import_never_removes_stock_missing_from_the_latest_snapshot(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    absent_from_snapshot = f"steam-card:v1:{STEAM_ID_A}:999"
    present_in_snapshot = f"steam-card:v1:{STEAM_ID_A}:101"
    store.добавить_единицы("steam-set", [absent_from_snapshot])
    snapshot = SteamAccountInventorySnapshot(STEAM_ID_A, (_card(STEAM_ID_A, "101"),))

    report = импортировать_снимки_steam_в_общий_склад(
        _batch(snapshot),
        {
            absent_from_snapshot: "steam-set",
            present_in_snapshot: "steam-set",
        },
        store,
        применить=True,
    )

    assert report.сверка.новых == 1
    assert store.свободные_единицы("steam-set") == tuple(sorted((
        absent_from_snapshot,
        present_in_snapshot,
    )))


def test_import_rejects_stale_snapshot_batch(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    batch = replace(
        _batch(SteamAccountInventorySnapshot(STEAM_ID_A, (_card(STEAM_ID_A, "101"),))),
        получено_монотонно=time.monotonic() - 121,
    )

    with pytest.raises(ValueError, match="свеж"):
        импортировать_снимки_steam_в_общий_склад(
            batch, {f"steam-card:v1:{STEAM_ID_A}:101": "steam-set"}, store,
        )

    assert store.свободные_единицы("steam-set") == ()


def test_import_rejects_nonfinite_snapshot_capture_time(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    batch = replace(
        _batch(SteamAccountInventorySnapshot(STEAM_ID_A, (_card(STEAM_ID_A, "101"),))),
        получено_монотонно=float("nan"),
    )

    with pytest.raises(ValueError, match="Время получения"):
        импортировать_снимки_steam_в_общий_склад(
            batch, {f"steam-card:v1:{STEAM_ID_A}:101": "steam-set"}, store,
        )

    assert store.свободные_единицы("steam-set") == ()


def test_import_is_atomic_when_a_mapped_unit_belongs_to_another_product(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    existing = f"steam-card:v1:{STEAM_ID_A}:101"
    store.добавить_единицы("other-product", [existing])
    snapshot = SteamAccountInventorySnapshot(
        STEAM_ID_A, (_card(STEAM_ID_A, "101"), _card(STEAM_ID_A, "102")),
    )
    mapping = {
        existing: "steam-set",
        f"steam-card:v1:{STEAM_ID_A}:102": "steam-set",
    }

    with pytest.raises(КонфликтРезервирования):
        импортировать_снимки_steam_в_общий_склад(
            _batch(snapshot), mapping, store, применить=True,
        )

    assert store.свободные_единицы("other-product") == (existing,)
    assert store.свободные_единицы("steam-set") == ()


def test_import_rejects_snapshot_owner_mismatch_before_stock_access(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    snapshot = SteamAccountInventorySnapshot(STEAM_ID_B, (_card(STEAM_ID_B, "101"),))
    batch = ПодтверждённыеСнимкиПрофилейSteam(
        ("configured-profile",), (snapshot,), (STEAM_ID_A,), {STEAM_ID_A: "Профиль"},
    )

    with pytest.raises(ValueError, match="профилем"):
        импортировать_снимки_steam_в_общий_склад(
            batch, {f"steam-card:v1:{STEAM_ID_B}:101": "steam-set"}, store,
        )

    assert store.свободные_единицы("steam-set") == ()


def test_import_rejects_noncanonical_card_identity_and_non_boolean_apply(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    bad_card = SteamInventoryCard(
        f"steam-card:v1:{STEAM_ID_A}:101", "102", "Игра", "Карточка",
    )

    with pytest.raises(ValueError, match="идентификатор"):
        импортировать_снимки_steam_в_общий_склад(
            _batch(SteamAccountInventorySnapshot(STEAM_ID_A, (bad_card,))),
            {f"steam-card:v1:{STEAM_ID_A}:101": "steam-set"}, store,
        )

    with pytest.raises(ValueError, match="режим"):
        импортировать_снимки_steam_в_общий_склад(
            _batch(SteamAccountInventorySnapshot(STEAM_ID_A, (_card(STEAM_ID_A, "101"),))),
            {f"steam-card:v1:{STEAM_ID_A}:101": "steam-set"}, store, применить=1,
        )
