from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

import pytest

from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада, прочитать_свободные_единицы_steam,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_listing_capacity import рассчитать_свободные_наборы_steam
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import Заказ, СостояниеЗаказа

A, B = "76561198000000001", "76561198000000002"


def make_batch():
    def card(owner, asset, cls, tradable=True):
        return SteamInventoryCard(f"steam-card:v1:{owner}:{asset}", asset, "Игра", "Карта", cls, "0", tradable)

    return ПодтверждённыеСнимкиПрофилейSteam(
        ("a", "b"),
        (SteamAccountInventorySnapshot(A, (card(A, "1", "100"), card(A, "2", "100"),
                                            card(A, "3", "200"), card(A, "4", "200"),
                                            card(A, "5", "200", False))),
         SteamAccountInventorySnapshot(B, (card(B, "1", "100"), card(B, "2", "200")))),
        (A, B), {A: "А", B: "Б"},
    )


def test_counts_only_complete_free_tradable_sets_per_owner(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    batch = make_batch()
    rules = SteamSetProductRules({"version": 1, "products": {"p": [["100", "0"], ["200", "0"]]}}, ["p"])
    units = [card.unit_id for snapshot in batch.снимки for card in snapshot.cards]
    store.добавить_единицы("p", units[:-1])
    order = Заказ("FunPay", "order", "p", 1, СостояниеЗаказа.ОПЛАЧЕН, "key")
    store.зарезервировать_точные_единицы(order, "hold", [units[1]])
    store.закрыть()
    legacy = ({"held": {"status": "sending", "reservation": {"steamid64": A, "asset_ids": ["4"]}}}, {}, [], {})
    reader = lambda candidates: прочитать_свободные_единицы_steam(path, candidates)
    assert рассчитать_свободные_наборы_steam(batch, rules, legacy, reader) == {"p": (1, 0)}
    assert прочитать_свободные_единицы_steam(path, {units[1]: "p"}) == set()
    assert прочитать_свободные_единицы_steam(path, {units[-1]: "p"}) == set()
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_свободные_единицы_steam(path, {units[0]: "other"})


def test_stale_snapshots_and_untrusted_reader_are_rejected():
    batch = make_batch()
    rules = SteamSetProductRules({"version": 1, "products": {"p": [["100", "0"]]}}, ["p"])
    legacy = ({}, {}, [], {})
    with pytest.raises(ValueError):
        рассчитать_свободные_наборы_steam(
            replace(batch, получено_монотонно=time.monotonic() - 121), rules, legacy, lambda _: set(),
        )
    with pytest.raises(ValueError):
        рассчитать_свободные_наборы_steam(batch, rules, legacy, lambda _: {"unknown"})


def test_local_dashboard_reads_asf_only_on_request(tmp_path, monkeypatch):
    import steam_asf
    from dashboard_local import создать_локальный_сервер
    from product_catalog import save_catalog
    from product_model import Product
    from services.steam_asf_inventory_adapter import parse_asf_inventory_response

    product = Product("p", "Steam", "Набор", "manual", "p", Decimal("1"), Decimal("2"),
                      "RUB", 1, "steam_trade", "low", funpay_lot_id="123",
                      funpay_sets_per_item=1, catalog_active=True)
    save_catalog(tmp_path / "products.json", (product,))
    (tmp_path / "steam_set_rules.json").write_text(json.dumps({
        "version": 1, "products": {"p": [["20000000001", "0"]]},
    }), encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "main", "accounts": {"main": {"display_name": "Профиль", "steam_id": A, "asf_bot": "demo_asf_bot"}},
    }), encoding="utf-8")
    (tmp_path / "funpay_orders.json").write_text('{"orders":{}}', encoding="utf-8")
    (tmp_path / "vouchers.json").write_text('{"vouchers":{}}', encoding="utf-8")
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    store.добавить_единицы("p", [f"steam-card:v1:{A}:10000000001"])
    store.закрыть()
    fixture = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
    page = parse_asf_inventory_response(json.loads(fixture.read_text(encoding="utf-8")), "demo_asf_bot")
    page["descriptions"][0]["tradable"] = True
    calls = []
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard",
                        lambda *args: calls.append("identity") or {
                            "состояние": "подтверждено", "подключено": True, "совпадает": True})
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda *_: calls.append("inventory") or page)
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    item = {"product_id": "p", "platform": "FunPay", "category": "test", "source_category": "Steam",
            "units_per_lot": 1, "lots": 2, "language": "ru", "title": "{name}", "description": "{name}"}

    def request(**flags):
        body = json.dumps({"items": [item], **flags}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/listings/preview",
                                     data=body, headers={"Content-Type": "application/json",
                                                         "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    try:
        assert request()["rows"][0]["stock_plan"]["lots"] is None
        assert not calls
        with pytest.raises(urllib.error.HTTPError) as error:
            request(read_steam=True, read_funpay=True)
        assert error.value.code == 400 and not calls
        checked = request(read_steam=True)["rows"][0]
        assert checked["stock_plan"]["lots"] == 1 and not checked["ready"]
        assert calls == ["identity", "inventory", "identity"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
