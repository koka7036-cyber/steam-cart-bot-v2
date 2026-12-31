"""Приёмка встроенных модулей на синтетическом профиле без сети."""
from threading import Event
import time

import pytest

from services.builtin_plugin_host import BuiltinPluginHost
from services.seller_plugin_service import SellerPluginService
from services.seller_workspace import SellerWorkspace


def workspace_at(path):
    (path / "var").mkdir(exist_ok=True)
    return SellerWorkspace(path, isolated=True)


def test_plugin_state_persists_without_network(tmp_path, monkeypatch):
    workspace = workspace_at(tmp_path)
    monkeypatch.setattr(workspace, "secret", lambda *_: pytest.fail("Чтение ключа запрещено"))
    service = SellerPluginService(workspace)
    try:
        assert service.require("funpay")
        result = service.set_enabled("funpay", False, True)
        assert not next(p for p in result["plugins"] if p["id"] == "funpay")["enabled"]
        with pytest.raises(ValueError, match="выключен"):
            service.require("funpay")
        assert service.require("playerok")
        assert service.logs("funpay")["entries"][0]["event"] == "disabled"
        assert not service._supplier_probe("littlefox")
        with pytest.raises(ValueError):
            service.set_enabled("birgen", True, True)
        with pytest.raises(ValueError):
            service.set_enabled("playerok", False, False)
    finally:
        service.close()
    reopened = SellerPluginService(workspace)
    try:
        with pytest.raises(ValueError, match="выключен"):
            reopened.require("funpay")
        assert reopened.require("playerok")
    finally:
        reopened.close()


def test_failed_start_cannot_authorize_workflow(tmp_path, monkeypatch):
    original = BuiltinPluginHost._start

    def start(host, entry, settings):
        if entry.spec.id == "funpay":
            raise RuntimeError("synthetic start failure")
        return original(host, entry, settings)

    monkeypatch.setattr(BuiltinPluginHost, "_start", start)
    service = SellerPluginService(workspace_at(tmp_path))
    try:
        with pytest.raises(ValueError):
            service.require("funpay")
        assert service.require("playerok")
        assert "synthetic start failure" not in repr(service.list())
    finally:
        service.close()


def test_timed_out_health_cannot_authorize_workflow(tmp_path):
    service = SellerPluginService(workspace_at(tmp_path))
    release = Event()
    try:
        entry = service.host._entry("funpay")
        entry.instance.health = lambda: release.wait(5)
        service.host._timeout = 0.02
        with pytest.raises(ValueError):
            service.check("funpay")
        with pytest.raises(ValueError):
            service.require("funpay")
        assert service.require("playerok")
    finally:
        release.set()
        deadline = time.monotonic() + 2
        while service.host._entry("funpay").busy and time.monotonic() < deadline:
            time.sleep(0.01)
        service.close()

def test_disabled_plugins_block_public_entry_points_before_secret_access(tmp_path, monkeypatch):
    (tmp_path / "var").mkdir()
    workspace = SellerWorkspace(tmp_path, isolated=False)
    monkeypatch.setattr(workspace, "secret", lambda *_: pytest.fail("Ключ не должен читаться"))
    service = workspace.plugins()
    try:
        for identity in ("funpay", "playerok", "littlefox", "telegram"):
            service.set_enabled(identity, False, True)
        with pytest.raises(ValueError, match="Модуль"):
            workspace.check("funpay_official")
        with pytest.raises(ValueError, match="Модуль"):
            workspace.market_read("playerok_orders")
        with pytest.raises(ValueError, match="Модуль"):
            workspace.start_telegram(True)
        with pytest.raises(ValueError, match="Модуль"):
            workspace.operations().check_supplier("littlefox", "RUB", True)
        with pytest.raises(ValueError, match="Модуль"):
            workspace.supplier_refresh().start("littlefox", "RUB", True)
        assert not workspace.supplier_refresh().status()["littlefox"]["running"]
    finally:
        workspace.close()


def test_disabled_marketplace_blocks_extra_account_check_and_polling(tmp_path, monkeypatch):
    from contextlib import closing

    (tmp_path / "var").mkdir()
    workspace = SellerWorkspace(tmp_path, isolated=False)
    accounts = workspace.accounts()
    identity = "a" * 32
    with closing(accounts._db(True)) as db, db:
        db.execute("INSERT INTO accounts(id,platform,label,owner,state) VALUES(?,?,?,?,?)",
                   (identity, "Playerok", "Тест", "owner", "Чтение подтверждено"))
    monkeypatch.setattr("services.seller_accounts.read_marketplace_secret",
                        lambda *_: pytest.fail("Ключ не должен читаться"))
    try:
        workspace.plugins().set_enabled("playerok", False, True)
        with pytest.raises(ValueError, match="Модуль"):
            accounts.check(identity, True)
        with pytest.raises(ValueError, match="Модуль"):
            accounts.set_polling(identity, True, True)
        assert not accounts.list()[0]["polling"]
    finally:
        workspace.close()
