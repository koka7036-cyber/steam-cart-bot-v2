"""Проверка собранного приложения на синтетической ленте FunPay без сети."""
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir


def check_funpay_official():
    from services.funpay_official_bridge import OfficialFunPayInbox, verify_order
    from services.seller_operations import SellerOperations
    from services.seller_workspace import SellerWorkspace, initialize_workspace
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    uid = "TEST1234"
    order = {"order_uid": uid, "role": "seller", "seller": {"user_id": 42}, "status": "paid",
             "type_data": {"offer_id": 123, "amount": "2"}}

    class SyntheticClient:
        def events(self, after=None):
            events = [{"type": "order.paid", "order": {"order_uid": uid, "role": "seller"}}] if after == "base" else []
            return {"events": events, "next_cursor": "base" if after is None else "next",
                    "has_more": False, "cursor_expired": False}

        def runner_events(self, owner, tag=""):
            return {"tag": "tag", "changed": True}

        def orders(self, ids, include=()):
            return {uid: order} if ids == [uid] else {}

    # Windows может возвращать TEMP с коротким именем или перенаправлением.
    with TemporaryDirectory(prefix="scm-funpay-check-", dir=Path(gettempdir()).resolve(strict=True)) as temporary:
        root = initialize_workspace(Path(temporary) / "profile", isolated=True)
        operations = SellerOperations(SellerWorkspace(root, isolated=True))
        client = SyntheticClient()
        with SQLiteТорговоеХранилище(root / "trading_core.sqlite3", без_миграций=True) as store:
            accept = lambda source, identity, item, status, event: operations._accept_observation(
                store, source, identity, item, status, event)
            inbox = OfficialFunPayInbox(operations.observations, accept)
            inbox.poll(client, "primary", 42)
            inbox.poll(client, "primary", 42)
        reopened = SellerOperations(SellerWorkspace(root, isolated=True))
        if (reopened.observations.cursor("FunPayOfficial:primary") != "next"
                or reopened.status()["queues"]["FunPay"]["готово"] != 1
                or verify_order(order, uid, 42).покупка.продаж != 2):
            raise ValueError("Проверка очереди FunPay не пройдена.")
