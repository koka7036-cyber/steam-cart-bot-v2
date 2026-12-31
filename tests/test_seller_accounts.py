from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.seller_accounts import SellerAccounts
from services.windows_connection_secrets import _marketplace_target


def test_accounts_are_separate_and_keys_never_enter_database():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "var").mkdir()
        accounts = SellerAccounts(SimpleNamespace(require_plugin=lambda *_: True, root=root, isolated=False))
        keys = {}
        with patch("services.seller_accounts.create_marketplace_secret", side_effect=keys.__setitem__), \
             patch("services.seller_accounts.read_marketplace_secret", side_effect=keys.get), \
             patch("services.seller_accounts.read_account", side_effect=[
                 ("101", [{"id": "ORDER1", "status": "paid"}]),
                 ("202", [{"id": "deal-1", "status": "PAID"}])]):
            accounts.add("FunPayOfficial", "Первый", "secret-first", True)
            rows = accounts.add("Playerok", "Второй", "secret-second", True)
            for row in rows:
                accounts.check(row["id"], True)
            reopened = SellerAccounts(SimpleNamespace(require_plugin=lambda *_: True, root=root, isolated=False)).list()
            assert [r["owner"] for r in reopened] == ["101", "202"]
            assert reopened[0]["orders"][0]["id"] == "ORDER1"
            assert b"secret-first" not in accounts.path.read_bytes()
            assert b"secret-second" not in accounts.path.read_bytes()
            with pytest.raises(ValueError):
                accounts.add("FunPayOfficial", "Первый", "another", True)


def test_duplicate_owner_and_failed_read_preserve_previous_snapshot():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "var").mkdir()
        accounts = SellerAccounts(SimpleNamespace(require_plugin=lambda *_: True, root=root, isolated=False))
        with patch("services.seller_accounts.create_marketplace_secret"), \
             patch("services.seller_accounts.read_marketplace_secret", return_value="fake-key"), \
             patch("services.seller_accounts.read_account", return_value=("101", [])):
            accounts.add("FunPayOfficial", "A", "fake-key", True)
            rows = accounts.add("FunPayOfficial", "B", "fake-key", True)
            accounts.check(rows[0]["id"], True)
            with pytest.raises(ValueError, match="уже подключён"):
                accounts.check(rows[1]["id"], True)
            assert accounts.list()[0]["owner"] == "101"
            assert accounts.list()[1]["owner"] is None
            with pytest.raises(ValueError, match="позже"):
                accounts.check(rows[1]["id"], True)


def test_account_access_requires_confirmation_and_valid_target():
    with TemporaryDirectory() as temp:
        accounts = SellerAccounts(SimpleNamespace(require_plugin=lambda *_: True, root=Path(temp), isolated=True))
        assert accounts.list() == []
        with pytest.raises(ValueError):
            accounts.add("FunPayOfficial", "A", "fake-key", True)
        with pytest.raises(ValueError):
            accounts.check("a" * 32, True)
    with pytest.raises(ValueError):
        _marketplace_target("../other")
    assert _marketplace_target("a" * 32).endswith("a" * 32)


def test_changed_owner_cannot_replace_verified_account():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "var").mkdir()
        accounts = SellerAccounts(SimpleNamespace(require_plugin=lambda *_: True, root=root, isolated=False))
        with patch("services.seller_accounts.create_marketplace_secret"), \
             patch("services.seller_accounts.read_marketplace_secret", return_value="fake-key"), \
             patch("services.seller_accounts.read_account", side_effect=[("101", []), ("202", [])]):
            row = accounts.add("FunPayOfficial", "A", "fake-key", True)[0]
            accounts.check(row["id"], True)
            accounts.retry.clear()
            with pytest.raises(ValueError, match="Владелец аккаунта изменился"):
                accounts.check(row["id"], True)
            assert accounts.list()[0]["owner"] == "101"


def test_regular_reading_requires_verified_owner_and_persists():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "var").mkdir()
        workspace = SimpleNamespace(require_plugin=lambda *_: True, root=root, isolated=False)
        accounts = SellerAccounts(workspace)
        with patch("services.seller_accounts.create_marketplace_secret"), \
             patch("services.seller_accounts.read_marketplace_secret", return_value="fake-key"), \
             patch("services.seller_accounts.read_account", return_value=("101", [])):
            identity = accounts.add("FunPayOfficial", "Магазин", "fake-key", True)[0]["id"]
            with pytest.raises(ValueError):
                accounts.set_polling(identity, True, True)
            accounts.check(identity, True)
            with pytest.raises(ValueError):
                accounts.set_polling(identity, True, False)
            accounts.set_polling(identity, True, True)
            reopened = SellerAccounts(workspace)
            assert reopened.list()[0]["polling"] is True
            reopened.set_polling(identity, False, True)
            assert accounts.list()[0]["polling"] is False


def test_funpay_rate_limit_is_preserved():
    from services.funpay_sales_history import FunPaySalesAccessError, _check_access
    with pytest.raises(FunPaySalesAccessError) as error:
        _check_access(SimpleNamespace(status_code=429, headers={"Retry-After": "900"}))
    assert error.value.retry_after == 900
    with pytest.raises(FunPaySalesAccessError):
        _check_access(SimpleNamespace(status_code=403))


def test_funpay_account_reads_only_selected_key_and_owner():
    from services.seller_accounts import read_account
    class Client:
        def __init__(self, key):
            assert key == "fake-key"

        def account(self):
            return {"user_id": 101, "banned": False, "is_seller": True}

        def close(self):
            pass

    with patch("funpay_official_api.FunPayOfficialClient", Client):
        assert read_account("FunPayOfficial", "fake-key", Path("profile")) == ("101", [])
    with pytest.raises(ValueError, match="Старое подключение"):
        read_account("FunPay", "fake-key", Path("profile"))


def test_playerok_account_reads_profile_and_outgoing_deals():
    pytest.importorskip("PyPlayerokAPI")
    from services.seller_accounts import read_account
    class Client:
        def __init__(self, key):
            assert key == "fake-key"
        async def get_me(self):
            return SimpleNamespace(id="owner-1")
        async def get_deal_summaries(self, **kwargs):
            assert kwargs["count"] == 10 and kwargs["direction"].name == "OUT"
            return SimpleNamespace(deals=[SimpleNamespace(id="deal-1", status=SimpleNamespace(name="PAID"))])
        async def close(self):
            pass
    with patch("services.playerok_key_client.PlayerokKeyClient", Client):
        assert read_account("Playerok", "fake-key", Path("profile")) == (
            "owner-1", [{"id": "deal-1", "status": "PAID"}])
