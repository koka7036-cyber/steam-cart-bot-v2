"""Изолированная проверка официального потока и долговечной очереди."""
from types import SimpleNamespace
import pytest

from services.funpay_official_bridge import OfficialFunPayInbox, verify_order
from services.seller_operations import ObservationStore, SellerOperations
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_gap_reset_respects_retry_after(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from funpay_official_api import FunPayReadError
    from services.seller_operations import SellerOperations

    (tmp_path / 'var').mkdir()
    ops = SellerOperations(SimpleNamespace(root=tmp_path, isolated=False, secret=lambda _: 'synthetic'))
    ops.observations.bind_official_account('primary', 42)
    ops.observations.cursor('FunPayOfficial:primary', 'old')
    ops.observations.mark_official_gap('primary', 42, 'old')
    calls = []

    class Client:
        def __init__(self, key):
            pass

        def account(self):
            calls.append(1)
            raise FunPayReadError('rate_limit', 'Лимит FunPay', status=429, retry_after=60)

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, 'funpay_official_api',
                        SimpleNamespace(FunPayOfficialClient=Client, FunPayReadError=FunPayReadError))
    with pytest.raises(ValueError, match='Лимит'):
        ops.acknowledge_funpay_gap('primary', True, True)
    with pytest.raises(ValueError, match='Повторите'):
        ops.acknowledge_funpay_gap('primary', True, True)
    assert calls == [1] and ops.observations.gap_pending('primary')


def row(uid="ABCD1234", owner=42, status="paid", amount="2.00", lot=123):
    return {"order_uid": uid, "role": "seller", "seller": {"user_id": owner}, "status": status,
            "type_data": {"offer_id": lot, "amount": amount}}


def event(kind="order.paid", uid="ABCD1234", role="seller"):
    return {"type": kind, "order": {"order_uid": uid, "role": role}}


def test_runner_reset_preserves_checkpoint():
    class Observations:
        def bind_official_account(self, account, owner):
            pass

        def gap_pending(self, account):
            return False

        def cursor(self, key):
            return {"FunPayOfficial:primary": "previous", "FunPayRunner:primary": "old-tag"}.get(key)

    client = SimpleNamespace(runner_events=lambda *args, **kwargs: {
        "tag": "", "changed": False, "reset_required": True})
    with pytest.raises(ValueError, match="Проверьте сессию"):
        OfficialFunPayInbox(Observations(), lambda *args: pytest.fail("unexpected event")).poll(client, "primary", 42)


def test_expired_initial_cursor_is_not_saved():
    class Observations:
        def bind_official_account(self, account, owner):
            pass

        def gap_pending(self, account):
            return False

        def cursor(self, key, *value):
            assert not value
            return None

    client = SimpleNamespace(events=lambda **kwargs: page("bad", expired=True))
    with pytest.raises(ValueError, match="Начальный курсор"):
        OfficialFunPayInbox(Observations(), lambda *args: pytest.fail("unexpected event")).poll(client, "primary", 42)


def page(cursor, events=(), more=False, expired=False):
    return {"next_cursor": cursor, "events": list(events), "has_more": more, "cursor_expired": expired}


class Client:
    def __init__(self):
        self.pages = {}
        self.rows = {}
        self.tags = []
        self.reads = []
        self.fail = False

    def events(self, after=None):
        self.reads.append(after)
        return self.pages[after]

    def runner_events(self, owner, tag=""):
        self.tags.append((owner, tag))
        return {"tag": "tag-1", "changed": True}

    def orders(self, ids, include=()):
        assert include == ("details",)
        if self.fail:
            raise TimeoutError
        return {uid: self.rows[uid] for uid in ids if uid in self.rows}


def test_verified_requires_exact_owner_status_lot_and_integer_quantity():
    assert verify_order(row(), "ABCD1234", 42).покупка.продаж == 2
    assert verify_order(row(owner=43), "ABCD1234", 42).причина == "seller_mismatch"
    assert verify_order(row(status="partially_refunded"), "ABCD1234", 42).покупка is None
    assert verify_order(row(amount="1.5"), "ABCD1234", 42).причина == "quantity_invalid"
    assert verify_order(row(lot=True), "ABCD1234", 42).причина == "link_invalid"
    assert verify_order(row(status="refunded"), "ABCD1234", 42, refund=True).возврат.продаж == 2


def test_baseline_then_retry_restart_and_deduplicate(tmp_path):
    (tmp_path / "var").mkdir()
    ops = SellerOperations(SimpleNamespace(root=tmp_path, isolated=True))
    client = Client()
    client.pages = {None: page("base"), "base": page("next", [event(), event()])}
    client.rows["ABCD1234"] = row()
    with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3") as store:
        accept = lambda source, uid, item, status, event: ops._accept_observation(
            store, source, uid, item, status, event)
        inbox = OfficialFunPayInbox(ops.observations, accept)
        inbox.poll(client, "primary", 42)
        assert not ops.status()["queues"]["FunPay"]["готово"]
        client.fail = True
        with pytest.raises(TimeoutError):
            inbox.poll(client, "primary", 42)
        assert ops.observations.cursor("FunPayOfficial:primary") == "base"
        client.fail = False
        reopened = ObservationStore(tmp_path)
        OfficialFunPayInbox(reopened, accept).poll(client, "primary", 42)
        assert reopened.cursor("FunPayOfficial:primary") == "next"
        assert reopened.official_owner("ABCD1234") == (42, "primary")
        assert ops.status()["queues"]["FunPay"]["готово"] == 1
        assert client.tags == [(42, "")]


def test_owner_change_partial_refund_and_expired_cursor(tmp_path):
    (tmp_path / "var").mkdir()
    obs = ObservationStore(tmp_path)
    accepted = []
    inbox = OfficialFunPayInbox(obs, lambda *args: accepted.append(args))
    client = Client()
    client.pages = {None: page("base"), "base": page("next", [event("order.partially_refunded")])}
    client.rows["ABCD1234"] = row(status="partially_refunded")
    inbox.poll(client, "primary", 42)
    inbox.poll(client, "primary", 42)
    assert accepted[0][-2:] == ("problem", None)
    with pytest.raises(ValueError):
        inbox.poll(client, "primary", 43)
    obs.cursor("FunPayPending:primary", "tag-2")
    client.pages["next"] = page("other", expired=True)
    with pytest.raises(ValueError, match="истёк"):
        inbox.poll(client, "primary", 42)
    assert obs.cursor("FunPayOfficial:primary") == "next"


def test_cross_account_collision_and_incomplete_pages_do_not_advance(tmp_path):
    (tmp_path / "var").mkdir()
    obs = ObservationStore(tmp_path)
    client = Client()
    client.pages = {None: page("base"), "base": page("next", [event(), event(uid="OTHER123")])}
    client.rows["ABCD1234"] = row()
    accepted = []
    inbox = OfficialFunPayInbox(obs, lambda *args: accepted.append(args))
    inbox.poll(client, "primary", 42)
    with pytest.raises(ValueError):
        inbox.poll(client, "primary", 42)
    assert not accepted
    assert obs.cursor("FunPayOfficial:primary") == "base"
    obs.bind_official("ABCD1234", 42, "primary")
    with pytest.raises(ValueError):
        obs.bind_official("ABCD1234", 43, "a" * 32)
def test_paid_reserve_restart_refund_without_duplicate(tmp_path):
    from product_model import Product
    from product_catalog import save_catalog, load_catalog
    from services.delivery_plan import СпособВыдачи
    from services.funpay_inbox_consumer import FunPayInboxConsumer
    from services.funpay_official_bridge import read_verified
    (tmp_path / "var").mkdir()
    product = Product("product", "Тест", "Ключ", "fake", "bundle", 1, 2, "RUB", 2,
                      СпособВыдачи.KEY.value, "low", funpay_lot_id="123",
                      funpay_units_per_item=1, catalog_active=True)
    save_catalog(tmp_path / "products.json", (product,))
    client = Client()
    client.pages = {None: page("base"), "base": page("next", [event()]),
                    "next": page("end", [event("order.refunded")])}
    client.rows["ABCD1234"] = row(amount="2")
    ops = SellerOperations(SimpleNamespace(root=tmp_path, isolated=True))
    with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3") as store:
        store.добавить_единицы("product", ["unit-1", "unit-2", "unit-3"])
        accept = lambda source, uid, item, status, event: ops._accept_observation(
            store, source, uid, item, status, event)
        inbox = OfficialFunPayInbox(ops.observations, accept)
        inbox.poll(client, "primary", 42)
        inbox.poll(client, "primary", 42)
    # Отдельное соединение имитирует перезапуск приложения.
    with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3") as store:
        consumer = FunPayInboxConsumer(store, загрузить_каталог=lambda: load_catalog(tmp_path / "products.json"),
            проверить_покупку=lambda uid: read_verified(client, uid, 42),
            проверить_возврат=lambda uid: read_verified(client, uid, 42, refund=True))
        assert consumer.обработать().завершено == 1
        assert store.получить_резерв_заказа("FunPay", "ABCD1234") is not None
        assert consumer.обработать().проверено == 0
        client.rows["ABCD1234"] = row(status="refunded", amount="2")
        accept = lambda source, uid, item, status, event: ops._accept_observation(
            store, source, uid, item, status, event)
        OfficialFunPayInbox(ObservationStore(tmp_path), accept).poll(client, "primary", 42)
        assert consumer.обработать().завершено == 1
        assert consumer.обработать().проверено == 0

def test_expired_cursor_reset_requires_review_owner_and_exclusive_lock(tmp_path, monkeypatch):
    import sys
    from runtime.process_guards import acquire_store_data_lock
    (tmp_path / "var").mkdir()
    with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3"):
        pass
    ops = SellerOperations(SimpleNamespace(root=tmp_path, isolated=False, secret=lambda _: "fake"))
    obs = ops.observations
    obs.bind_official_account("primary", 42)
    obs.cursor("FunPayOfficial:primary", "old")
    obs.cursor("FunPayRunner:primary", "tag")
    obs.cursor("FunPayOfficial:" + "a" * 32, "other")
    obs.bind_official("ABCD1234", 42, "primary")
    obs.observe("FunPay", "ABCD1234", "123", "paid")
    obs.mark_official_gap("primary", 42, "old")
    class ResetClient:
        owner = 42
        def __init__(self, key):
            pass
        def account(self):
            return {"user_id": self.owner, "banned": False, "is_seller": True}
        def events(self, after=None):
            assert after is None
            return page("fresh")
        def close(self):
            pass
    from funpay_official_api import FunPayReadError
    monkeypatch.setitem(sys.modules, "funpay_official_api", SimpleNamespace(
        FunPayOfficialClient=ResetClient, FunPayReadError=FunPayReadError))
    with pytest.raises(ValueError):
        ops.acknowledge_funpay_gap("primary", False, True)
    guard = acquire_store_data_lock(tmp_path)
    assert guard is not None
    try:
        with pytest.raises(ValueError, match="занят"):
            ops.acknowledge_funpay_gap("primary", True, True)
    finally:
        guard.close()
    ResetClient.owner = 43
    with pytest.raises(ValueError):
        ops.acknowledge_funpay_gap("primary", True, True)
    assert obs.cursor("FunPayOfficial:primary") == "old"
    assert obs.gap_pending("primary")
    ResetClient.owner = 42
    ops.acknowledge_funpay_gap("primary", True, True)
    assert obs.cursor("FunPayOfficial:primary") == "fresh"
    assert obs.cursor("FunPayRunner:primary") is None
    assert obs.cursor("FunPayOfficial:" + "a" * 32) == "other"
    assert obs.official_owner("ABCD1234") == (42, "primary")
    assert obs.record("FunPay", "ABCD1234") == ("123", "paid", 0)
    assert not obs.gap_pending("primary")
    with pytest.raises(ValueError):
        ops.acknowledge_funpay_gap("primary", True, True)

def test_reverification_uses_bound_account_and_rejects_changed_lot(tmp_path, monkeypatch):
    import sys
    (tmp_path / "var").mkdir()
    account = "a" * 32
    ops = SellerOperations(SimpleNamespace(root=tmp_path, isolated=False, secret=lambda _: "wrong-primary"))
    obs = ops.observations
    obs.bind_official("ABCD1234", 42, account)
    obs.observe("FunPay", "ABCD1234", "123", "paid")
    calls = []
    class VerifyClient:
        def __init__(self, key, *, cancelled):
            assert not cancelled()
            calls.append(key)
        def orders(self, ids, include=()):
            return {"ABCD1234": row(lot=124)}
        def close(self):
            pass
    monkeypatch.setitem(sys.modules, "funpay_official_api", SimpleNamespace(FunPayOfficialClient=VerifyClient))
    monkeypatch.setattr("services.windows_connection_secrets.read_marketplace_secret",
                        lambda identity: "selected" if identity == account else "")
    assert ops._verify_official("ABCD1234").причина == "link_mismatch"
    assert calls == ["selected"]
    obs.observe("FunPay", "ABCD1234", "124", "paid")
    assert ops._verify_official("ABCD1234").причина == "link_mismatch"
    assert calls == ["selected"]
