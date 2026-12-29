from concurrent.futures import ThreadPoolExecutor
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from services.shop_sandbox_scenarios import выполнить_сценарии_магазина


def test_scenarios_are_isolated_and_repeatable(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def deny_network(*args, **kwargs):
        raise AssertionError("Сеть запрещена в тестовом магазине")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: выполнить_сценарии_магазина(), range(2)))
    assert results[0] == results[1] and len(results[0]) == 20
    assert any("Цифровые пакеты FunPay и Playerok" in step for step in results[0])
    assert any("Очереди FunPay и Playerok" in step for step in results[0])
    assert any("Возвраты FunPay освобождают" in step for step in results[0])
    assert any("конфликт склада с FunPay" in step for step in results[0])
    assert any("Неопределённая выдача" in step for step in results[0])
    assert any("Steam · предложение и таймаут" in step for step in results[0])
    assert any("Steam-резерв пяти наборов восстановлен" in step for step in results[0])
    assert list(tmp_path.iterdir()) == []


def test_scenario_failure_is_not_reported_as_success(monkeypatch):
    import services.shop_sandbox_scenarios as scenarios

    def broken_supplier(_provider):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(scenarios, "получить_каталог_безопасно", broken_supplier)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        scenarios.выполнить_сценарии_магазина()


@pytest.mark.parametrize("demo", [True, False])
def test_scenario_route_requires_auth_and_demo(tmp_path, demo):
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-shop-scenario-token-00000001")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/demo/shop-scenarios"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=5)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        if demo:
            with urllib.request.urlopen(request, timeout=5) as response:
                report = json.load(response)
                assert report["количество"] == len(report["шаги"]) == 20
                assert any("Таймаут цифровой выдачи" in step for step in report["шаги"])
        else:
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=5)
            assert error.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

def test_restored_delivery_is_reconciled_without_resending(monkeypatch):
    from services.manual_delivery_reconciliation import АдминистративнаяСверкаВыдачи
    from services.shop_sandbox_scenarios import _проверить_восстановление_и_сверку
    from services.sqlite_trading_store import КонфликтРезервирования

    original = АдминистративнаяСверкаВыдачи.сверить
    outcomes = []

    def observe(self, **kwargs):
        try:
            result = original(self, **kwargs)
        except КонфликтРезервирования:
            outcomes.append("conflict")
            raise
        outcomes.append(result)
        return result

    monkeypatch.setattr(АдминистративнаяСверкаВыдачи, "сверить", observe)
    _проверить_восстановление_и_сверку()
    assert outcomes == ["conflict", True, False]

def test_attestation_scenario_detects_broken_source(monkeypatch):
    from services.funpay_reviewed_bindings import FunPayReviewedBindings
    from services.shop_sandbox_scenarios import _проверить_аттестации_funpay

    monkeypatch.setattr(FunPayReviewedBindings, "lookup", lambda *args: None)
    with pytest.raises(RuntimeError, match="Аттестованный заказ не зарезервирован"):
        _проверить_аттестации_funpay()


def test_playerok_scenario_detects_unconfirmed_sdk(monkeypatch):
    from services.playerok_deal_reader import PlayerokDealReader
    from services.shop_sandbox_scenarios import _проверить_повтор_playerok_и_общий_склад

    def reject_owner(self, *args, **kwargs):
        raise ValueError("Владелец не подтверждён")

    monkeypatch.setattr(PlayerokDealReader, "сверить", reject_owner)
    with pytest.raises(RuntimeError, match="Сделка Playerok не сверена"):
        _проверить_повтор_playerok_и_общий_склад()


def test_playerok_scenario_detects_unconfirmed_refund(monkeypatch):
    from services.playerok_deal_reader import PlayerokDealReader
    from services.shop_sandbox_scenarios import _проверить_повтор_playerok_и_общий_склад

    original = PlayerokDealReader.сверить_возврат

    def reject_confirmed(*args, **kwargs):
        original(*args, **kwargs)
        return False

    monkeypatch.setattr(PlayerokDealReader, "сверить_возврат", reject_confirmed)
    with pytest.raises(RuntimeError, match="Подтверждённый возврат Playerok не обработан"):
        _проверить_повтор_playerok_и_общий_склад()


@pytest.mark.parametrize("source", ["FunPay", "Playerok"])
def test_sandbox_detects_failed_refund_retry(monkeypatch, source):
    from services.shop_sandbox_scenarios import _проверить_возвраты_funpay, _проверить_повтор_playerok_и_общий_склад
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    original = SQLiteТорговоеХранилище.повторить_сверку_возврата

    def reject(self, platform, receipt):
        return False if platform == source else original(self, platform, receipt)

    monkeypatch.setattr(SQLiteТорговоеХранилище, "повторить_сверку_возврата", reject)
    scenario = _проверить_возвраты_funpay if source == "FunPay" else _проверить_повтор_playerok_и_общий_склад
    with pytest.raises(RuntimeError, match="Повтор возврата не поставлен"):
        scenario()


def test_steam_scenario_detects_broken_transport(monkeypatch):
    from services.shop_sandbox_scenarios import _проверить_профильный_steam_в_песочнице
    from services.steam_profile_trade_transport import SteamProfileTradeTransport

    def broken(*args, **kwargs):
        raise TimeoutError("synthetic")

    monkeypatch.setattr(SteamProfileTradeTransport, "send_offer_form_for_account", broken)
    with pytest.raises(RuntimeError, match="Предложение Steam не создано"):
        _проверить_профильный_steam_в_песочнице()


@pytest.mark.parametrize("snapshot", ["missing", "changed"])
def test_sandbox_payment_requires_matching_current_market_order(snapshot):
    from dataclasses import replace
    from services.local_shop_sandbox import ЛокальнаяВыдача, ЛокальнаяПлощадка, ЛокальныйМагазин
    from services.shop_sandbox_scenarios import _event
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    event = _event("FunPay", "late-payment")
    market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
    market.добавить(event, обновить_снимок=False)
    if snapshot == "changed":
        market.запомнить_заказ(replace(event.заказ, количество=2))
    with SQLiteТорговоеХранилище(":memory:") as store:
        store.добавить_единицы("demo-product", ["one", "two"])
        shop = ЛокальныйМагазин(store, market, delivery, namespace="FunPay")
        assert shop.обработать_следующее() == "требуется_проверка"
        assert delivery.вызовы == 0
        assert store.свободные_единицы("demo-product") == ("one", "two")
