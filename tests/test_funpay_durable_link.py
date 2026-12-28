"""Связь журнала FunPay и ядра на синтетических снимках Steam."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import threading
import time

import pytest

from services.funpay_core_reservation_bridge import связать_запись_funpay_с_ядром
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import Заказ, СостояниеЗаказа


OWNER = "76561198000000001"
NUMBER = "A1B2C3D4"
PRODUCT = "steam-set"


def prepare(tmp_path, size=5):
    classes = [[str(100 + i), "0"] for i in range(size)]
    rules = SteamSetProductRules({"version": 1, "products": {PRODUCT: classes}}, [PRODUCT])
    assets = [str(1000 + i) for i in range(size * 2)]
    cards = tuple(
        SteamInventoryCard(f"steam-card:v1:{OWNER}:{asset}", asset, "Игра", "Карта",
                           classes[i % size][0], "0")
        for i, asset in enumerate(assets)
    )
    batch = ПодтверждённыеСнимкиПрофилейSteam(
        ("profile",), (SteamAccountInventorySnapshot(OWNER, cards),), (OWNER,),
        {OWNER: "Профиль"},
    )
    order = Заказ("FunPay", NUMBER, PRODUCT, 2, СостояниеЗаказа.ОПЛАЧЕН, f"FunPay:{NUMBER}")
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы(PRODUCT, tuple(c.unit_id for c in cards))
    path = tmp_path / "orders.json"
    key = f"fp-order-{NUMBER}"
    path.write_text(json.dumps({"orders": {key: {
        "key": key, "funpay_order_number": NUMBER, "status": "reserved", "sets_total": 2,
        "reservation": {"steamid64": OWNER, "asset_ids": assets},
    }}}), encoding="utf-8")
    lock = threading.Lock()

    def save(data):
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data), encoding="utf-8")
        temp.replace(path)

    args = dict(order=order, store=store, правила=rules, снимки=batch, ledger_lock=lock,
                load_ledger=lambda: json.loads(path.read_text(encoding="utf-8")), save_ledger=save)
    return args, path, key


@pytest.mark.parametrize("size", [1, 5])
def test_link_preserves_exact_assets_and_retries(tmp_path, size):
    args, path, key = prepare(tmp_path, size)
    first = связать_запись_funpay_с_ядром(**args)
    assert len(first.единицы) == 2 * size
    assert json.loads(path.read_text(encoding="utf-8"))["orders"][key]["core_reservation_id"] == first.идентификатор
    assert связать_запись_funpay_с_ядром(**args) == first
    assert args["store"].проверить_целостность().здорово


def test_failed_ledger_write_recovers_after_reopening_store(tmp_path):
    args, path, key = prepare(tmp_path)
    save = args["save_ledger"]
    def fail(_data):
        raise OSError("ошибка записи")
    args["save_ledger"] = fail
    with pytest.raises(OSError):
        связать_запись_funpay_с_ядром(**args)
    first = args["store"].получить_резерв_заказа("FunPay", NUMBER)
    assert first is not None
    assert "core_reservation_id" not in json.loads(path.read_text(encoding="utf-8"))["orders"][key]
    args.update(store=SQLiteТорговоеХранилище(tmp_path / "core.sqlite3"), save_ledger=save)
    assert связать_запись_funpay_с_ядром(**args) == first


def test_concurrent_retries_share_one_reservation(tmp_path):
    args, path, key = prepare(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: связать_запись_funpay_с_ядром(**args), range(8)))
    assert all(result == results[0] for result in results)
    assert json.loads(path.read_text(encoding="utf-8"))["orders"][key]["core_reservation_id"] == results[0].идентификатор


@pytest.mark.parametrize("failure", ["stale", "future", "owner", "class", "duplicate", "unknown"])
def test_invalid_snapshot_or_assets_never_reserve(tmp_path, failure):
    args, path, key = prepare(tmp_path)
    batch = args["снимки"]
    if failure in {"stale", "future"}:
        args["снимки"] = replace(batch, получено_монотонно=time.monotonic() + (500 if failure == "future" else -500))
    elif failure == "owner":
        args["снимки"] = replace(batch, steamid64_по_профилям=("76561198000000002",))
    elif failure == "class":
        snapshot = batch.снимки[0]
        cards = (replace(snapshot.cards[0], class_id="999"), *snapshot.cards[1:])
        args["снимки"] = replace(batch, снимки=(replace(snapshot, cards=cards),))
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        assets = data["orders"][key]["reservation"]["asset_ids"]
        assets[0] = assets[1] if failure == "duplicate" else "999999"
        path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        связать_запись_funpay_с_ядром(**args)
    assert args["store"].получить_резерв_заказа("FunPay", NUMBER) is None
    assert path.read_bytes() == before
