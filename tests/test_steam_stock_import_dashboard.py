from dataclasses import replace
from decimal import Decimal
import http.client
import json
from pathlib import Path
import select
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище, КонфликтРезервирования
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules
from services.steam_stock_import_dashboard import SteamStockImportConflict, сверить_импорт_склада_steam

A, B = "76561198000000001", "76561198000000002"


def batch():
    def card(owner, asset, cls="100", tradable=True):
        return SteamInventoryCard(f"steam-card:v1:{owner}:{asset}", asset, "Игра", f"Карта {asset}",
                                  cls, "0", tradable)
    snapshots = (
        SteamAccountInventorySnapshot(A, (card(A, "1"), card(A, "2", tradable=False),
                                          card(A, "3", cls="999"), card(A, "4"))),
        SteamAccountInventorySnapshot(B, (card(B, "1"), card(B, "2"))),
    )
    return ПодтверждённыеСнимкиПрофилейSteam(("a", "b"), snapshots, (A, B), {A: "А", B: "Б"})


@pytest.fixture
def setup(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    rules = SteamSetProductRules({"version": 1, "products": {"set": [["100", "0"]]}}, ["set"])
    yield store, rules
    store.закрыть()


def test_preview_apply_scopes_owners_and_excludes_legacy_and_untradable(setup):
    store, rules = setup
    legacy = ({"held": {"status": "sending", "reservation": {"steamid64": A, "asset_ids": ["4"]}}},
              {}, [], {})
    plan = сверить_импорт_склада_steam(batch(), rules, store, legacy)
    assert (plan["всего"], plan["исключено"], plan["новых"]) == (6, 3, 3)
    assert store.свободные_единицы("set") == ()
    result = сверить_импорт_склада_steam(batch(), rules, store, legacy, ожидаемый_отпечаток=plan["отпечаток"])
    assert result["применено"]
    assert set(store.свободные_единицы("set")) == {
        f"steam-card:v1:{A}:1", f"steam-card:v1:{B}:1", f"steam-card:v1:{B}:2",
    }
    repeated = сверить_импорт_склада_steam(batch(), rules, store, legacy)
    assert (repeated["новых"], repeated["свободных"]) == (0, 3)
    with pytest.raises(SteamStockImportConflict):
        сверить_импорт_склада_steam(batch(), rules, store, legacy, ожидаемый_отпечаток=plan["отпечаток"])


def test_changed_plan_and_stale_snapshots_never_write(setup):
    store, rules = setup
    original = batch()
    plan = сверить_импорт_склада_steam(original, rules, store, ({}, {}, [], {}))
    changed = ({"held": {"status": "sending", "reservation": {"steamid64": B, "asset_ids": ["1"]}}},
               {}, [], {})
    with pytest.raises(SteamStockImportConflict):
        сверить_импорт_склада_steam(original, rules, store, changed, ожидаемый_отпечаток=plan["отпечаток"])
    with pytest.raises(ValueError):
        сверить_импорт_склада_steam(replace(original, получено_монотонно=time.monotonic() - 121),
                                   rules, store, ({}, {}, [], {}))
    assert store.свободные_единицы("set") == ()


def test_store_checks_exact_new_units_inside_transaction(setup):
    store, _ = setup
    units = {f"steam-card:v1:{A}:1": "set"}
    _, new = store.предпросмотреть_сверку_единиц(units)
    store.добавить_единицы("set", [f"steam-card:v1:{A}:1"])
    with pytest.raises(КонфликтРезервирования):
        store.сверить_единицы_товаров(units, применить=True, ожидаемые_новые=new)


def test_local_dashboard_import_uses_verified_readers_and_offline_lock(tmp_path, monkeypatch):
    import steam_asf
    from dashboard_local import создать_локальный_сервер
    from product_catalog import save_catalog
    from product_model import Product
    from runtime.process_guards import acquire_store_data_lock
    from services.steam_asf_inventory_adapter import parse_asf_inventory_response

    product = Product(product_id="set", category="Steam", name="Набор", source="manual",
                      source_product_id="set", purchase_price=Decimal("1"), sale_price=Decimal("2"),
                      currency="RUB", quantity=1, delivery_method="steam_trade", risk_level="low")
    save_catalog(tmp_path / "products.json", (product,))
    (tmp_path / "steam_set_rules.json").write_text(json.dumps({
        "version": 1, "products": {"set": [["20000000001", "0"]]},
    }), encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "main", "accounts": {"main": {"display_name": "Профиль", "steam_id": A, "asf_bot": "demo_asf_bot"}},
    }), encoding="utf-8")
    (tmp_path / "funpay_orders.json").write_text('{"orders":{}}', encoding="utf-8")
    (tmp_path / "vouchers.json").write_text('{"vouchers":{}}', encoding="utf-8")
    db = tmp_path / "trading_core.sqlite3"
    SQLiteТорговоеХранилище(db).закрыть()
    fixture = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
    page = parse_asf_inventory_response(json.loads(fixture.read_text(encoding="utf-8")), "demo_asf_bot")
    page["descriptions"][0]["tradable"] = True
    calls = []
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard",
                        lambda *args: calls.append("identity") or {
                            "состояние": "подтверждено", "подключено": True, "совпадает": True})
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda *_: calls.append("inventory") or page)
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def post(data, authorized=True):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/steam/stock-import",
                                         data=json.dumps(data).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as unauthorized:
            post({"действие": "preview"}, False)
        assert unauthorized.value.code == 401 and not calls

        _check_split_unauthorized_post(server, "Требуется токен доступа")
        assert not calls

        plan = post({"действие": "preview"})
        assert plan["новых"] == 1 and calls == ["identity", "inventory", "identity"]
        apply = {"действие": "apply", "отпечаток": plan["отпечаток"], "подтверждение": True}
        lock = acquire_store_data_lock(tmp_path)
        assert lock is not None
        with lock, pytest.raises(urllib.error.HTTPError) as busy:
            post(apply)
        assert busy.value.code == 423
        assert post(apply)["применено"]
        with SQLiteТорговоеХранилище(db, только_чтение=True, без_миграций=True) as store:
            assert store.свободные_единицы("set") == (f"steam-card:v1:{A}:10000000001",)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _check_split_unauthorized_post(server, expected):
    # Windows может сбросить ответ, если тело приходит отдельно от заголовков.
    body = json.dumps({"действие": "preview"}).encode()
    address = ("127.0.0.1", server.server_port)
    with socket.create_connection(address, timeout=5) as client:
        client.sendall((
            f"POST /api/steam/stock-import HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        ).encode("ascii"))
        assert not select.select([client], [], [], 0.2)[0]
        client.sendall(body)
        with http.client.HTTPResponse(client) as response:
            response.begin()
            assert response.status == 401
            assert response.read().decode() == expected


def test_isolated_workspace_rejects_split_stock_import_before_plugin_check(tmp_path, monkeypatch):
    from dashboard_local import создать_локальный_сервер
    from services.seller_workspace import SellerWorkspace, initialize_workspace

    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    calls = []
    monkeypatch.setattr(workspace, "require_plugin", lambda name: calls.append(name))
    try:
        server, _ = создать_локальный_сервер(root, порт=0, рабочий_профиль=workspace)
        with server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                _check_split_unauthorized_post(server, "Unauthorized")
                assert not calls
            finally:
                server.shutdown()
                thread.join(timeout=3)
    finally:
        workspace.close()
