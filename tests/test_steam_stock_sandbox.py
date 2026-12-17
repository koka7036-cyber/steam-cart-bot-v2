from concurrent.futures import ThreadPoolExecutor
import json
import socket
import urllib.error
import urllib.request
import threading

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from services.sqlite_trading_store import SQLiteТорговоеХранилище, ОшибкаТорговогоХранилища
from services.steam_stock_sandbox import выполнить_сценарий_склада_steam


def test_sandbox_runs_in_memory_without_network_or_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    def deny_network(*_args, **_kwargs):
        raise AssertionError("Сеть запрещена в сценарии")
    monkeypatch.setattr(socket, "create_connection", deny_network)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: выполнить_сценарий_склада_steam(), range(2)))
    assert results[0] == results[1] and len(results[0]) == 4
    assert "повтор заблокирован" in results[0][-1]
    assert list(tmp_path.iterdir()) == []


def test_memory_store_is_scoped_and_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with SQLiteТорговоеХранилище(":memory:") as first, SQLiteТорговоеХранилище(":memory:") as second:
        first.добавить_единицы("product", ("unit",))
        assert second.свободные_единицы("product") == ()
    with pytest.raises(ОшибкаТорговогоХранилища):
        first.свободные_единицы("product")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("demo", [True, False])
def test_scenario_endpoint_is_authenticated_and_demo_only(tmp_path, demo):
    if demo:
        server = создать_демо_сервер(порт=0)
        token = _ДЕМО_ТОКЕН
    else:
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-sandbox-test-token-00000001")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/demo/steam-stock-scenario"
    try:
        with pytest.raises(urllib.error.HTTPError) as unauth:
            urllib.request.urlopen(url, timeout=5)
        assert unauth.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        if demo:
            with urllib.request.urlopen(request, timeout=5) as response:
                assert len(json.load(response)["шаги"]) == 4
            request = urllib.request.Request(url + "?source=other", headers={"Authorization": f"Bearer {token}"})
        with pytest.raises(urllib.error.HTTPError) as unavailable:
            urllib.request.urlopen(request, timeout=5)
        assert unavailable.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_synthetic_route_preview_picks_complete_profile_without_reserving(tmp_path, monkeypatch):
    from services.steam_stock_sandbox import предпросмотреть_маршрут_склада_steam

    monkeypatch.chdir(tmp_path)

    def deny_network(*_args, **_kwargs):
        raise AssertionError("Сеть запрещена в предпросмотре маршрута")
    monkeypatch.setattr(socket, "create_connection", deny_network)
    result = предпросмотреть_маршрут_склада_steam()

    assert result == {
        "профиль": "Демо-профиль №2",
        "необходимо": 5,
        "подобрано": 5,
        "резерв_создан": False,
        "внешние_запросы": 0,
    }
    assert list(tmp_path.iterdir()) == []
