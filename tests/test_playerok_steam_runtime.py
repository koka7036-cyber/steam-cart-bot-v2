import json
from pathlib import Path

import pytest

from product_model import Product
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_steam_runtime import создать_планировщик_steam_playerok
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asf_inventory_adapter import parse_asf_inventory_response


def test_runtime_reads_verified_profiles_and_never_reserves(tmp_path, monkeypatch):
    import steam_asf
    import services.asf_remote_store as remote

    owner = "76561198000000001"
    product = Product("set", "Steam", "Набор", "manual", "set", 1, 2, "RUB", 1, "steam_trade", "low",
                      playerok_item_id="item-42", playerok_sets_per_item=1, catalog_active=True)
    record = {"deal_id": "deal-17", "item_id": "item-42", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    event = нормализовать_playerok_событие({"deal_id": "deal-17", "item_id": "item-42",
                                           "event_type": "ITEM_PAID", "status": "paid", "sets": None})
    quantity = ПодтверждённоеКоличествоPlayerok("deal-17", "item-42", 1)
    with SQLiteТорговоеХранилище(tmp_path / "core.sqlite3") as store:
        planner = создать_планировщик_steam_playerok(tmp_path, tmp_path, store)
        with pytest.raises(ValueError):
            planner(record, event, None, (product,))
        with pytest.raises(RuntimeError, match="источники Steam"):
            planner(record, event, quantity, (product,))
        (tmp_path / "steam_accounts.json").write_text(json.dumps({
            "active": "main", "accounts": {"main": {"display_name": "Профиль", "steam_id": owner,
                                                     "asf_bot": "demo_asf_bot"}},
        }), encoding="utf-8")
        (tmp_path / "steam_set_rules.json").write_text(json.dumps({
            "version": 1, "products": {"set": [["20000000001", "0"]]},
        }), encoding="utf-8")
        (tmp_path / "funpay_orders.json").write_text('{"orders":{}}', encoding="utf-8")
        (tmp_path / "vouchers.json").write_text('{"vouchers":{}}', encoding="utf-8")
        fixture = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
        page = parse_asf_inventory_response(json.loads(fixture.read_text(encoding="utf-8")), "demo_asf_bot")
        page["descriptions"][0]["tradable"] = True
        calls = []

        class FakeRemote:
            def __init__(self, _): pass
            def client_for_bot(self, _): raise AssertionError("Сеть запрещена")

        monkeypatch.setattr(remote, "RemoteAsfStore", FakeRemote)
        monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard",
                            lambda bot, steamid, **kw: calls.append((bot, steamid)) or {
                                "состояние": "подтверждено", "подключено": True, "совпадает": True})
        monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda bot, **kw: page)
        store.добавить_единицы("set", [f"steam-card:v1:{owner}:10000000001"])
        plan = planner(record, event, quantity, (product,))
        assert plan.steamid64 == owner and len(plan.единицы) == 1
        assert calls == [("demo_asf_bot", owner)] * 2
        assert store.получить_резерв_заказа("Playerok", "deal-17") is None
