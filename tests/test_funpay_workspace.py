"""Подключение официального FunPay через рабочий профиль, без сети."""
import json

import pytest

from funpay_official_api import FunPayReadError
from services.seller_workspace import SellerWorkspace, initialize_workspace


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("services.seller_workspace.read_connection_secret", lambda service: "")
    ws = SellerWorkspace(initialize_workspace(tmp_path / "profile"))
    monkeypatch.setattr(ws, "secret", lambda service: "synthetic-session" if service == "funpay_official" else "")
    return ws


def test_official_account_catalog_and_order_use_separate_connection(workspace, monkeypatch):
    calls = []

    class Client:
        def __init__(self, key):
            assert key == "synthetic-session"

        def account(self):
            calls.append("account")
            return {"banned": False, "is_seller": True}

        def catalog(self):
            calls.append("catalog")
            return {"locale": "ru", "games": []}

        def orders(self, uids, *, include):
            calls.append((uids, include))
            return {"ABC123": {"order_uid": "ABC123", "status": "paid", "role": "seller",
                               "currency": "RUB", "amount": "10", "type_data": {"amount": "5"},
                               "buyer": {"user_id": 987}}}

        def close(self):
            calls.append("close")

    monkeypatch.setattr("funpay_official_api.FunPayOfficialClient", Client)
    assert workspace.check("funpay_official")["services"]
    assert workspace.market_read("funpay_official_catalog")["games"] == []
    order = workspace.market_read("funpay_official_order", "ABC123")
    assert order["quantity"] == "5" and "buyer" not in order
    assert calls == ["account", "close", "catalog", "close", (["ABC123"], ("details", "review")), "close"]
    assert "synthetic-session" not in json.dumps(workspace.status())
    with pytest.raises(ValueError):
        workspace.market_read("funpay_official_order", "../ABC")


def test_official_rate_limit_pauses_following_requests(workspace, monkeypatch):
    calls = []

    class Client:
        def __init__(self, key):
            pass

        def account(self):
            calls.append("account")
            raise FunPayReadError("rate_limit", "Лимит FunPay", status=429, retry_after=60)

        def close(self):
            pass

    monkeypatch.setattr("funpay_official_api.FunPayOfficialClient", Client)
    with pytest.raises(ValueError, match="Лимит"):
        workspace.check("funpay_official")
    with pytest.raises(ValueError, match="лимит"):
        workspace.market_read("funpay_official_catalog")
    assert calls == ["account"]


def test_official_session_never_falls_back_to_legacy(workspace, monkeypatch):
    monkeypatch.setattr(workspace, "secret", lambda service: "legacy" if service == "funpay" else "")
    with pytest.raises(ValueError, match="Сначала"):
        workspace.check("funpay_official")
    with pytest.raises(ValueError, match="Сначала"):
        workspace.market_read("funpay_official_catalog")


def test_replacement_checks_seller_before_changing_windows_record(workspace, monkeypatch):
    writes, closed = [], []

    class Client:
        seller = False

        def __init__(self, value):
            assert value == "new-synthetic"

        def account(self):
            return {"banned": False, "is_seller": self.seller}

        def close(self):
            closed.append(True)

    monkeypatch.setattr("funpay_official_api.FunPayOfficialClient", Client)
    monkeypatch.setattr("services.windows_connection_secrets.replace_funpay_official_session", writes.append)
    with pytest.raises(ValueError):
        workspace.replace_funpay_session("new-synthetic", False)
    with pytest.raises(ValueError, match="Старая сессия сохранена"):
        workspace.replace_funpay_session("new-synthetic", True)
    assert not writes
    Client.seller = True
    workspace.replace_funpay_session("new-synthetic", True)
    assert writes == ["new-synthetic"] and len(closed) == 2
