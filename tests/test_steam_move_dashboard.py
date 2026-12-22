"""Предпросмотр перемещения через локальную панель с двумя тестовыми клиентами ASF."""
import json
import threading
import urllib.error
import urllib.request
from decimal import Decimal
from unittest.mock import Mock, call

import pytest

from dashboard_local import создать_локальный_сервер
from product_catalog import save_catalog
from product_model import Product
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asf_inventory_adapter import parse_asf_inventory_response
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.trading_core import Заказ, СостояниеЗаказа


SOURCE = "76561198000000001"
TARGET = "76561198000000002"
PRODUCT = "LOCAL-STEAM-SET"
ASSETS = ("10000000001", "10000000002")
CONFIRMED = {"состояние": "подтверждено", "подключено": True, "совпадает": True}
DENIED = {"состояние": "не_совпадает", "подключено": True, "совпадает": False}


def _inventory():
    assets = []
    descriptions = []
    for asset, kind in zip(ASSETS, ("101", "202")):
        assets.append({"appid": 753, "contextid": "6", "assetid": asset, "classid": kind, "instanceid": "0"})
        descriptions.append({
            "classid": kind, "instanceid": "0", "name": "Карта " + kind, "tradable": True,
            "tags": [{"internal_name": "item_class_2"}, {"internal_name": "cardborder_0"},
                     {"category": "Game", "localized_tag_name": "Тестовая игра"}],
        })
    return parse_asf_inventory_response({
        "Success": True, "Result": {"FirstBot": {"Assets": assets, "Descriptions": descriptions}},
    }, "FirstBot")


@pytest.fixture
def move_shop(tmp_path, monkeypatch):
    import steam_asf

    clients = {
        "FirstBot": Mock(spec_set=["check_steam_id_binding", "get_inventory"]),
        "SecondBot": Mock(spec_set=["check_steam_id_binding"]),
    }
    for client in clients.values():
        client.check_steam_id_binding.return_value = CONFIRMED
    clients["FirstBot"].get_inventory.return_value = _inventory()
    factory = Mock(side_effect=clients.__getitem__)
    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf_для_бота", factory)

    save_catalog(tmp_path / "products.json", (Product(
        product_id=PRODUCT, category="Steam", name="Тестовый набор", source="manual",
        source_product_id=PRODUCT, purchase_price=Decimal("4"), sale_price=Decimal("10"),
        currency="RUB", quantity=2, delivery_method="manual", risk_level="low",
    ),))
    for name, data in {
        "steam_accounts.json": {"active": "second", "accounts": {
            "first": {"display_name": "Первый", "steam_id": SOURCE, "asf_bot": "FirstBot"},
            "second": {"display_name": "Второй", "steam_id": TARGET, "asf_bot": "SecondBot"},
        }},
        "steam_set_rules.json": {"version": 1, "products": {PRODUCT: [["101", "0"], ["202", "0"]]}},
        "funpay_orders.json": {"orders": {}},
        "vouchers.json": {"admin_id": None, "vouchers": {}},
    }.items():
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    db = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(db)
    store.добавить_единицы(PRODUCT, tuple(сформировать_идентификатор_единицы(SOURCE, n) for n in ASSETS))
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-move-preview-test-only-00001")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        accounts = urllib.request.Request(origin + "/api/steam/accounts", headers=headers)
        with opener.open(accounts, timeout=3) as response:
            versions = {p["имя"]: p["версия_привязки"] for p in json.load(response)["аккаунты"]}
        factory.assert_not_called()

        def post(status=200, *, auth=True, match=True, **fields):
            body = {"профиль": "first", "получатель": "second", "версия_получателя": versions["second"], **fields}
            request_headers = headers.copy()
            if not auth:
                del request_headers["Authorization"]
            if match:
                request_headers["If-Match"] = '"' + versions["first"] + '"'
            request = urllib.request.Request(origin + "/api/steam/move-preview", headers=request_headers,
                                             data=json.dumps(body).encode())
            before = db.read_bytes()
            try:
                response = opener.open(request, timeout=3)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                assert response.status == status
                raw = response.read().decode()
                assert all(secret not in raw for secret in (*ASSETS, SOURCE, TARGET, "private-", "steam-card:"))
                assert db.read_bytes() == before
                if status != 200:
                    return
                assert response.headers["Cache-Control"] == "no-store"
                payload = json.loads(raw)
                assert payload == {**body, "режим": "local_read_only", "версия_привязки": versions["first"],
                                   "итог": payload["итог"]}
                assert all(type(count) is int for count in payload["итог"].values())
                return payload["итог"]

        yield post, clients, factory, store
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_preview_rechecks_both_identities_and_reads_reservation_after_loading_profiles(move_shop, tmp_path):
    post, clients, factory, store = move_shop
    config = {path: path.read_bytes() for path in tmp_path.glob("*.json")}
    expected = {"всего": 2, "кандидаты": 2, "резерв": 0, "проверка": 0, "ограничение": 0,
                "нет_метки": 0, "не_учтены": 0, "исключены": 0}
    assert post() == expected
    assert factory.call_count == 2
    factory.assert_has_calls([call("FirstBot"), call("SecondBot")], any_order=True)
    assert clients["FirstBot"].mock_calls == [
        call.check_steam_id_binding("FirstBot", SOURCE), call.get_inventory("FirstBot"),
        call.check_steam_id_binding("FirstBot", SOURCE),
    ]
    assert clients["SecondBot"].mock_calls == [call.check_steam_id_binding("SecondBot", TARGET)] * 2
    order = Заказ("Тест", "private-order", PRODUCT, 1, СостояниеЗаказа.ОПЛАЧЕН, "private-event")
    store.зарезервировать_точные_единицы(
        order, "private-hold", (сформировать_идентификатор_единицы(SOURCE, ASSETS[0]),),
    )
    assert post() == dict(expected, кандидаты=1, резерв=1)
    assert {path: path.read_bytes() for path in tmp_path.glob("*.json")} == config


def test_preview_requires_access_distinct_profiles_and_both_versions_before_asf(move_shop):
    post, _, factory, _ = move_shop
    post(401, auth=False)
    post(400, получатель="first")
    post(400, asset_id="private-override")
    post(412, match=False)
    post(412, версия_получателя="0" * 64)
    factory.assert_not_called()


@pytest.mark.parametrize("bot", ["FirstBot", "SecondBot"])
@pytest.mark.parametrize("after", [False, True])
def test_preview_rejects_identity_change_on_either_side(move_shop, bot, after):
    post, clients, _, _ = move_shop
    clients[bot].check_steam_id_binding.side_effect = [CONFIRMED, DENIED] if after else [DENIED]
    post(409)
    assert clients["FirstBot"].get_inventory.call_count == int(after)


@pytest.mark.parametrize("timeout", [False, True])
def test_preview_discards_stale_receiver_even_when_inventory_times_out(move_shop, tmp_path, timeout):
    post, clients, _, _ = move_shop
    config = tmp_path / "steam_accounts.json"

    def switch_receiver(_bot):
        config.write_text(config.read_text(encoding="utf-8").replace("SecondBot", "OtherBot"), encoding="utf-8")
        if timeout:
            raise TimeoutError("private-timeout")
        return _inventory()

    clients["FirstBot"].get_inventory.side_effect = switch_receiver
    post(412)
    post(412)
    clients["FirstBot"].get_inventory.assert_called_once_with("FirstBot")


@pytest.mark.parametrize("ledger", ["funpay_orders.json", "vouchers.json"])
def test_preview_missing_ledger_never_means_empty(move_shop, tmp_path, ledger):
    post, _, _, _ = move_shop
    path = tmp_path / ledger
    path.rename(path.with_suffix(".offline"))
    post(503)
    assert not path.exists()


@pytest.mark.parametrize("filename", ["products.json", "steam_set_rules.json"])
def test_preview_rejects_replaced_catalog_or_rules_during_inventory(move_shop, tmp_path, filename):
    post, clients, _, _ = move_shop
    path = tmp_path / filename

    def replace_rules(_bot):
        path.write_bytes(path.read_bytes() + b"\n")
        return _inventory()

    clients["FirstBot"].get_inventory.side_effect = replace_rules
    post(503)


def test_preview_rejects_incomplete_inventory_without_using_recipient_inventory(move_shop):
    post, clients, _, _ = move_shop
    clients["FirstBot"].get_inventory.return_value = dict(_inventory(), more_items=True)
    post(503)
    clients["FirstBot"].get_inventory.assert_called_once_with("FirstBot")


def test_preview_allowlist_rejects_unexpected_or_contradictory_counts():
    from web_dashboard import _итог_предпросмотра_steam

    valid = {"всего": 1, "кандидаты": 1, "резерв": 0, "проверка": 0, "ограничение": 0,
             "нет_метки": 0, "не_учтены": 0, "исключены": 0}
    for bad in (dict(valid, резерв=1), dict(valid, кандидаты=True), dict(valid, asset_id="hidden"),
                dict(valid, всего=0, резерв=-1), {}, None):
        with pytest.raises(ValueError):
            _итог_предпросмотра_steam(bad)
