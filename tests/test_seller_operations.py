import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from services.seller_workspace import SellerWorkspace, initialize_workspace
from services.seller_operations import ObservationStore, SellerOperations


def test_reconciliation_reads_only_opted_in_additional_accounts(tmp_path):
    import asyncio
    calls = []
    identity = "a" * 32
    class Accounts:
        def list(self):
            return [{"id": identity, "platform": "Playerok", "owner": "owner-1", "polling": True},
                    {"id": "disabled", "platform": "Playerok", "polling": False}]
        def record_poll(self, account, owner, success):
            calls.append(("state", account, owner, success))
            ops._stop.set()
    workspace = SimpleNamespace(require_plugin=lambda *_: True, root=tmp_path, isolated=False, secret=lambda _: "", accounts=Accounts)
    ops = SellerOperations(workspace)
    async def poll(key, account, expected_owner):
        calls.append(("poll", account, expected_owner))
        return expected_owner
    ops._poll_playerok = poll
    ops._process_local = True
    ops._reconcile = lambda source, key: calls.append(("reconcile", source))
    guard = SimpleNamespace(close=lambda: calls.append("closed"))
    import threading
    with patch("services.windows_connection_secrets.read_marketplace_secret", return_value="fake"):
        worker = threading.Thread(target=ops._run, args=(guard,), daemon=True)
        worker.start()
        worker.join(timeout=5)
        completed = not worker.is_alive()
        ops._stop.set()
        worker.join(timeout=5)
    assert completed, "Проверка сверки не завершилась вовремя."
    assert calls == [("poll", identity, "owner-1"), ("reconcile", "Playerok"),
                     ("state", identity, "owner-1", True), "closed"]


def test_observation_is_not_committed_before_queue_acceptance(tmp_path):
    import pytest
    (tmp_path / "var").mkdir()
    ops = SellerOperations(SimpleNamespace(root=tmp_path, isolated=False))
    class Store:
        fail = True
        calls = []
        def принять_событие(self, event):
            self.calls.append(event)
            if self.fail:
                raise OSError("Сбой записи")
    store = Store()
    with pytest.raises(OSError):
        ops._accept_observation(store, "Playerok", "order-1", "item-1", "paid", "event")
    assert ops.observations.record("Playerok", "order-1") is None
    store.fail = False
    ops._accept_observation(store, "Playerok", "order-1", "item-1", "paid", "event")
    assert ops.observations.record("Playerok", "order-1") == ("item-1", "paid", 0)
    ops._accept_observation(store, "Playerok", "order-1", "other", "paid", "wrong")
    assert store.calls == ["event", "event"]
    assert ops.observations.record("Playerok", "order-1")[2] == 1


class SellerOperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = initialize_workspace(Path(self.temp.name) / "profile", isolated=True)
        self.workspace = SellerWorkspace(self.root, isolated=True)
        self.ops = self.workspace.operations()

    def tearDown(self):
        self.workspace.close()
        self.temp.cleanup()

    def test_sandbox_queue_survives_restart_and_deduplicates(self):
        self.assertEqual(self.ops.sandbox_queue("seed")["queue"]["готово"], 1)
        reopened = SellerWorkspace(self.root, isolated=True).operations()
        self.assertEqual(reopened.status()["queues"]["FunPay"]["готово"], 1)
        result = reopened.sandbox_queue("process")
        self.assertTrue(result["reserved"])
        self.assertEqual(result["queue"]["завершено"], 1)
        self.assertEqual(reopened.sandbox_queue("seed")["queue"]["готово"], 0)
        self.assertEqual(reopened.sandbox_queue("process")["queue"]["завершено"], 1)

    def test_sandbox_cannot_start_network(self):
        with self.assertRaises(ValueError):
            self.ops.start(True)
        with self.assertRaises(ValueError):
            self.ops.start(False)
        live = SellerOperations(SimpleNamespace(root=self.root, isolated=False))
        with self.assertRaises(ValueError):
            live.sandbox_queue("seed")
        with self.assertRaises(ValueError):
            live.sandbox_queue("deliver")

    def test_sandbox_delivery_and_accounting_survive_restart(self):
        import json
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from services.trading_core import СостояниеВыдачи, СостояниеЗаказа
        with self.assertRaises(ValueError):
            self.ops.sandbox_queue("deliver")
        self.ops.sandbox_queue("seed")
        self.ops.sandbox_queue("process")
        self.assertTrue(self.ops.sandbox_queue("deliver")["financial"])
        finance = self.root / "financial_records.json"
        original = finance.read_bytes()
        self.assertEqual(len(json.loads(original)), 1)
        reopened = SellerWorkspace(self.root, isolated=True).operations()
        self.assertTrue(reopened.sandbox_queue("deliver")["delivered"])
        self.assertEqual(finance.read_bytes(), original)
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", только_чтение=True,
                                     без_миграций=True) as store:
            self.assertEqual(store.получить_выдачу_заказа("FunPay", "SANDBOX01").состояние,
                             СостояниеВыдачи.ВЫПОЛНЕНА)
            self.assertEqual(store.получить_снимок_заказа("FunPay", "SANDBOX01").заказ.состояние,
                             СостояниеЗаказа.ВЫДАН)

    def test_observations_and_identity_conflict_persist(self):
        obs = ObservationStore(self.root)
        self.assertEqual(obs.rows(), [])
        self.assertIsNone(obs.cursor("Playerok"))
        self.assertTrue(obs.observe("Playerok", "deal-1", "item-1", "paid"))
        obs.cursor("Playerok", "cursor-1")
        self.assertFalse(obs.observe("Playerok", "deal-1", "item-2", "paid"))
        again = ObservationStore(self.root)
        self.assertFalse(again.observe("Playerok", "deal-1", "item-1", "paid"))
        self.assertEqual(again.cursor("Playerok"), "cursor-1")
        self.assertTrue(again.playerok_ledger()["orders"]["deal-1"]["mapping_conflict"])
        with self.assertRaises(ValueError):
            obs.observe("Playerok", "../bad", "item-1", "paid")

    def test_poll_funpay_is_idempotent(self):
        live = SellerOperations(SimpleNamespace(root=self.root, isolated=False))
        page = {"заказы": [{"заказ_id": "TEST1234", "статус": "paid"}],
                "следующий_курсор": None}
        with patch("services.funpay_sales_history.поставщик_истории_продаж_funpay",
                   return_value=lambda cursor=None: page):
            live._poll_funpay("fake")
            live._poll_funpay("fake")
        self.assertEqual(live.status()["queues"]["FunPay"]["готово"], 1)
        self.assertEqual(live.status()["orders"][0]["order_id"], "TEST1234")

    @unittest.skipUnless(find_spec("PyPlayerokAPI"), "Требуется дополнительный SDK Playerok")
    def test_playerok_read_review_attestation_and_local_retry(self):
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from product_catalog import save_catalog
        from product_model import Product
        from services.delivery_plan import СпособВыдачи
        live = SellerOperations(SimpleNamespace(root=self.root, isolated=False, secret=lambda _: "fake"))
        product = Product("test-product", "Тест", "Ключ", "fake", "bundle", 1, 2, "RUB", 2,
                          СпособВыдачи.KEY.value, "low", playerok_item_id="item-1",
                          playerok_units_per_item=1, catalog_active=True)
        save_catalog(self.root / "products.json", (product,))
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
            store.добавить_единицы(product.product_id, ["test-unit"])
        live.observations.cursor("PlayerokBaseline:primary", "1")
        deal = SimpleNamespace(id="deal-1", created_at="2025-01-01T00:00:00Z", item=SimpleNamespace(id="item-1"),
                               status=SimpleNamespace(name="PAID"), has_problem=False,
                               direction=SimpleNamespace(name="OUT"))
        class Client:
            def __init__(self, key):
                pass
            async def get_me(self):
                return SimpleNamespace(id="owner-1")
            async def get_deal_summaries(self, **kwargs):
                return SimpleNamespace(deals=[deal], total_count=1, page_info=SimpleNamespace(
                    has_next_page=False, end_cursor=None))
            async def get_deal(self, identity):
                return deal
            async def close(self):
                pass
        import asyncio
        with patch("services.playerok_key_client.PlayerokKeyClient", Client):
            asyncio.run(live._poll_playerok("fake"))
            asyncio.run(live._poll_playerok("fake"))
            live._reconcile("Playerok", "fake")
            review = live.status()["reviews"]["Playerok"][0]
            self.assertEqual(review["причина"], "payment_unconfirmed")
            live.attest({"source": "Playerok", "order": "deal-1", "quantity": 1,
                         "reference": "review-001", "confirm": True})
            live.retry_review("Playerok", review["номер"], True)
            live._reconcile("Playerok", "fake")
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", только_чтение=True,
                                     без_миграций=True) as store:
            self.assertIsNotNone(store.получить_резерв_заказа("Playerok", "deal-1"))


if __name__ == "__main__":
    unittest.main()
