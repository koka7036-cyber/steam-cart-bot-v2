import json
import sqlite3

import pytest

from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_route_advisory import (
    прочитать_legacy_резервы_steam,
    предпросмотреть_маршрут_steam,
)
from services.steam_set_product_rules import SteamSetProductRules
from services.sqlite_trading_store import SQLiteТорговоеХранилище


STEAM_ID_A = "76561197960265729"
STEAM_ID_B = "76561197960265730"
PRODUCT_ID = "steam-set"


def _card(owner, asset_id, class_id):
    return SteamInventoryCard(
        unit_id=f"steam-card:v1:{owner}:{asset_id}",
        asset_id=asset_id,
        game_name="Игра",
        card_name=f"Карта {class_id}",
        class_id=class_id,
        instance_id="0",
    )


def _rules():
    return SteamSetProductRules(
        {"version": 1, "products": {PRODUCT_ID: [["101", "0"], ["202", "0"]]}},
        [PRODUCT_ID],
    )


def _snapshots():
    return (
        SteamAccountInventorySnapshot(STEAM_ID_A, (
            _card(STEAM_ID_A, "1001", "101"),
            _card(STEAM_ID_A, "1002", "202"),
        )),
        SteamAccountInventorySnapshot(STEAM_ID_B, (
            _card(STEAM_ID_B, "2001", "101"),
            _card(STEAM_ID_B, "2002", "202"),
        )),
    )


def _store(path):
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы(PRODUCT_ID, (
        f"steam-card:v1:{STEAM_ID_A}:1001",
        f"steam-card:v1:{STEAM_ID_A}:1002",
        f"steam-card:v1:{STEAM_ID_B}:2001",
        f"steam-card:v1:{STEAM_ID_B}:2002",
    ))
    return store


def _preview(path, *, orders=None, vouchers=None):
    return предпросмотреть_маршрут_steam(
        _snapshots(),
        (STEAM_ID_A, STEAM_ID_B),
        _rules(),
        PRODUCT_ID,
        1,
        path,
        заказы=orders or {},
        ваучеры=vouchers or {},
        проданные_asset_id=(),
        проданные_asset_id_по_владельцам={},
        сейчас=1000,
    )


def test_read_only_route_skips_first_account_blocked_by_legacy_funpay_reservation(tmp_path):
    path = tmp_path / "trading.sqlite3"
    _store(path)
    before = path.read_bytes()
    orders = {"order-a": {
        "status": "sending",
        "reservation": {"steamid64": STEAM_ID_A, "asset_ids": ["1001"]},
    }}

    preview = _preview(path, orders=orders)

    assert preview.steamid64 == STEAM_ID_B
    assert preview.доступно_наборов == 1
    assert preview.запрошено_наборов == 1
    assert preview.доступно_карт == 2
    assert preview.требуется_карт == 2
    assert path.read_bytes() == before


def test_read_only_route_excludes_voucher_holds_and_nonavailable_core_units(tmp_path):
    path = tmp_path / "trading.sqlite3"
    _store(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state='manual_review' WHERE unit_id=?",
            (f"steam-card:v1:{STEAM_ID_B}:2002",),
        )
    before = path.read_bytes()
    vouchers = {"voucher": {
        "delivery_state": "uncertain",
        "steamid64": STEAM_ID_B,
        "reserved_asset_ids": ["2001"],
    }}
    orders = {"order-a": {
        "status": "sending",
        "reservation": {"steamid64": STEAM_ID_A, "asset_ids": ["1001"]},
    }}

    preview = _preview(path, orders=orders, vouchers=vouchers)

    assert preview.steamid64 is None
    assert preview.доступно_наборов == 0
    assert path.read_bytes() == before


def test_read_only_route_refuses_to_guess_when_core_database_is_missing(tmp_path):
    path = tmp_path / "missing.sqlite3"

    with pytest.raises(ValueError, match="ещё не содержит"):
        _preview(path)

    assert not path.exists()


def test_read_only_route_refuses_partial_or_duplicate_profile_order(tmp_path):
    path = tmp_path / "trading.sqlite3"
    _store(path)
    snapshots = _snapshots()

    with pytest.raises(ValueError, match="не совпадает"):
        предпросмотреть_маршрут_steam(
            snapshots, (STEAM_ID_A,), _rules(), PRODUCT_ID, 1, path,
            заказы={}, ваучеры={}, проданные_asset_id=(),
            проданные_asset_id_по_владельцам={}, сейчас=1000,
        )


def test_legacy_route_ledgers_are_read_only_and_keep_owner_scoped_tombstones(tmp_path):
    funpay = tmp_path / "funpay_orders.json"
    vouchers = tmp_path / "vouchers.json"
    funpay.write_text(json.dumps({
        "orders": {"done": {
            "status": "completed",
            "consumed_asset_ids": ["1001"],
            "consumed_steamid64": STEAM_ID_A,
        }},
        "consumed_asset_ids": ["1001"],
        "consumed_asset_ids_by_steamid": {STEAM_ID_A: ["1001"]},
    }), encoding="utf-8")
    vouchers.write_text(json.dumps({
        "admin_id": None,
        "vouchers": {"synthetic-code": {"used": False}},
    }), encoding="utf-8")
    before = (funpay.read_bytes(), vouchers.read_bytes())

    orders, voucher_rows, consumed, by_owner = прочитать_legacy_резервы_steam(funpay, vouchers)

    assert set(orders) == {"done"}
    assert set(voucher_rows) == {"synthetic-code"}
    assert consumed == ["1001"]
    assert by_owner == {STEAM_ID_A: ["1001"]}
    assert (funpay.read_bytes(), vouchers.read_bytes()) == before


def test_legacy_route_voucher_reader_fails_closed_on_duplicate_json_keys(tmp_path):
    vouchers = tmp_path / "vouchers.json"
    vouchers.write_text('{"vouchers": {}, "vouchers": {}}', encoding="utf-8")

    with pytest.raises(ValueError, match="журнал ваучеров"):
        прочитать_legacy_резервы_steam(tmp_path / "missing.json", vouchers)
