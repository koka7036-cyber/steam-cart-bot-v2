import json
from http.client import HTTPConnection
from pathlib import Path
import threading

import pytest

from services.seller_workspace import SellerWorkspace, initialize_workspace


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    for key in ("TG_TOKEN", "FUNPAY_GOLDEN_KEY", "PLAYEROK_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("services.seller_workspace.read_connection_secret", lambda _: "")
    return SellerWorkspace(initialize_workspace(tmp_path / "store"))


def test_new_profile_persists_settings_and_reopens(workspace):
    assert workspace.settings()["configured"] is False
    workspace.save_settings("Магазин", "EUR")
    reopened = SellerWorkspace(initialize_workspace(workspace.root))
    assert reopened.settings() == {"name": "Магазин", "currency": "EUR", "configured": True}
    assert (workspace.root / "trading_core.sqlite3").is_file()
    with pytest.raises(ValueError):
        workspace.save_settings("", "RUB")
    assert reopened.settings()["name"] == "Магазин"


def test_existing_directory_and_missing_database_are_never_rebuilt(tmp_path, workspace):
    other = tmp_path / "other"
    other.mkdir()
    sentinel = other / "data.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError):
        initialize_workspace(other)
    assert sentinel.read_text(encoding="utf-8") == "keep"
    (workspace.root / "trading_core.sqlite3").rename(workspace.root / "test-away.sqlite3")
    with pytest.raises(ValueError, match="отсутствует"):
        initialize_workspace(workspace.root)
    assert not (workspace.root / "trading_core.sqlite3").exists()


def test_credentials_never_returned_or_replaced(workspace, monkeypatch):
    monkeypatch.setenv("PLAYEROK_API_KEY", "synthetic-key")
    assert "synthetic-key" not in json.dumps(workspace.status(), ensure_ascii=False)
    with pytest.raises(ValueError, match="уже настроено"):
        workspace.create_secret("playerok", "another-key")
    with pytest.raises(ValueError):
        workspace.create_secret("telegram", "invalid")


def test_connection_checks_require_explicit_request_and_sanitize_errors(workspace, monkeypatch):
    monkeypatch.setenv("TG_TOKEN", "123456:" + "A" * 35)
    calls = []
    class Response:
        status_code = 429
        content = b""
        headers = {"Retry-After": "30"}
    monkeypatch.setattr("requests.get", lambda *a, **k: calls.append((a, k)) or Response())
    workspace.status()
    assert not calls
    with pytest.raises(ValueError) as error:
        workspace.check("telegram")
    assert "AAAA" not in str(error.value)
    assert "лимит" in str(error.value)
    with pytest.raises(ValueError, match="лимит"):
        workspace.check("telegram")
    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False
    assert workspace.status()["services"][0]["state"] == "Доступ не подтверждён"


def test_scenario_runs_on_separate_memory_store(workspace):
    before = (workspace.root / "trading_core.sqlite3").read_bytes()
    result = workspace.scenario()
    assert result["mode"] == "isolated_memory" and len(result["steps"]) >= 10
    assert (workspace.root / "trading_core.sqlite3").read_bytes() == before


def test_selected_playerok_listing_reads_only_with_configured_key(workspace, monkeypatch):
    calls = []
    monkeypatch.setattr(workspace, "secret", lambda service: "synthetic-key" if service == "playerok" else "")
    monkeypatch.setattr("services.seller_marketplace_reads.read_playerok_listing",
                        lambda key, identity: calls.append((key, identity)) or {"id": identity, "name": "Товар"})
    assert workspace.market_read("playerok_listing", "item_1")["id"] == "item_1"
    assert calls == [("synthetic-key", "item_1")]
    with pytest.raises(ValueError):
        workspace.market_read("playerok_listing", "../invalid")
    isolated = SellerWorkspace(initialize_workspace(workspace.root.parent / "isolated", isolated=True), isolated=True)
    try:
        with pytest.raises(ValueError):
            isolated.market_read("playerok_listing", "item_1")
    finally:
        isolated.close()


def test_telegram_admin_only_reads_local_profile(workspace):
    from services.seller_telegram_admin import admin_reply
    def update(sender, chat_type="private", text="/stock"):
        return {"message": {"chat": {"id": sender, "type": chat_type},
                            "from": {"id": sender, "is_bot": False}, "text": text}}
    assert admin_reply(workspace.root, 123, update(456)) is None
    assert admin_reply(workspace.root, 123, update(123, "group")) is None
    assert "Свободно · 0" in admin_reply(workspace.root, 123, update(123))
    assert "Каталог" in admin_reply(workspace.root, 123, update(123, text="/catalog"))
    assert admin_reply(workspace.root, 123, update(123, text="/deliver")) is None
    workspace.save_settings("Магазин", "RUB", 123)
    assert SellerWorkspace(workspace.root).settings()["admin_id"] == 123


def test_vault_provision_only_once_and_never_in_isolated_profile(workspace, monkeypatch):
    calls = []
    monkeypatch.setattr("services.supplier_delivery_vault.добавить_новый_windows_ключ",
                        lambda key_id, value: calls.append(key_id))
    isolated = SellerWorkspace(workspace.root, isolated=True)
    with pytest.raises(ValueError):
        isolated.provision_vault()
    assert not calls
    workspace.provision_vault()
    assert len(calls) == 1 and workspace.vault_environment() is not None
    with pytest.raises(ValueError):
        workspace.provision_vault()
    assert len(calls) == 1


def test_workspace_http_auth_origin_and_persistence(workspace):
    from dashboard_local import создать_локальный_сервер
    server, token = создать_локальный_сервер(workspace.root, порт=0, каталог_проекта=workspace.root,
                                            рабочий_профиль=workspace)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host = f"127.0.0.1:{server.server_port}"
    def request(method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=15)
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()
    try:
        assert request("GET", "/api/workspace")[0] == 401
        status, page = request("GET", "/")
        assert status == 200 and "Начало работы" in page.decode()
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        body = json.dumps({"action": "settings", "name": "Проверка", "currency": "RUB"})
        assert request("POST", "/api/workspace", body, headers)[0] == 400
        headers["Origin"] = "http://" + host
        status, catalog = request("GET", "/api/catalog?limit=50&offset=0", headers=headers)
        assert status == 200 and json.loads(catalog)["всего"] == 0
        assert request("POST", "/api/workspace", body, headers)[0] == 200
        assert workspace.settings()["name"] == "Проверка"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_marketplace_reads_are_explicit_and_never_available_in_sandbox(workspace, monkeypatch):
    from services.seller_marketplace_reads import read_playerok_orders, read_funpay_listing
    from types import SimpleNamespace as NS
    calls = []

    class Client:
        def __init__(self, key):
            assert key == "synthetic"

        async def get_deal_summaries(self, *, count, direction):
            assert count == 10 and direction.name == "OUT"
            return NS(deals=[NS(id="d1", item=None, has_problem=False, status=NS(name="PAID"),
                                playerok_quantity={"значение": 5, "единица": "набор"})],
                      page_info=NS(has_next_page=False))

        async def close(self):
            calls.append("closed")

    result = read_playerok_orders("synthetic", factory=Client, direction=NS(name="OUT"))
    assert result["rows"][0]["status"] == "Оплачен"
    assert result["rows"][0]["quantity"]["значение"] == 5 and calls == ["closed"]
    monkeypatch.setenv("PLAYEROK_API_KEY", "synthetic")
    monkeypatch.setattr("services.seller_marketplace_reads.read_playerok_orders", lambda key: result)
    assert workspace.market_read("playerok_orders") == result
    with pytest.raises(ValueError):
        SellerWorkspace(workspace.root, isolated=True).market_read("playerok_orders")
    with pytest.raises(ValueError):
        workspace.market_read("playerok_messages", "../bad")
    monkeypatch.setattr("services.funpay_listing_reader.читать_лоты_funpay",
                        lambda *a, **k: NS(listings=({"id": "123", "title": "Лот", "category": "1",
                            "price": None, "currency": None, "quantity": None},)))
    assert read_funpay_listing(workspace.root, "123")["quantity"] is None
