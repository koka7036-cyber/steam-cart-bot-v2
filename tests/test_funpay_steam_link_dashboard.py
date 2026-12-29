from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import threading

import pytest

from product_model import Product
from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.funpay_steam_link_dashboard import (
    FunPaySteamLinkConflict, применить_связь_funpay_steam, подготовить_связь_funpay_steam,
    прочитать_журнал_связи_funpay, сохранить_связь_funpay,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules

OWNER, NUMBER = "76561198000000001", "TEST1234"


@pytest.fixture
def setup(tmp_path):
    product = Product(product_id="set", category="Steam", name="Набор", source="manual",
                      source_product_id="set", purchase_price=Decimal("1"), sale_price=Decimal("2"),
                      currency="RUB", quantity=1, delivery_method="steam_trade",
                      risk_level="low", funpay_lot_id="123", funpay_sets_per_item=1, catalog_active=True)
    rules = SteamSetProductRules({"version": 1, "products": {"set": [["100", "0"]]}}, ["set"])
    card = SteamInventoryCard(f"steam-card:v1:{OWNER}:1", "1", "Игра", "Карта", "100", "0", True)
    batch = ПодтверждённыеСнимкиПрофилейSteam(("main",), (SteamAccountInventorySnapshot(OWNER, (card,)),),
                                               (OWNER,), {OWNER: "Профиль"})
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("set", [card.unit_id])
    ledger = {"orders": {f"fp-order-{NUMBER}": {
        "key": f"fp-order-{NUMBER}", "funpay_order_number": NUMBER, "status": "reserved",
        "quantity": 1, "sets_per_item": 1, "sets_total": 1,
        "reservation": {"steamid64": OWNER, "asset_ids": ["1"]},
    }}}
    inputs = dict(number=NUMBER, proof=РезультатПроверкиFunPay(
        ПодтверждённаяПокупка("FunPay", NUMBER, "123", 1, True), None),
        catalog=(product,), rules=rules, snapshots=batch, store=store, legacy=({}, (), {}))
    yield inputs, ledger
    store.закрыть()


def test_preview_link_retry_and_recover_failed_ledger_write(setup):
    inputs, ledger = setup
    plan, _ = подготовить_связь_funpay_steam(ledger=ledger, **inputs)
    assert not plan["связано"] and inputs["store"].получить_резерв_заказа("FunPay", NUMBER) is None
    lock = threading.RLock()
    def fail(_):
        raise OSError("сбой записи")
    with pytest.raises(OSError):
        применить_связь_funpay_steam(ожидаемый_отпечаток=plan["отпечаток"], load_ledger=lambda: deepcopy(ledger),
                                    save_ledger=fail, ledger_lock=lock, **inputs)
    reserve = inputs["store"].получить_резерв_заказа("FunPay", NUMBER)
    assert reserve is not None
    retry, _ = подготовить_связь_funpay_steam(ledger=ledger, **inputs)
    def save(data):
        ledger.clear()
        ledger.update(data)
    result = применить_связь_funpay_steam(ожидаемый_отпечаток=retry["отпечаток"],
                                          load_ledger=lambda: deepcopy(ledger), save_ledger=save,
                                          ledger_lock=lock, **inputs)
    assert result["связано"]
    assert ledger["orders"][f"fp-order-{NUMBER}"]["core_reservation_id"] == reserve.идентификатор
    assert подготовить_связь_funpay_steam(ledger=ledger, **inputs)[0]["связано"]


@pytest.mark.parametrize("change", ["proof", "lot", "quantity", "status", "tradable", "duplicate"])
def test_unconfirmed_inputs_never_reserve(setup, change):
    inputs, ledger = setup
    inputs = dict(inputs)
    row = ledger["orders"][f"fp-order-{NUMBER}"]
    if change == "proof":
        inputs["proof"] = РезультатПроверкиFunPay(None, "payment_unconfirmed")
    elif change == "lot":
        inputs["proof"] = РезультатПроверкиFunPay(ПодтверждённаяПокупка("FunPay", NUMBER, "999", 1, True), None)
    elif change == "quantity":
        row["sets_total"] = 2
    elif change == "status":
        row["status"] = "sending"
    elif change == "tradable":
        batch = inputs["snapshots"]
        snap = batch.снимки[0]
        inputs["snapshots"] = replace(batch, снимки=(replace(snap, cards=(replace(snap.cards[0], tradable=False),)),))
    else:
        inputs["catalog"] = inputs["catalog"] * 2
    with pytest.raises(ValueError):
        подготовить_связь_funpay_steam(ledger=ledger, **inputs)
    assert inputs["store"].получить_резерв_заказа("FunPay", NUMBER) is None


def test_atomic_ledger_replacement_rejects_changed_file(tmp_path):
    path = tmp_path / "orders.json"
    path.write_text('{"orders":{}}', encoding="utf-8")
    ledger, signature = прочитать_журнал_связи_funpay(path)
    path.write_text('{"orders":{},"changed":true}', encoding="utf-8")
    with pytest.raises(FunPaySteamLinkConflict):
        сохранить_связь_funpay(path, ledger, signature)
    assert "changed" in path.read_text(encoding="utf-8")


def test_voucher_hold_prevents_link_even_when_core_reports_free(setup):
    inputs, ledger = setup
    inputs = {**inputs, "legacy": ({"voucher": {
        "delivery_state": "uncertain", "steamid64": OWNER, "reserved_asset_ids": ["1"],
    }}, (), {})}
    with pytest.raises(FunPaySteamLinkConflict):
        подготовить_связь_funpay_steam(ledger=ledger, **inputs)
    assert inputs["store"].получить_резерв_заказа("FunPay", NUMBER) is None


def test_local_dashboard_links_only_after_authenticated_preview_and_offline_lock(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    import urllib.error
    import urllib.request

    import steam_asf
    from dashboard_local import создать_локальный_сервер
    from product_catalog import save_catalog
    from runtime.process_guards import acquire_store_data_lock
    from services.steam_asf_inventory_adapter import parse_asf_inventory_response
    import services.funpay_order_reader as reader

    (tmp_path / "bot.py").touch()
    (tmp_path / "var").mkdir()
    product = Product(product_id="set", category="Steam", name="Набор", source="manual",
                      source_product_id="set", purchase_price=Decimal("1"), sale_price=Decimal("2"),
                      currency="RUB", quantity=1, delivery_method="steam_trade",
                      risk_level="low", funpay_lot_id="123", funpay_sets_per_item=1, catalog_active=True)
    save_catalog(tmp_path / "products.json", (product,))
    (tmp_path / "steam_set_rules.json").write_text(json.dumps({
        "version": 1, "products": {"set": [["20000000001", "0"]]},
    }), encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "main", "accounts": {"main": {"display_name": "Профиль", "steam_id": OWNER, "asf_bot": "demo_asf_bot"}},
    }), encoding="utf-8")
    (tmp_path / "funpay_config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "vouchers.json").write_text('{"vouchers":{}}', encoding="utf-8")
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps({"orders": {f"fp-order-{NUMBER}": {
        "key": f"fp-order-{NUMBER}", "funpay_order_number": NUMBER, "status": "reserved",
        "quantity": 1, "sets_per_item": 1, "sets_total": 1,
        "reservation": {"steamid64": OWNER, "asset_ids": ["10000000001"]},
    }}}), encoding="utf-8")
    db = tmp_path / "trading_core.sqlite3"
    with SQLiteТорговоеХранилище(db) as store:
        store.добавить_единицы("set", [f"steam-card:v1:{OWNER}:10000000001"])
    fixture = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
    page = parse_asf_inventory_response(json.loads(fixture.read_text(encoding="utf-8")), "demo_asf_bot")
    page["descriptions"][0]["tradable"] = True
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard", lambda *_, **kw: {
        "состояние": "подтверждено", "подключено": True, "совпадает": True})
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda *_, **kw: page)
    proof = РезультатПроверкиFunPay(ПодтверждённаяПокупка("FunPay", NUMBER, "123", 1, True), None)
    monkeypatch.setattr(reader, "поставщик_цифровой_проверки_funpay", lambda *a, **k: lambda _: proof)
    server, token = создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def post(data, authorized=True):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/funpay/steam-reservation-link",
                                         data=json.dumps(data).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as unauthorized:
            post({"номер": NUMBER, "действие": "preview"}, False)
        assert unauthorized.value.code == 401
        plan = post({"номер": NUMBER, "действие": "preview"})
        with SQLiteТорговоеХранилище(db, только_чтение=True, без_миграций=True) as store:
            assert store.получить_резерв_заказа("FunPay", NUMBER) is None
        request = {"номер": NUMBER, "действие": "apply", "отпечаток": plan["отпечаток"], "подтверждение": True}
        lock = acquire_store_data_lock(tmp_path)
        assert lock is not None
        with lock, pytest.raises(urllib.error.HTTPError) as busy:
            post(request)
        assert busy.value.code == 423
        assert post(request)["связано"]
        assert json.loads(ledger_path.read_text(encoding="utf-8"))["orders"][f"fp-order-{NUMBER}"]["core_reservation_id"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
