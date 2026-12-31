import asyncio
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch

import pytest

requires_playerok_sdk = pytest.mark.skipif(find_spec("PyPlayerokAPI") is None,
                                         reason="Требуется дополнительный SDK Playerok")

from services.seller_operations import SellerOperations
from services.seller_supplier_catalogs import SupplierCatalogStore, catalog_is_fresh
from services.seller_workspace import SellerWorkspace, initialize_workspace
from services.seller_studio import SellerStudio
from services.seller_financial_ledger import record_confirmed_sale, read_confirmed_sales, financial_records_with_ledger


def offer():
    return {"count": 1, "currency": "RUB",
            "offers": [{"id": "42", "name": "Карта", "price": "10.50", "stock": 5}]}


def test_supplier_snapshot_atomic_restart_and_failure(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    store = SupplierCatalogStore(root)
    assert store.load("littlefox") is None
    result = store.replace("littlefox", offer())
    assert catalog_is_fresh(result)
    assert SupplierCatalogStore(root).load("littlefox") == result
    broken = dict(offer(), count=2)
    with pytest.raises(ValueError):
        store.replace("littlefox", broken)
    assert store.load("littlefox") == result
    store.mark_failed("littlefox")
    stale = SupplierCatalogStore(root).load("littlefox")
    assert stale["offers"] == result["offers"] and not catalog_is_fresh(stale)
    assert catalog_is_fresh(store.replace("littlefox", offer()))
    assert not catalog_is_fresh(dict(result, updated="2099-01-01T00:00:00+00:00"))
    assert not catalog_is_fresh(dict(result, updated="2000-01-01T00:00:00+00:00"))


@pytest.mark.parametrize("changes", [
    {"price": "0"}, {"price": "NaN"}, {"price": "-1"}, {"stock": -1},
    {"stock": True}, {"id": "../bad"}, {"name": "bad\nname"},
])
def test_bad_supplier_snapshot_never_replaces_good(tmp_path, changes):
    root = initialize_workspace(tmp_path / "profile")
    store = SupplierCatalogStore(root)
    good = store.replace("gengine", offer())
    data = offer()
    data["offers"][0].update(changes)
    with pytest.raises(ValueError):
        store.replace("gengine", data)
    assert store.load("gengine") == good


def test_studio_blocks_failed_supplier_after_restart(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    store = SupplierCatalogStore(root)
    store.replace("littlefox", offer())
    store.mark_failed("littlefox")
    workspace = SellerWorkspace(root)
    draft = dict(source="littlefox", offer="42", lot="", name="Карта", description="Описание",
                 price="20", fee="5", margin="10", quantity=1)
    assert SellerStudio(workspace).preview(draft)["warnings"]
    assert workspace.operations().status()["suppliers"]["littlefox"]["result"]["verified"] is False
    workspace.close()


def test_financial_ledger_requires_real_link_and_is_idempotent(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    ops = workspace.operations()
    # Отдельный журнал без старых записей JSON.
    monkeypatch.setattr("financial_preview.load_financial_records", lambda *args: ())
    data = dict(platform="FunPay", order_id="SANDBOX01", product="sandbox-queue-product",
                revenue="2", cost="1", commission="0", currency="RUB",
                refunds="0", expenses="0", evidence="review-1")
    with pytest.raises(ValueError):
        record_confirmed_sale(root, data, confirmed=True)
    ops.sandbox_queue("seed")
    ops.sandbox_queue("process")
    ops.sandbox_queue("deliver")
    with pytest.raises(ValueError):
        record_confirmed_sale(root, data)
    with pytest.raises(ValueError, match="Товар не совпадает"):
        record_confirmed_sale(root, dict(data, product="other-product"), confirmed=True)
    record = record_confirmed_sale(root, data, confirmed=True)
    assert record_confirmed_sale(root, data, confirmed=True) == record
    assert len(read_confirmed_sales(root)) == 1
    with pytest.raises(ValueError):
        record_confirmed_sale(root, dict(data, cost="0.5", evidence="review-2"), confirmed=True)
    with pytest.raises(ValueError):
        record_confirmed_sale(root, dict(data, expenses="1"), confirmed=True)
    record_confirmed_sale(root, dict(data, expenses="1", evidence="review-2"), confirmed=True)
    with pytest.raises(ValueError):
        record_confirmed_sale(root, data, confirmed=True)
    with pytest.raises(ValueError):
        financial_records_with_ledger(root, [dict(record, cost="100")])
    workspace.close()


@requires_playerok_sdk
def test_playerok_baseline_then_new_and_restart(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    ops = workspace.operations()
    old = SimpleNamespace(id="old", status=SimpleNamespace(name="PAID"), has_problem=False,
                          created_at="2020-01-01T00:00:00Z")
    new = SimpleNamespace(id="new", status=SimpleNamespace(name="PAID"), has_problem=False,
                          created_at=(datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat())
    rows, fetched = [old], []

    class Client:
        def __init__(self, key): pass
        async def get_me(self): return SimpleNamespace(id="owner")
        async def get_deal_summaries(self, **kwargs):
            return SimpleNamespace(deals=list(rows), total_count=len(rows),
                                   page_info=SimpleNamespace(has_next_page=False, end_cursor=None))
        async def get_deal(self, identity):
            fetched.append(identity)
            return SimpleNamespace(id=identity, item=SimpleNamespace(id="item"),
                                   direction=SimpleNamespace(name="OUT"), has_problem=False,
                                   status=SimpleNamespace(name="PAID"))
        async def close(self): pass

    with patch("services.playerok_key_client.PlayerokKeyClient", Client):
        asyncio.run(ops._poll_playerok("fake"))
        assert not fetched
        rows.append(new)
        asyncio.run(ops._poll_playerok("fake"))
        assert fetched == ["new"]
        restarted = SellerOperations(workspace)
        asyncio.run(restarted._poll_playerok("fake"))
        assert fetched == ["new"]
        assert restarted.status()["queues"]["Playerok"]["готово"] == 1
    workspace.close()

def test_supplier_cancel_does_not_replace_or_invalidate(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    ops = workspace.operations()
    good = ops.supplier_catalogs.replace("littlefox", offer())
    stopped = []
    def read(*args, **kwargs):
        assert kwargs["cancelled"]()
        return dict(offer(), offers=[{"id": "43", "name": "Новая", "price": "12", "stock": 1}])
    # Отмена происходит после начала чтения, до фиксации снимка.
    def cancelled():
        return bool(stopped)
    def read_then_stop(*args, **kwargs):
        stopped.append(True)
        return read(*args, **kwargs)
    with patch("services.supplier_readonly.read_supplier", side_effect=read_then_stop):
        with pytest.raises(ValueError, match="остановлено"):
            ops.check_supplier("littlefox", "RUB", True, cancelled=cancelled)
    assert ops.supplier_catalogs.load("littlefox") == good
    workspace.close()


@requires_playerok_sdk
def test_playerok_bad_lot_does_not_block_following_and_hold_survives(tmp_path):
    from services.playerok_key_client import PlayerokAccessError
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    ops = workspace.operations()
    ops.observations.cursor("PlayerokBaseline:primary", "1")
    rows = [SimpleNamespace(id=identity, status=SimpleNamespace(name="PAID"), has_problem=False,
                            created_at="2025-01-01T00:00:00Z") for identity in ("bad", "good")]
    fetched = []
    class Client:
        def __init__(self, key): pass
        async def get_me(self): return SimpleNamespace(id="owner")
        async def get_deal_summaries(self, **kwargs):
            return SimpleNamespace(deals=rows, total_count=2,
                                   page_info=SimpleNamespace(has_next_page=False, end_cursor=None))
        async def get_deal(self, identity):
            fetched.append(identity)
            if identity == "bad":
                raise PlayerokAccessError("Лот сделки Playerok не подтверждён")
            return SimpleNamespace(id=identity, item=SimpleNamespace(id="item"),
                                   direction=SimpleNamespace(name="OUT"), has_problem=False,
                                   status=SimpleNamespace(name="PAID"))
        async def close(self): pass
    with patch("services.playerok_key_client.PlayerokKeyClient", Client):
        asyncio.run(ops._poll_playerok("fake"))
        restarted = SellerOperations(workspace)
        asyncio.run(restarted._poll_playerok("fake"))
        assert fetched == ["bad", "good"]
        assert restarted.status()["playerok_holds"] == {"bad": "lot_unverified"}
        assert restarted.status()["queues"]["Playerok"]["готово"] == 1
        with pytest.raises(ValueError):
            restarted.retry_playerok_hold("bad", False)
        restarted.retry_playerok_hold("bad", True)
        asyncio.run(restarted._poll_playerok("fake"))
        assert fetched == ["bad", "good", "bad"]
    workspace.close()


@requires_playerok_sdk
def test_playerok_unknown_time_is_held_without_queue(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    ops = workspace.operations()
    ops.observations.cursor("PlayerokBaseline:primary", "1")
    row = SimpleNamespace(id="unknown", status=SimpleNamespace(name="PAID"), has_problem=False, created_at=None)
    class Client:
        def __init__(self, key): pass
        async def get_me(self): return SimpleNamespace(id="owner")
        async def get_deal_summaries(self, **kwargs):
            return SimpleNamespace(deals=[row], total_count=1,
                                   page_info=SimpleNamespace(has_next_page=False, end_cursor=None))
        async def get_deal(self, identity): raise AssertionError("Не читать неподтверждённую сделку")
        async def close(self): pass
    with patch("services.playerok_key_client.PlayerokKeyClient", Client):
        asyncio.run(ops._poll_playerok("fake"))
        assert ops.status()["playerok_holds"] == {"unknown": "time_unverified"}
        assert ops.status()["queues"]["Playerok"]["готово"] == 0
    workspace.close()

def test_gengine_activation_requires_review(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    data = offer()
    data["offers"][0]["activation"] = True
    workspace.operations().supplier_catalogs.replace("gengine", data)
    studio = SellerStudio(workspace)
    draft = dict(source="gengine", offer="42", lot="", name="Карта", description="Описание",
                 price="20", fee="5", margin="10", quantity=1)
    assert any("активации" in warning for warning in studio.preview(draft)["warnings"])
    assert studio.save(draft, True)[0]["state"] == "paused"
    workspace.close()

@requires_playerok_sdk
def test_stop_cancels_inflight_playerok_read_and_releases_guard(tmp_path):
    import threading
    root = initialize_workspace(tmp_path / "profile")
    def require_plugin(identity):
        assert identity in ("funpay", "playerok")
        return True

    workspace = SimpleNamespace(root=root, isolated=False,
                                secret=lambda name: "fake" if name == "playerok" else "",
                                require_plugin=require_plugin,
                                accounts=lambda: SimpleNamespace(list=lambda: []))
    ops = SellerOperations(workspace)
    entered, closed, released = threading.Event(), threading.Event(), threading.Event()

    class Client:
        def __init__(self, key): pass
        async def get_me(self): return SimpleNamespace(id="owner")
        async def get_deal_summaries(self, **kwargs):
            entered.set()
            await asyncio.sleep(60)
            raise AssertionError("Остановленный запрос не должен завершиться")
        async def close(self): closed.set()

    guard = SimpleNamespace(close=released.set)
    with patch("services.playerok_key_client.PlayerokKeyClient", Client):
        ops._thread = threading.Thread(target=ops._run, args=(guard,), daemon=True)
        ops._thread.start()
        try:
            assert entered.wait(3)
        finally:
            assert ops.stop(timeout=3)
    assert closed.is_set() and released.is_set()
    assert ops._playerok_task is None
    assert ops.status()["queues"]["Playerok"]["готово"] == 0
