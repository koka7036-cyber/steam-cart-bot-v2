import json
import threading
import urllib.error
import urllib.request
from decimal import Decimal

from dashboard_local import создать_локальный_сервер
from product_catalog import save_catalog
from product_model import Product
from services.sqlite_trading_store import SQLiteТорговоеХранилище


STEAM_ID_A = "76561197960265729"
STEAM_ID_B = "76561197960265730"
PRODUCT_ID = "LOCAL-STEAM-SET"


def _product():
    return Product(
        product_id=PRODUCT_ID,
        category="Steam",
        name="Тестовый набор",
        source="manual",
        source_product_id=PRODUCT_ID,
        purchase_price=Decimal("4"),
        sale_price=Decimal("10"),
        currency="RUB",
        quantity=2,
        delivery_method="manual",
        risk_level="low",
    )


def _inventory(asset_ids):
    classes = ("101", "202")
    assets = []
    descriptions = []
    for asset_id, class_id in zip(asset_ids, classes):
        assets.append({
            "appid": "753", "contextid": "6", "assetid": asset_id,
            "classid": class_id, "instanceid": "0",
        })
        descriptions.append({
            "classid": class_id,
            "instanceid": "0",
            "name": f"Карта {class_id}",
            "market_hash_name": f"Карта {class_id}",
            "tags": [
                {"internal_name": "item_class_2"},
                {"internal_name": "cardborder_0"},
                {"category": "Game", "localized_tag_name": "Тестовая игра"},
            ],
        })
    return {"success": True, "assets": assets, "descriptions": descriptions, "more_items": False}


def test_local_route_preview_uses_confirmed_asf_and_read_only_core_and_legacy_stock(tmp_path, monkeypatch):
    import steam_asf

    save_catalog(tmp_path / "products.json", (_product(),))
    (tmp_path / "steam_set_rules.json").write_text(json.dumps({
        "version": 1,
        "products": {PRODUCT_ID: [["101", "0"], ["202", "0"]]},
    }), encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "first",
        "accounts": {
            "first": {"display_name": "Первый", "steam_id": STEAM_ID_A, "asf_bot": "first-asf"},
            "second": {"display_name": "Второй", "steam_id": STEAM_ID_B, "asf_bot": "second-asf"},
        },
    }), encoding="utf-8")
    (tmp_path / "funpay_orders.json").write_text(json.dumps({
        "orders": {"active-order": {
            "status": "sending",
            "reservation": {"steamid64": STEAM_ID_A, "asset_ids": ["1001"]},
        }},
    }), encoding="utf-8")
    (tmp_path / "vouchers.json").write_text(json.dumps({"admin_id": None, "vouchers": {}}), encoding="utf-8")

    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    unit_ids = (
        f"steam-card:v1:{STEAM_ID_A}:1001", f"steam-card:v1:{STEAM_ID_A}:1002",
        f"steam-card:v1:{STEAM_ID_B}:2001", f"steam-card:v1:{STEAM_ID_B}:2002",
    )
    store.добавить_единицы(PRODUCT_ID, unit_ids)

    identity_calls = []
    inventory_calls = []
    pages = {"first-asf": _inventory(("1001", "1002")), "second-asf": _inventory(("2001", "2002"))}
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard", lambda bot, steam_id: (
        identity_calls.append((bot, steam_id)) or {
            "состояние": "подтверждено", "подключено": True, "совпадает": True,
        }
    ))
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda bot: (
        inventory_calls.append(bot) or pages[bot]
    ))

    immutable_paths = (
        tmp_path / "products.json", tmp_path / "steam_set_rules.json",
        tmp_path / "steam_accounts.json", tmp_path / "funpay_orders.json",
        tmp_path / "vouchers.json", tmp_path / "trading_core.sqlite3",
    )
    before = tuple(path.read_bytes() for path in immutable_paths)
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-route-preview-integration-token-00001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        products_request = urllib.request.Request(f"{base}/api/steam/route-products", headers=headers)
        with urllib.request.urlopen(products_request, timeout=3) as response:
            products = json.loads(response.read().decode("utf-8"))
        assert products == {"товары": [{"товар": PRODUCT_ID, "название": "Тестовый набор"}]}
        assert identity_calls == []
        assert inventory_calls == []

        request = urllib.request.Request(
            f"{base}/api/steam/route-preview",
            data=json.dumps({"товар": PRODUCT_ID, "количество": 1}).encode("utf-8"),
            method="POST",
            headers={**headers, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            result = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert identity_calls == [("first-asf", STEAM_ID_A), ("second-asf", STEAM_ID_B)]
    assert inventory_calls == ["first-asf", "second-asf"]
    assert result == {
        "товар": "Тестовый набор",
        "профиль": "Второй",
        "доступно_наборов": 1,
        "запрошено_наборов": 1,
        "доступно_карт": 2,
        "требуется_карт": 2,
        "резерв_создан": False,
    }
    serialized = json.dumps(result)
    assert STEAM_ID_A not in serialized and STEAM_ID_B not in serialized
    assert all(asset_id not in serialized for asset_id in ("1001", "1002", "2001", "2002"))
    assert tuple(path.read_bytes() for path in immutable_paths) == before


def test_local_route_preview_stops_before_inventory_when_any_identity_mismatches(tmp_path, monkeypatch):
    import steam_asf

    save_catalog(tmp_path / "products.json", (_product(),))
    (tmp_path / "steam_set_rules.json").write_text(json.dumps({
        "version": 1, "products": {PRODUCT_ID: [["101", "0"], ["202", "0"]]},
    }), encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "first",
        "accounts": {
            "first": {"display_name": "Первый", "steam_id": STEAM_ID_A, "asf_bot": "first-asf"},
            "second": {"display_name": "Второй", "steam_id": STEAM_ID_B, "asf_bot": "second-asf"},
        },
    }), encoding="utf-8")
    (tmp_path / "funpay_orders.json").write_text('{"orders": {}}', encoding="utf-8")
    (tmp_path / "vouchers.json").write_text('{"vouchers": {}}', encoding="utf-8")
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    store.добавить_единицы(PRODUCT_ID, ("steam-card:v1:76561197960265729:1001",))

    inventory_calls = []
    identity_calls = []
    def identity(bot, _steam_id):
        identity_calls.append(bot)
        return {
            "состояние": "не_совпадает" if bot == "second-asf" else "подтверждено",
            "подключено": True,
            "совпадает": bot != "second-asf",
        }
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard", identity)
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda bot: inventory_calls.append(bot))

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-route-identity-mismatch-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/route-preview",
            data=json.dumps({"товар": PRODUCT_ID, "количество": 1}).encode("utf-8"),
            method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            urllib.request.urlopen(request, timeout=3)
            raise AssertionError("Маршрут без полного подтверждения SteamID64 не должен возвращаться")
        except urllib.error.HTTPError as error:
            assert error.code == 503
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert identity_calls == ["first-asf", "second-asf"]
    assert inventory_calls == []
