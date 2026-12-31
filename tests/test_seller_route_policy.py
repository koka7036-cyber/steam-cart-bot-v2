"""Рабочая панель не обращается к старым источникам в обход модулей."""
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from dashboard_local import создать_локальный_сервер
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_legacy_marketplace_reads_are_unavailable_before_credentials(tmp_path, monkeypatch):
    (tmp_path / "var").mkdir()
    workspace = SellerWorkspace(tmp_path, isolated=False)
    monkeypatch.setattr(workspace, "secret", lambda *_: pytest.fail("Ключ не должен читаться"))
    try:
        with pytest.raises(ValueError):
            workspace.check("funpay")
        with pytest.raises(ValueError):
            workspace.market_read("funpay_listing", "123")
    finally:
        workspace.close()


def test_legacy_http_and_disabled_steam_do_not_call_providers(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    token = "synthetic-route-policy-token-1234567890"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    workspace.plugins().set_enabled("steam", False, True)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for path in ("/api/funpay/inbox/chats", "/api/funpay/sales-history",
                     "/api/playerok/inbox/chats", "/api/playerok/sales-history", "/api/steam/asf-status"):
            req = Request(f"http://127.0.0.1:{server.server_port}" + path,
                          headers={"Authorization": "Bearer " + token})
            with pytest.raises(HTTPError) as error:
                urlopen(req, timeout=5)
            assert error.value.code == 503
        import json
        for flag in ("read_funpay", "read_playerok", "read_steam"):
            req = Request(f"http://127.0.0.1:{server.server_port}/api/listings/preview",
                          data=json.dumps({"items": [], flag: True}).encode(),
                          headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            with pytest.raises(HTTPError) as error:
                urlopen(req, timeout=5)
            assert error.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()


def test_unauthorized_requests_do_not_initialize_plugins(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    monkeypatch.setattr(workspace, "require_plugin", lambda *_: pytest.fail("Модуль не должен запускаться"))
    server, _ = создать_локальный_сервер(root, порт=0, токен="synthetic-test-token-1234567890-abcdef",
                                         каталог_проекта=root, рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for path in ("/api/steam/asf-status", "/api/funpay/inbox/chats"):
            with pytest.raises(HTTPError) as error:
                urlopen(f"http://127.0.0.1:{server.server_port}" + path, timeout=5)
            assert error.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()


def test_disabled_funpay_cannot_validate_replacement_session(tmp_path, monkeypatch):
    workspace = SellerWorkspace(tmp_path, isolated=False)
    monkeypatch.setattr(workspace, "require_plugin", lambda *_: (_ for _ in ()).throw(ValueError("Выключен")))
    try:
        with pytest.raises(ValueError, match="Выключен"):
            workspace.replace_funpay_session("synthetic-session", True)
    finally:
        workspace.close()
