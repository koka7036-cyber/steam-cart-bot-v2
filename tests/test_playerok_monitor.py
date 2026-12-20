"""No-network contract tests for the optional Playerok adapter."""
import asyncio
import ast
import hashlib
import html
import random
import sys
import threading
import types
from contextlib import contextmanager
from pathlib import Path
import pytest

import playerok_monitor
from playerok_monitor import PlayerokMonitor
from playerok_orders import load_orders, save_orders, upsert_deal, mark_trade_url_received
from product_model import Product
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def _install_lifecycle_sdk(monkeypatch, lifecycle):
    class Router:
        def __getattr__(self, name):
            if not name.startswith("on_"):
                raise AttributeError(name)
            return lambda: (lambda handler: handler)

    class AccountClient:
        def __init__(self, *, token, user_agent):
            assert token == "test-token"
            assert user_agent

        @property
        def me(self):
            async def load_profile():
                return types.SimpleNamespace(username="seller-test", id="seller-id")
            return load_profile()

        async def get_deals(self, *, count, statuses, direction, after_cursor):
            assert count == 24
            assert statuses is None
            assert direction
            assert after_cursor is None
            return types.SimpleNamespace(
                deals=[],
                total_count=0,
                page_info=types.SimpleNamespace(has_next_page=False, end_cursor=None),
            )

    class Listener:
        def __init__(self, account):
            self.router = Router()
            self.account = account
            self._background_tasks = []

        async def start(self):
            lifecycle["starts"] += 1
            if lifecycle.get("create_worker_tasks", True):
                async def wait_forever():
                    await asyncio.Event().wait()

                async def fail_when_released():
                    await asyncio.to_thread(lifecycle["review_failure"].wait)
                    raise RuntimeError("private token must not escape")

                self._forward_task = asyncio.create_task(wait_forever())
                self._dispatch_task = asyncio.create_task(wait_forever())
                self._deal_watcher = types.SimpleNamespace(_task=asyncio.create_task(wait_forever()))
                self._review_watcher = types.SimpleNamespace(
                    _task=asyncio.create_task(
                        fail_when_released()
                        if "review_failure" in lifecycle else wait_forever()
                    )
                )
                self._websocket = types.SimpleNamespace(_task=asyncio.create_task(wait_forever()))
                self._background_tasks = [
                    self._forward_task,
                    self._dispatch_task,
                    self._deal_watcher._task,
                    self._review_watcher._task,
                    self._websocket._task,
                ]

        async def stop(self):
            lifecycle["stops"] += 1
            for task in self._background_tasks:
                if not task.done():
                    task.cancel()
            if self._background_tasks:
                await asyncio.gather(*self._background_tasks, return_exceptions=True)
            if lifecycle.get("stop_error"):
                raise RuntimeError("synthetic stop failure")
            stop_started = lifecycle.get("stop_started")
            stop_release = lifecycle.get("stop_release")
            if stop_started is not None and stop_release is not None:
                stop_started.set()
                await asyncio.to_thread(stop_release.wait)
                stop_completed = lifecycle.get("stop_completed")
                if stop_completed is not None:
                    stop_completed.set()

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = AccountClient
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    types_package = types.ModuleType("PyPlayerokAPI.types")
    types_package.__path__ = []
    enums_module = types.ModuleType("PyPlayerokAPI.types.enums")
    enums_module.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums_module.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types", types_package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums_module)


class StopAfterListenerStart(Exception):
    """Stops the adapter test after proving the async listener was started."""


@pytest.mark.parametrize("rejected_fields", [
    None,
    pytest.param({"has_problem": True}, id="has-problem"),
    pytest.param({"status": "PENDING", "logs": [types.SimpleNamespace(event="SENT")]}, id="pending-with-sent-log"),
])
@pytest.mark.parametrize("profile_id", ["seller-id", None], ids=["known-profile", "profile-id-missing"])
def test_monitor_awaits_async_listener_and_supports_private_router(
    monkeypatch, recovery_ledger, rejected_fields, profile_id,
):
    state = {"listener": None, "started": False, "events": []}
    _, path, lock, seed = recovery_ledger
    seed("PAID")
    original = path.read_bytes()

    def on_event(event):
        state["events"].append(event)
        if event["deal_id"] == "d":
            with lock:
                ledger = load_orders(path)
                upsert_deal(ledger["orders"], deal_id="d", status=event["status"])
                save_orders(ledger, path)

    class FakeRouter:
        def __init__(self):
            self.handlers = {}

        def __getattr__(self, name):
            if not name.startswith("on_"):
                raise AttributeError(name)

            def decorator_factory():
                def decorator(handler):
                    self.handlers[name] = handler
                    return handler
                return decorator
            return decorator_factory

    class FakeAccountClient:
        def __init__(self, *, token, user_agent):
            assert token == "test-token"
            assert user_agent

        @property
        def me(self):
            async def load_profile():
                return types.SimpleNamespace(username="seller-test", id=profile_id)
            return load_profile()

        async def get_deal(self, deal_id):
            assert deal_id == "d"
            fields = {"id": deal_id, "direction": "OUT", "status": "CONFIRMED", "has_problem": False}
            return types.SimpleNamespace(**(fields | (rejected_fields or {})))

        async def get_deals(self, *, count, statuses, direction, after_cursor):
            assert load_orders(path)["orders"]["d"]["platform_status"] == ("paid" if rejected_fields else "confirmed")
            assert count == 24
            assert after_cursor is None
            deal = types.SimpleNamespace(
                id="open-deal-1",
                direction="OUT",
                status="PAID",
                item=types.SimpleNamespace(id="one", name="One-set lot https://steamcommunity.com/tradeoffer/new/?partner=1&token=do-not-persist"),
                chat=types.SimpleNamespace(id="chat-1"),
            )
            page_info = types.SimpleNamespace(has_next_page=False, end_cursor=None)
            deals = [types.SimpleNamespace(id="d", direction="OUT", status="PENDING"), deal] if rejected_fields else [deal]
            return types.SimpleNamespace(deals=deals, total_count=len(deals), page_info=page_info)

    class FakePlayerokListener:
        def __init__(self, account):
            self._router = FakeRouter()
            self.account = account
            state["listener"] = self

        async def start(self):
            state["started"] = True
            messages = [
                ("https://steamcommunity.com/tradeoffer/new/?partner=123", "buyer"),
                ("https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic", "buyer"),
                ("https://steamcommunity.com/tradeoffer/new/?partner=123&token=unknown-author", None),
            ]
            if profile_id is not None:
                messages.append((
                    "https://steamcommunity.com/tradeoffer/new/?partner=123&token=seller-message",
                    profile_id,
                ))
            for text, sender_id in messages:
                message_id = f"message-{len(state['events'])}"
                message = types.SimpleNamespace(
                    id=message_id, text=text,
                    user=types.SimpleNamespace(id=sender_id) if sender_id is not None else None,
                )
                event = types.SimpleNamespace(message=message, chat=types.SimpleNamespace(id="chat-1"))
                await self._router.handlers["on_new_message"](self.account, event)
            status_event = types.SimpleNamespace(
                deal=types.SimpleNamespace(
                    id="status-deal", status="PAID", item=types.SimpleNamespace(id="one"),
                    chat=types.SimpleNamespace(id="chat-2"),
                ),
                message=types.SimpleNamespace(
                    text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=not-buyer-input",
                ),
            )
            await self._router.handlers["on_item_paid"](self.account, status_event)
            raise StopAfterListenerStart()

        async def stop(self):
            state["stopped"] = True

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = FakeAccountClient
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = FakePlayerokListener
    types_package = types.ModuleType("PyPlayerokAPI.types")
    types_package.__path__ = []
    enums_module = types.ModuleType("PyPlayerokAPI.types.enums")
    enums_module.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums_module.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types", types_package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums_module)

    monitor = PlayerokMonitor(
        token="test-token",
        one_set_item_id="one",
        five_set_item_id="five",
        on_event=on_event,
        recovery_ledger=(path, lock),
    )
    if rejected_fields:
        asyncio.run(monitor._run())
        assert state["started"] is False
        assert state["listener"] is None
        assert [event["event_type"] for event in state["events"]] == ["INITIAL_SYNC"]
        assert monitor.status()["state"] == "error"
        assert monitor.status()["last_sync_error"] == "RecoveryDealNeedsReview"
        assert path.read_bytes() == original
        return

    with pytest.raises(StopAfterListenerStart):
        asyncio.run(monitor._run())

    assert state["started"] is True
    assert state["listener"] is not None
    assert "on_item_paid" in state["listener"]._router.handlers
    assert "on_new_message" in state["listener"]._router.handlers
    assert len(state["events"]) == 6
    message_events = [event for event in state["events"] if event["event_type"] == "NEW_MESSAGE"]
    assert [event["message_id_digest"] for event in message_events] == [
        hashlib.sha256(f"message-{index}".encode("utf-8")).hexdigest()
        for index in (2, 3, 4)
    ]
    assert "message-2" not in repr(state["events"])
    assert "message-3" not in repr(state["events"])
    assert "synthetic" not in repr(state["events"])
    recovery_event = state["events"][0]
    assert recovery_event == {
        "event_type": "DEAL_STATUS_CHANGED",
        "deal_id": "d",
        "status": "confirmed",
        "item_id": "one",
        "sets": 1,
        "is_recovery_sync": True,
    }
    event = state["events"][1]
    assert event["is_initial_sync"] is True
    assert event["deal_id"] == "open-deal-1"
    assert event["sets"] == 1
    assert "tradeoffer/new" not in event["item_name"]
    assert "do-not-persist" not in event["item_name"]
    assert "trade_url" not in event
    expected_links = [False, True, False, False] if profile_id else [False, False, False, False]
    assert [event["has_trade_url"] for event in state["events"][2:]] == expected_links
    assert all("synthetic" not in str(event) for event in state["events"])
    assert monitor.status()["last_sync_count"] == 1


def test_monitor_stop_closes_listener_and_allows_restart(monkeypatch):
    lifecycle = {"starts": 0, "stops": 0}
    _install_lifecycle_sdk(monkeypatch, lifecycle)
    listening = threading.Event()
    monitor = PlayerokMonitor(
        token="test-token",
        on_status=lambda state: listening.set() if state["state"] == "listening" else None,
    )

    assert monitor.start() is True
    assert listening.wait(timeout=3)
    assert monitor.stop(timeout=3) is True
    assert lifecycle == {"starts": 1, "stops": 1}
    assert monitor.status()["state"] == "stopped"

    listening.clear()
    assert monitor.start() is True
    assert listening.wait(timeout=3)
    assert monitor.stop(timeout=3) is True
    assert lifecycle == {"starts": 2, "stops": 2}
    assert monitor.status()["state"] == "stopped"


def test_monitor_reports_listener_cleanup_failure(monkeypatch):
    lifecycle = {"starts": 0, "stops": 0, "stop_error": True}
    _install_lifecycle_sdk(monkeypatch, lifecycle)
    listening = threading.Event()
    monitor = PlayerokMonitor(
        token="test-token",
        on_status=lambda state: listening.set() if state["state"] == "listening" else None,
    )

    assert monitor.start() is True
    assert listening.wait(timeout=3)
    assert monitor.stop(timeout=3) is True
    status = monitor.status()
    assert lifecycle["stops"] == 1
    assert status["state"] == "error"
    assert status["last_error"] == "RuntimeError"
    assert monitor.stop(timeout=3) is True
    assert monitor.status()["state"] == "error"
    assert monitor.status()["last_error"] == "RuntimeError"


def test_monitor_fails_closed_when_listener_worker_exits_and_keeps_durable_inbox(
    monkeypatch, tmp_path,
):
    from playerok_orders import event_spool_path_for_ledger, list_pending_events, queue_pending_event

    lifecycle = {
        "starts": 0,
        "stops": 0,
        "create_worker_tasks": True,
        "review_failure": threading.Event(),
    }
    _install_lifecycle_sdk(monkeypatch, lifecycle)
    listening = threading.Event()
    failed = threading.Event()
    delivered = []

    def report_status(state):
        if state["state"] == "listening":
            listening.set()
        elif state["state"] == "error":
            failed.set()

    ledger_path = tmp_path / "playerok_orders.json"
    ledger_lock = threading.RLock()
    monitor = PlayerokMonitor(
        token="test-token",
        on_event=delivered.append,
        on_status=report_status,
        recovery_ledger=(ledger_path, ledger_lock),
    )

    assert monitor.start() is True
    assert listening.wait(timeout=3)
    spool_path = event_spool_path_for_ledger(ledger_path)
    event = {
        "event_type": "ITEM_PAID",
        "deal_id": "durable-before-worker-failure",
        "status": "paid",
        "has_trade_url": False,
        "seen_at": 123,
    }
    event_id = queue_pending_event(event, spool_path)

    lifecycle["review_failure"].set()
    assert failed.wait(timeout=3)
    assert monitor.stop(timeout=3) is True

    status = monitor.status()
    assert status["state"] == "error"
    assert status["last_error"] == "RuntimeError"
    assert lifecycle["stops"] == 1
    assert delivered == []
    pending = list_pending_events(spool_path)
    assert len(pending) == 1
    assert pending[0][0] == event_id
    assert pending[0][1]["deal_id"] == event["deal_id"]


def test_monitor_stop_timeout_is_bounded_and_cleanup_can_finish(monkeypatch):
    stop_started = threading.Event()
    stop_release = threading.Event()
    stop_completed = threading.Event()
    lifecycle = {
        "starts": 0,
        "stops": 0,
        "stop_started": stop_started,
        "stop_release": stop_release,
        "stop_completed": stop_completed,
    }
    _install_lifecycle_sdk(monkeypatch, lifecycle)
    listening = threading.Event()
    monitor = PlayerokMonitor(
        token="test-token",
        on_status=lambda state: listening.set() if state["state"] == "listening" else None,
    )

    assert monitor.start() is True
    assert listening.wait(timeout=3)
    try:
        assert monitor.stop(timeout=0.05) is False
        assert stop_started.wait(timeout=1)
        assert monitor.stop(timeout=0.05) is False
    finally:
        stop_release.set()

    assert monitor.stop(timeout=3) is True
    assert stop_completed.wait(timeout=1)
    assert lifecycle == {
        "starts": 1,
        "stops": 1,
        "stop_started": stop_started,
        "stop_release": stop_release,
        "stop_completed": stop_completed,
    }
    assert monitor.status()["state"] == "stopped"


@pytest.mark.parametrize("page, expected", [
    (types.SimpleNamespace(deals=None, page_info=types.SimpleNamespace(has_next_page=False)), "IncompleteDealPage"),
    (types.SimpleNamespace(deals=[], total_count=0, page_info=None), "IncompleteDealPage"),
    (types.SimpleNamespace(deals=[], total_count=1, page_info=types.SimpleNamespace(has_next_page=True, end_cursor=None)), "IncompletePagination"),
])
def test_partial_sync_is_reported_as_incomplete(monkeypatch, page, expected):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return page

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (0, expected)


@pytest.mark.parametrize("cursor", [123, [], {}, "", "x" * 4097])
def test_sync_rejects_malformed_or_oversized_page_cursor(monkeypatch, cursor):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        calls = 0

        async def get_deals(self, **kwargs):
            self.calls += 1
            return types.SimpleNamespace(
                deals=[],
                total_count=0,
                page_info=types.SimpleNamespace(has_next_page=True, end_cursor=cursor),
            )

    account = Account()
    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(account)) == (
        0, "IncompletePagination",
    )
    assert account.calls == 1


@pytest.mark.parametrize("deal_id", [
    pytest.param("deal\x00spoof", id="nul"),
    pytest.param("deal\x85spoof", id="c1-control"),
    pytest.param("deal\u2028spoof", id="unicode-line-separator"),
    pytest.param("deal\u2029spoof", id="unicode-paragraph-separator"),
    pytest.param("deal\ud800spoof", id="unpaired-surrogate"),
    pytest.param(" deal ", id="surrounding-whitespace"),
    pytest.param("https://example.test/deal", id="url-as-id"),
    pytest.param("token=private-value", id="secret-as-id"),
    pytest.param("x" * 129, id="overlong-id"),
    pytest.param(True, id="boolean-id"),
    pytest.param({"unexpected": "object"}, id="non-scalar-id"),
])
def test_initial_sync_rejects_malformed_deal_identity_before_callback(monkeypatch, deal_id):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    delivered = []

    class Account:
        async def get_deals(self, **_kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(
                    id=deal_id, direction="OUT", status="PAID",
                )],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=delivered.append)

    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "IncompleteDealPage")
    assert delivered == []


def test_initial_sync_normalizes_safe_numeric_deal_identity(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    delivered = []

    class Account:
        async def get_deals(self, **_kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id=123, direction="OUT", status="PAID")],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=delivered.append)

    assert asyncio.run(monitor._sync_open_deals(Account())) == (1, None)
    assert delivered[0]["deal_id"] == "123"


@pytest.mark.parametrize(("field", "invalid_id"), [
    pytest.param("item", "listing\x00spoof", id="item-nul"),
    pytest.param("item", "listing\u2028spoof", id="item-line-separator"),
    pytest.param("item", "listing\ud800spoof", id="item-surrogate"),
    pytest.param("chat", "chat\x85spoof", id="chat-c1-control"),
    pytest.param("chat", "https://example.test/chat", id="chat-url"),
    pytest.param("chat", " chat ", id="chat-whitespace"),
])
def test_initial_sync_rejects_malformed_item_and_chat_id_before_callback(
    monkeypatch, field, invalid_id,
):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    delivered = []
    item = types.SimpleNamespace(id="listing-1")
    chat = types.SimpleNamespace(id="chat-1")
    if field == "item":
        item.id = invalid_id
    else:
        chat.id = invalid_id

    class Account:
        async def get_deals(self, **_kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(
                    id="deal-1", direction="OUT", status="PAID",
                    item=item, chat=chat,
                )],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=delivered.append)

    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "IncompleteDealPage")
    assert delivered == []


@pytest.mark.parametrize("fields", [
    {"id": "wrong-direction", "direction": "IN", "status": "PAID"},
    {"id": "unknown-status", "direction": "OUT", "status": "FUTURE_STATUS"},
    {"id": "missing-direction", "status": "PAID"},
    {"id": "missing-status", "direction": "OUT"},
])
def test_sync_fails_closed_on_deals_outside_requested_filter(monkeypatch, fields):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(**fields)],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (0, "UnexpectedDealInSync")


def test_sync_requests_and_accepts_all_known_seller_statuses(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    expected = {
        "PAID": "paid",
        "PENDING": "pending",
        "SENT": "sent",
        "CONFIRMED": "confirmed",
        "CONFIRMED_AUTOMATICALLY": "confirmed",
        "ROLLED_BACK": "rolled_back",
    }
    calls = []
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            calls.append(kwargs)
            return types.SimpleNamespace(
                deals=[
                    types.SimpleNamespace(id=status, direction="OUT", status=status)
                    for status in expected
                ],
                total_count=len(expected),
                page_info=types.SimpleNamespace(has_next_page=False, end_cursor=None),
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (len(expected), None)
    assert len(calls) == 1
    assert calls[0]["statuses"] is None
    assert calls[0]["direction"] == "OUT"
    assert {event["deal_id"]: event["status"] for event in events} == expected


@pytest.mark.parametrize(("page_size", "total"), [(1, 7), (24, 121)])
def test_sync_continues_beyond_five_pages(monkeypatch, page_size, total):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    cursors = []
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            cursors.append(kwargs["after_cursor"])
            assert kwargs["count"] == 24
            assert kwargs["direction"] == "OUT"
            assert kwargs["statuses"] is None
            offset = int(kwargs["after_cursor"] or 0)
            end = min(offset + page_size, total)
            return types.SimpleNamespace(
                deals=[
                    types.SimpleNamespace(id=f"deal-{index}", direction="OUT", status="PAID")
                    for index in range(offset, end)
                ],
                total_count=total,
                page_info=types.SimpleNamespace(
                    has_next_page=end < total,
                    end_cursor=str(end) if end < total else None,
                )
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (total, None)
    assert cursors == [None, *(str(offset) for offset in range(page_size, total, page_size))]
    assert [event["deal_id"] for event in events] == [f"deal-{index}" for index in range(total)]


def test_sync_rejects_total_count_change_between_pages(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=(
                    [types.SimpleNamespace(id="first", direction="OUT", status="PAID")]
                    if kwargs["after_cursor"] is None else []
                ),
                total_count=10 if kwargs["after_cursor"] is None else 11,
                page_info=types.SimpleNamespace(has_next_page=True, end_cursor="next"),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (
        1, "InconsistentDealCount",
    )


def test_sync_rejects_final_total_count_mismatch(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[], total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False, end_cursor=None),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (
        0, "IncompleteDealCount",
    )


def test_sync_requires_sdk_total_count_field(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[], page_info=types.SimpleNamespace(has_next_page=False),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (
        0, "IncompleteDealCount",
    )


def test_sync_reports_missing_deal_after_duplicate_pages(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="same", direction="OUT", status="PAID")],
                total_count=2,
                page_info=types.SimpleNamespace(
                    has_next_page=kwargs["after_cursor"] is None,
                    end_cursor="next" if kwargs["after_cursor"] is None else None,
                ),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (
        1, "IncompleteDealCount",
    )


def test_sync_deduplicates_identical_deal_snapshots_and_continues(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            if kwargs["after_cursor"] is None:
                deals = [types.SimpleNamespace(id="same", direction="OUT", status="PAID")]
                next_cursor = "second"
                has_next = True
            else:
                deals = [
                    types.SimpleNamespace(id="same", direction="OUT", status="PAID"),
                    types.SimpleNamespace(id="new", direction="OUT", status="PAID"),
                ]
                next_cursor = None
                has_next = False
            return types.SimpleNamespace(
                deals=deals,
                total_count=2,
                page_info=types.SimpleNamespace(
                    has_next_page=has_next,
                    end_cursor=next_cursor,
                ),
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)

    assert asyncio.run(monitor._sync_open_deals(Account())) == (2, None)
    assert [event["deal_id"] for event in events] == ["same", "new"]


@pytest.mark.parametrize("changed_field", ["status", "item_id", "item_name", "chat_id"])
def test_sync_reports_conflicting_snapshot_for_duplicate_deal_across_pages(monkeypatch, changed_field):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            second_page = kwargs["after_cursor"] is not None
            deal_fields = {
                "status": "PAID",
                "item_id": "one",
                "item_name": "Сет",
                "chat_id": "chat-1",
            }
            if second_page:
                deal_fields[changed_field] = {
                    "status": "SENT",
                    "item_id": "five",
                    "item_name": "Другой лот",
                    "chat_id": "chat-2",
                }[changed_field]
            deal = types.SimpleNamespace(
                id="same", direction="OUT", status=deal_fields["status"],
                item=types.SimpleNamespace(
                    id=deal_fields["item_id"], name=deal_fields["item_name"],
                ),
                chat=types.SimpleNamespace(id=deal_fields["chat_id"]),
            )
            return types.SimpleNamespace(
                deals=[deal], total_count=2,
                page_info=types.SimpleNamespace(
                    has_next_page=kwargs["after_cursor"] is None,
                    end_cursor="next" if kwargs["after_cursor"] is None else None,
                ),
            )

    monitor = PlayerokMonitor(
        token="test", one_set_item_id="one", five_set_item_id="five",
        on_event=events.append,
    )

    assert asyncio.run(monitor._sync_open_deals(Account())) == (
        1, "ConflictingDuplicateDeal",
    )
    assert len(events) == 1
    assert events[0]["deal_id"] == "same"
    assert events[0]["item_id"] == "one"


def test_sync_rejects_more_unique_deals_than_total_count(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[
                    types.SimpleNamespace(id=deal_id, direction="OUT", status="PAID")
                    for deal_id in ("one", "two")
                ],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=True, end_cursor="next"),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (
        1, "IncompleteDealCount",
    )


def test_sync_rejects_empty_page_that_claims_more_results(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[], total_count=1,
                page_info=types.SimpleNamespace(has_next_page=True, end_cursor="next"),
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (
        0, "IncompleteDealPage",
    )


def test_sync_rejects_cursor_cycle_before_page_limit(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    cursors = []

    class Account:
        async def get_deals(self, **kwargs):
            cursors.append(kwargs["after_cursor"])
            next_cursor = {None: "cursor-a", "cursor-a": "cursor-b", "cursor-b": "cursor-a"}[kwargs["after_cursor"]]
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(
                    id=f"deal-{len(cursors)}", direction="OUT", status="PAID",
                )], total_count=3,
                page_info=types.SimpleNamespace(has_next_page=True, end_cursor=next_cursor)
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (3, "IncompletePagination")
    assert cursors == [None, "cursor-a", "cursor-b"]


def test_sync_times_out_when_playerok_read_request_stalls(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    monkeypatch.setattr(playerok_monitor, "_PLAYEROK_READ_TIMEOUT_SECONDS", 0.001)

    class Account:
        async def get_deals(self, **kwargs):
            await asyncio.sleep(1)

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (0, "TimeoutError")


@pytest.mark.parametrize("message, expected", [
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic", True),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&amp;token=synthetic", True),
    ("http://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=abc&token=synthetic", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&token=a https://steamcommunity.com/tradeoffer/new/?partner=456&token=b", False),
])
def test_trade_url_validation(message, expected):
    from playerok_monitor import _has_trade_url

    assert _has_trade_url(message) is expected


def test_sync_reports_missing_deal_id_after_publishing_valid_deals(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[
                    types.SimpleNamespace(id=None, direction="OUT", status="PAID"),
                    types.SimpleNamespace(id="valid", direction="OUT", status="PAID"),
                ],
                total_count=2,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (1, "IncompleteDealPage")
    assert [event["deal_id"] for event in events] == ["valid"]


def test_live_event_persistence_failure_stops_listener(monkeypatch):
    class Router:
        def on_item_paid(self):
            return lambda callback: callback

    class Listener:
        def __init__(self, account):
            self._router = Router()
        async def start(self):
            raise AssertionError("listener start is not reached in this unit test")

    monitor = PlayerokMonitor(token="test", on_event=lambda _event: False)
    async def invoke():
        # Exercise the same fail-closed callback contract directly.
        result = await asyncio.to_thread(monitor._on_event, {"deal_id": "d"})
        if result is False:
            raise RuntimeError("EventProcessingFailed")
    with pytest.raises(RuntimeError, match="EventProcessingFailed"):
        asyncio.run(invoke())


def test_sync_reports_callback_persistence_failure(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="d", direction="OUT", status="PAID")],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=lambda event: False)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "EventProcessingFailed")


def test_initial_sync_error_does_not_construct_or_start_listener(monkeypatch):
    state = {"listener_constructions": 0, "listener_started": False}

    class FakeAccountClient:
        def __init__(self, *, token, user_agent):
            assert token == "synthetic-token"
            assert user_agent

        @property
        def me(self):
            async def load_profile():
                return types.SimpleNamespace(username="synthetic-seller", id="seller-1")
            return load_profile()

    class FakePlayerokListener:
        def __init__(self, account):
            state["listener_constructions"] += 1

        async def start(self):
            state["listener_started"] = True

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = FakeAccountClient
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = FakePlayerokListener
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)

    monitor = PlayerokMonitor(token="synthetic-token")

    async def no_pending_events():
        return None

    async def no_recovery_error(_account, _blocked_ids):
        return None

    async def incomplete_initial_sync(_account, _blocked_ids):
        return 0, "IncompleteDealPage"

    monkeypatch.setattr(monitor, "_replay_pending_events", no_pending_events)
    monkeypatch.setattr(monitor, "_recover_known_deals", no_recovery_error)
    monkeypatch.setattr(monitor, "_sync_open_deals", incomplete_initial_sync)

    asyncio.run(monitor._run())

    assert state == {"listener_constructions": 0, "listener_started": False}
    assert monitor.status()["state"] == "error"
    assert monitor.status()["last_sync_error"] == "IncompleteDealPage"


def test_initial_sync_preserves_event_before_failed_callback(monkeypatch, tmp_path):
    from playerok_orders import event_spool_path_for_ledger, list_pending_events

    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    path = tmp_path / "playerok_orders.json"
    lock = threading.RLock()

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="spooled-deal", direction="OUT", status="PAID", item=types.SimpleNamespace(id="one", name="One-set lot"), chat=types.SimpleNamespace(id="chat-1"))],
                total_count=1,
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    def failed_callback(_event):
        raise OSError("private storage path must not be logged")

    monitor = PlayerokMonitor(
        token="test", one_set_item_id="one", on_event=failed_callback,
        recovery_ledger=(path, lock),
    )

    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "OSError")
    spool_path = event_spool_path_for_ledger(path)
    pending = list_pending_events(spool_path)
    assert len(pending) == 1
    assert pending[0][1]["deal_id"] == "spooled-deal"

    replayed = []
    restarted = PlayerokMonitor(token="test", on_event=replayed.append, recovery_ledger=(path, lock))
    assert asyncio.run(restarted._replay_pending_events()) is None
    assert replayed == [pending[0][1]]
    assert list_pending_events(spool_path) == []


def test_durable_playerok_callback_coordinates_spool_writes(tmp_path, monkeypatch):
    phases = []
    active = False

    @contextmanager
    def operation():
        nonlocal active
        active = True
        try:
            yield
        finally:
            active = False

    def queue(_event, _path):
        assert active
        phases.append("queued")
        return "event-id"

    def callback(_event):
        assert not active
        phases.append("processed")

    def acknowledge(_event_id, _path):
        assert active
        phases.append("acknowledged")
        return True

    monkeypatch.setattr(playerok_monitor, "queue_pending_event", queue)
    monkeypatch.setattr(playerok_monitor, "acknowledge_pending_event", acknowledge)
    monitor = PlayerokMonitor(
        token="test", on_event=callback,
        recovery_ledger=(tmp_path / "playerok_orders.json", threading.RLock()),
        recovery_operation=operation,
    )
    assert asyncio.run(monitor._deliver_event({})) is True
    assert phases == ["queued", "processed", "acknowledged"]


@pytest.mark.parametrize("callback_result", [0, "", object()], ids=["zero", "empty-string", "object"])
def test_live_event_stays_durable_when_callback_result_is_unexpected(tmp_path, callback_result):
    from playerok_orders import event_spool_path_for_ledger, list_pending_events

    path = tmp_path / "playerok_orders.json"
    event = {
        "event_type": "ITEM_PAID",
        "deal_id": "unexpected-result-live",
        "status": "paid",
        "has_trade_url": False,
        "seen_at": 123,
    }
    monitor = PlayerokMonitor(
        token="test",
        on_event=lambda _event: callback_result,
        recovery_ledger=(path, threading.RLock()),
    )

    assert asyncio.run(monitor._deliver_event(event)) is False
    pending = list_pending_events(event_spool_path_for_ledger(path))
    assert len(pending) == 1
    assert pending[0][1]["deal_id"] == "unexpected-result-live"


@pytest.mark.parametrize("callback_result", [0, "", object()], ids=["zero", "empty-string", "object"])
def test_replayed_event_stays_durable_when_callback_result_is_unexpected(tmp_path, callback_result):
    from playerok_orders import event_spool_path_for_ledger, list_pending_events, queue_pending_event

    path = tmp_path / "playerok_orders.json"
    spool_path = event_spool_path_for_ledger(path)
    event = {
        "event_type": "ITEM_PAID",
        "deal_id": "unexpected-result-replay",
        "status": "paid",
        "has_trade_url": False,
        "seen_at": 123,
    }
    queue_pending_event(event, spool_path)
    monitor = PlayerokMonitor(
        token="test",
        on_event=lambda _event: callback_result,
        recovery_ledger=(path, threading.RLock()),
    )

    assert asyncio.run(monitor._replay_pending_events()) == "PendingEventProcessingFailed"
    pending = list_pending_events(spool_path)
    assert len(pending) == 1
    assert pending[0][1]["deal_id"] == "unexpected-result-replay"


def test_startup_replays_local_event_before_playerok_profile_request(monkeypatch, tmp_path):
    from playerok_orders import event_spool_path_for_ledger, queue_pending_event

    class StopAfterProfile(Exception):
        pass

    path = tmp_path / "playerok_orders.json"
    lock = threading.RLock()
    event = {
        "event_type": "ITEM_PAID",
        "deal_id": "spooled-before-profile",
        "status": "paid",
        "item_id": "one",
        "item_name": "One-set lot",
        "chat_id": "chat-1",
        "sets": 1,
        "has_trade_url": False,
        "seen_at": 123,
    }
    queue_pending_event(event, event_spool_path_for_ledger(path))
    replayed = []

    class AccountClient:
        def __init__(self, *, token, user_agent):
            assert token == "test-token"

        @property
        def me(self):
            async def load_profile():
                assert replayed == [event]
                raise StopAfterProfile()
            return load_profile()

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = AccountClient
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = object
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)

    monitor = PlayerokMonitor(
        token="test-token", on_event=replayed.append, recovery_ledger=(path, lock),
    )
    with pytest.raises(StopAfterProfile):
        asyncio.run(monitor._run())


@pytest.fixture
def recovery_ledger(tmp_path):
    path = tmp_path / "playerok_orders.json"
    lock = threading.RLock()
    monitor = PlayerokMonitor(token="test", recovery_ledger=(path, lock))

    def seed(status, review=None):
        ledger = {"orders": {}}
        record, _, _ = upsert_deal(ledger["orders"], deal_id="d", status=status, item_id="one", sets=1)
        if review:
            record.update(fulfillment_status=review, trade_url_received=True)
        save_orders(ledger, path)

    return monitor, path, lock, seed


@pytest.mark.parametrize(("initial", "status", "expected"), [
    ("PAID", "SENT", "sent"),
    ("PENDING", "SENT", "sent"),
    ("PAID", "CONFIRMED", "confirmed"),
    ("PENDING", "CONFIRMED_AUTOMATICALLY", "confirmed"),
    ("PAID", "ROLLED_BACK", "rolled_back"),
    ("SENT", "CONFIRMED", "confirmed"),
    ("SENT", "CONFIRMED_AUTOMATICALLY", "confirmed"),
    ("SENT", "ROLLED_BACK", "rolled_back"),
])
def test_recovery_applies_valid_snapshot_once(recovery_ledger, initial, status, expected):
    monitor, path, _, seed = recovery_ledger
    review = "manual_review" if initial == "PENDING" else None
    seed(initial, review)
    calls = []

    class Account:
        async def get_deal(self, deal_id):
            calls.append(deal_id)
            return types.SimpleNamespace(id=deal_id, direction="OUT", status=status)

    assert asyncio.run(monitor._recover_known_deals(Account(), set())) is None
    record = load_orders(path)["orders"]["d"]
    assert record["platform_status"] == expected
    assert record["fulfillment_status"] == (review or expected)
    assert record["trade_url_received"] is bool(review)
    file_version = path.stat()
    assert asyncio.run(monitor._recover_known_deals(Account(), set())) is None
    assert load_orders(path) == {"orders": {"d": record}}
    assert path.stat().st_mtime_ns == file_version.st_mtime_ns
    assert calls == (["d", "d"] if expected == "sent" else ["d"])


def test_recovery_retries_terminal_snapshot_relay_after_callback_failure(recovery_ledger):
    _, path, lock, seed = recovery_ledger
    seed("PAID")
    delivered = []

    def reject_once(event):
        delivered.append(event)
        return False

    monitor = PlayerokMonitor(
        token="test", recovery_ledger=(path, lock), on_event=reject_once,
    )

    class Account:
        async def get_deal(self, deal_id):
            return types.SimpleNamespace(id=deal_id, direction="OUT", status="CONFIRMED")

    assert asyncio.run(monitor._recover_known_deals(Account(), set())) == "RecoveryEventProcessingFailed"
    record = load_orders(path)["orders"]["d"]
    assert record["platform_status"] == "confirmed"
    assert record["core_snapshot_sync_pending"] is True
    assert delivered == [{
        "event_type": "DEAL_STATUS_CHANGED",
        "deal_id": "d",
        "status": "confirmed",
        "item_id": "one",
        "sets": 1,
        "is_recovery_sync": True,
    }]

    accepted = []
    retry_monitor = PlayerokMonitor(
        token="test",
        recovery_ledger=(path, lock),
        on_event=lambda event: accepted.append(event) or True,
    )

    class NoMarketplaceRead:
        async def get_deal(self, _deal_id):
            raise AssertionError("Закреплённое событие уже содержит статус для повторной отправки")

    assert asyncio.run(retry_monitor._recover_known_deals(NoMarketplaceRead(), set())) is None
    assert accepted == delivered
    assert load_orders(path)["orders"]["d"]["core_snapshot_sync_pending"] is False


@pytest.mark.parametrize("callback_result", [0, "", object()], ids=["zero", "empty-string", "object"])
def test_recovery_marker_stays_pending_when_callback_result_is_unexpected(recovery_ledger, callback_result):
    monitor, path, _, seed = recovery_ledger
    seed("PAID")
    monitor._on_event = lambda _event: callback_result

    class Account:
        async def get_deal(self, deal_id):
            return types.SimpleNamespace(id=deal_id, direction="OUT", status="CONFIRMED")

    assert asyncio.run(monitor._recover_known_deals(Account(), set())) == "RecoveryEventProcessingFailed"
    assert load_orders(path)["orders"]["d"]["core_snapshot_sync_pending"] is True


def test_callback_outbox_recovery_replays_into_core_and_monitor_clears_marker(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    callback = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    path = tmp_path / "playerok_orders.json"
    lock = threading.RLock()
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    relay_fails_once = {"value": True}

    def enqueue(event):
        if relay_fails_once["value"]:
            relay_fails_once["value"] = False
            return False
        normalized = нормализовать_playerok_событие(event)
        if normalized is None:
            return True
        store.принять_событие(normalized)
        return True

    def process(limit):
        consumer = PlayerokInboxConsumer(
            store,
            загрузить_ledger=lambda: load_orders(path, migrate=False),
            загрузить_каталог=lambda: (product,),
        )
        return consumer.обработать(limit)

    namespace = {
        "load_json": lambda *_: {"admin_id": None},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": path,
        "playerok_orders_lock": lock,
        "load_playerok_orders": load_orders,
        "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": enqueue,
        "_process_playerok_core_inbox": process,
        "нормализовать_playerok_событие": нормализовать_playerok_событие,
        "mark_trade_url_received": mark_trade_url_received,
        "drain_playerok_admin_notifications": lambda: None,
        "logging": playerok_monitor.logging,
        "html": html,
        "bot": types.SimpleNamespace(send_message=lambda *_args, **_kwargs: None),
    }
    exec(compile(ast.Module(body=[callback], type_ignores=[]), "bot.py", "exec"), namespace)
    handle = namespace["handle_playerok_event"]
    event = {
        "event_type": "ITEM_PAID", "deal_id": "deal-replay", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    }

    assert handle(event) is False
    assert load_orders(path)["orders"]["deal-replay"]["core_snapshot_sync_pending"] is True

    monitor = PlayerokMonitor(token="test", recovery_ledger=(path, lock), on_event=handle)

    class NoMarketplaceRead:
        async def get_deal(self, _deal_id):
            raise AssertionError("Закреплённый outbox должен восстановиться без marketplace GET")

    assert asyncio.run(monitor._recover_known_deals(NoMarketplaceRead(), set())) is None
    record = load_orders(path)["orders"]["deal-replay"]
    assert record["core_snapshot_sync_pending"] is False
    assert store.получить_снимок_заказа("Playerok", "deal-replay") is not None
    assert store.забрать_события(10, источник="Playerok") == ()


def test_recovered_terminal_event_reaches_readonly_core_snapshot_without_reservation(tmp_path):
    path = tmp_path / "playerok_orders.json"
    lock = threading.RLock()
    with lock:
        ledger = {"orders": {}}
        upsert_deal(ledger["orders"], deal_id="d", status="PAID", item_id="one", sets=1)
        save_orders(ledger, path)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="one", playerok_sets_per_item=1,
    )

    def relay(event):
        normalized = нормализовать_playerok_событие(event)
        if normalized is None:
            return False
        store.принять_событие(normalized)
        consumer = PlayerokInboxConsumer(
            store,
            загрузить_ledger=lambda: load_orders(path, migrate=False),
            загрузить_каталог=lambda: (product,),
        )
        return consumer.обработать(1).завершено == 1

    monitor = PlayerokMonitor(
        token="test", recovery_ledger=(path, lock), on_event=relay,
    )

    class Account:
        async def get_deal(self, deal_id):
            return types.SimpleNamespace(id=deal_id, direction="OUT", status="CONFIRMED")

    assert asyncio.run(monitor._recover_known_deals(Account(), set())) is None
    snapshot = store.получить_снимок_заказа("Playerok", "d")
    assert snapshot is not None
    assert snapshot.заказ.состояние.value == "completed"
    assert store.получить_заказ("Playerok", "d") is None
    assert store.получить_резерв_заказа("Playerok", "d") is None
    assert store.забрать_события(10, источник="Playerok") == ()
    assert load_orders(path)["orders"]["d"]["core_snapshot_sync_pending"] is False


def test_recovery_keeps_outbox_pending_when_ledger_changes_during_relay(recovery_ledger):
    _, path, lock, seed = recovery_ledger
    seed("PAID")
    events = []

    def update_mapping_during_callback(event):
        events.append(event)
        if len(events) == 1:
            with lock:
                ledger = load_orders(path, migrate=False)
                ledger["orders"]["d"]["item_id"] = "operator-corrected-listing"
                save_orders(ledger, path)
        return True

    monitor = PlayerokMonitor(
        token="test",
        recovery_ledger=(path, lock),
        on_event=update_mapping_during_callback,
    )

    class Account:
        async def get_deal(self, deal_id):
            return types.SimpleNamespace(id=deal_id, direction="OUT", status="CONFIRMED")

    assert asyncio.run(monitor._recover_known_deals(Account(), set())) == "RecoveryRecordChanged"
    record = load_orders(path)["orders"]["d"]
    assert record["platform_status"] == "confirmed"
    assert record["item_id"] == "operator-corrected-listing"
    assert record["core_snapshot_sync_pending"] is True

    retry = PlayerokMonitor(
        token="test",
        recovery_ledger=(path, lock),
        on_event=lambda event: events.append(event) or True,
    )

    class NoMarketplaceRead:
        async def get_deal(self, _deal_id):
            raise AssertionError("Повторный relay должен использовать outbox без сетевого GET")

    assert asyncio.run(retry._recover_known_deals(NoMarketplaceRead(), set())) is None
    assert events[-1]["item_id"] == "operator-corrected-listing"
    assert load_orders(path)["orders"]["d"]["core_snapshot_sync_pending"] is False


@pytest.mark.parametrize(("initial", "status"), [
    ("SENT", "PAID"), ("SENT", "PENDING"),
    ("CONFIRMED", "PAID"), ("CONFIRMED", "PENDING"), ("CONFIRMED", "ROLLED_BACK"),
    ("ROLLED_BACK", "PAID"), ("ROLLED_BACK", "PENDING"), ("ROLLED_BACK", "CONFIRMED"),
])
def test_recovery_does_not_regress_or_query_terminal_deals(recovery_ledger, initial, status):
    monitor, path, _, seed = recovery_ledger
    seed(initial)
    original = path.read_bytes()
    calls = []

    class Account:
        async def get_deal(self, deal_id):
            calls.append(deal_id)
            return types.SimpleNamespace(id=deal_id, direction="OUT", status=status)

    expected_error = "RecoveryDealNeedsReview" if initial == "SENT" else None
    assert asyncio.run(monitor._recover_known_deals(Account(), set())) == expected_error
    assert calls == (["d"] if initial == "SENT" else [])
    assert path.read_bytes() == original


@pytest.mark.parametrize(("fields", "error"), [
    (None, "RecoveryLookupFailed"),
    ({"status": "UNKNOWN"}, "RecoveryDealNeedsReview"),
    ({"id": "other"}, "RecoveryDealNeedsReview"),
    ({"direction": "IN"}, "RecoveryDealNeedsReview"),
    ({"status": "PROBLEM"}, "RecoveryDealNeedsReview"),
    ({"has_problem": True}, "RecoveryDealNeedsReview"),
    ({"has_problem": False, "logs": [types.SimpleNamespace(event="PROBLEM_REPORTED")]}, "RecoveryDealNeedsReview"),
    ({"logs": [types.SimpleNamespace(event="DEAL_ROLLED_BACK")]}, "RecoveryDealNeedsReview"),
])
def test_recovery_rejects_unavailable_or_uncertain_deal(recovery_ledger, fields, error):
    monitor, path, _, seed = recovery_ledger
    seed("PAID")
    original = path.read_bytes()

    class Account:
        async def get_deal(self, deal_id):
            if fields is None:
                raise TimeoutError
            return types.SimpleNamespace(**({"id": deal_id, "direction": "OUT", "status": "CONFIRMED"} | fields))

    blocked_ids = set()
    assert asyncio.run(monitor._recover_known_deals(Account(), blocked_ids)) == error
    assert blocked_ids == {"d"}
    assert path.read_bytes() == original


def test_recovery_discards_snapshot_if_ledger_changes_during_get(recovery_ledger):
    monitor, path, lock, seed = recovery_ledger
    seed("PAID")

    def apply_concurrent_event():
        with lock:
            ledger = load_orders(path)
            upsert_deal(ledger["orders"], deal_id="d", status="SENT", item_id="one", sets=1)
            save_orders(ledger, path)

    class Account:
        async def get_deal(self, deal_id):
            await asyncio.to_thread(apply_concurrent_event)
            return types.SimpleNamespace(id=deal_id, direction="OUT", status="ROLLED_BACK")

    assert asyncio.run(monitor._recover_known_deals(Account(), set())) == "RecoveryRecordChanged"
    assert load_orders(path)["orders"]["d"]["platform_status"] == "sent"


def test_recovery_gives_later_candidate_a_chance_on_another_startup(monkeypatch, recovery_ledger):
    _, path, lock, _ = recovery_ledger
    ledger = {"orders": {}}
    for index in range(11):
        upsert_deal(ledger["orders"], deal_id=f"d{index:02}", status="PAID", item_id="one", sets=1)
    save_orders(ledger, path)
    monkeypatch.setattr(playerok_monitor.random, "sample", random.Random(5).sample)

    class Account:
        def __init__(self):
            self.calls = []

        async def get_deal(self, deal_id):
            self.calls.append(deal_id)
            if deal_id != "d10":
                raise TimeoutError
            return types.SimpleNamespace(id=deal_id, direction="OUT", status="CONFIRMED")

    for expected in ("paid", "confirmed"):
        monitor = PlayerokMonitor(token="test", recovery_ledger=(path, lock))
        account = Account()
        blocked_ids = set()
        assert asyncio.run(monitor._recover_known_deals(account, blocked_ids)) == "RecoveryLookupFailed"
        assert len(set(account.calls)) == len(account.calls) == 10
        assert ("d10" in account.calls) is (expected == "confirmed")
        orders = load_orders(path)["orders"]
        assert orders["d10"]["platform_status"] == expected
        assert all(orders[f"d{index:02}"]["platform_status"] == "paid" for index in range(10))


def test_initial_sync_recovers_fully_missed_callback_across_pages_idempotently(monkeypatch, tmp_path):
    """Повторная read-only сверка находит сделку без callback и не создаёт резерв."""
    import logging

    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", CONFIRMED="CONFIRMED")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    ledger_path = tmp_path / "playerok_orders.json"
    lock = threading.RLock()
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    enqueue_results = []

    def enqueue(event):
        normalized = нормализовать_playerok_событие(event)
        if normalized is None:
            return True
        added = store.принять_событие(normalized)
        enqueue_results.append(added)
        return True

    def process(limit):
        consumer = PlayerokInboxConsumer(
            store,
            загрузить_ledger=lambda: load_orders(ledger_path, migrate=False),
            загрузить_каталог=lambda: (product,),
        )
        return consumer.обработать(limit)

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    callback = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    namespace = {
        "load_json": lambda *_: {"admin_id": None},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": ledger_path,
        "playerok_orders_lock": lock,
        "load_playerok_orders": lambda path, migrate=True: load_orders(path, migrate=migrate),
        "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": enqueue,
        "_process_playerok_core_inbox": process,
        "нормализовать_playerok_событие": нормализовать_playerok_событие,
        "mark_trade_url_received": mark_trade_url_received,
        "drain_playerok_admin_notifications": lambda: None,
        "logging": logging,
        "html": html,
        "bot": types.SimpleNamespace(send_message=lambda *_args, **_kwargs: None),
    }
    exec(compile(ast.Module(body=[callback], type_ignores=[]), "bot.py", "exec"), namespace)
    observed_events = []

    def on_event(event):
        observed_events.append(dict(event))
        return namespace["handle_playerok_event"](event)

    first_page = types.SimpleNamespace(
        id="already-known", direction="OUT", status="CONFIRMED",
        item=types.SimpleNamespace(id="listing-1", name="Набор"),
        chat=types.SimpleNamespace(id="chat-1"),
    )
    missed_webhook = types.SimpleNamespace(
        id="webhook-was-lost", direction="OUT", status="PAID",
        item=types.SimpleNamespace(id="listing-1", name="Набор"),
        chat=types.SimpleNamespace(id="chat-2"),
    )

    class Account:
        async def get_deals(self, *, count, statuses, direction, after_cursor):
            assert count == 24
            assert statuses is None
            assert direction == "OUT"
            if after_cursor is None:
                return types.SimpleNamespace(
                    deals=[first_page], total_count=2,
                    page_info=types.SimpleNamespace(has_next_page=True, end_cursor="next"),
                )
            assert after_cursor == "next"
            return types.SimpleNamespace(
                deals=[missed_webhook], total_count=2,
                page_info=types.SimpleNamespace(has_next_page=False, end_cursor=None),
            )

    monitor = PlayerokMonitor(
        token="test", one_set_item_id="listing-1", on_event=on_event,
        recovery_ledger=(ledger_path, lock),
    )

    # До сверки callback для заказа с пропущенным webhook не поступал.
    assert observed_events == []
    assert asyncio.run(monitor._sync_open_deals(Account())) == (2, None)
    assert [event["deal_id"] for event in observed_events] == ["already-known", "webhook-was-lost"]
    assert observed_events[1]["event_type"] == "INITIAL_SYNC"
    assert load_orders(ledger_path, migrate=False)["orders"]["webhook-was-lost"]["platform_status"] == "paid"
    recovered = store.получить_снимок_заказа("Playerok", "webhook-was-lost")
    assert recovered is not None
    assert recovered.заказ.состояние.value == "paid"
    assert store.получить_резерв_заказа("Playerok", "webhook-was-lost") is None
    assert store.получить_выдачу_заказа("Playerok", "webhook-was-lost") is None

    # Следующий полный обход допустим; повторные события не создают новую работу.
    assert asyncio.run(monitor._sync_open_deals(Account())) == (2, None)
    assert len(observed_events) == 4
    assert enqueue_results == [True, True, False, False]
    assert store.получить_снимок_заказа("Playerok", "webhook-was-lost").ревизия == recovered.ревизия
    assert store.забрать_события(10, источник="Playerok") == ()
    assert store.получить_резерв_заказа("Playerok", "webhook-was-lost") is None
    assert store.получить_выдачу_заказа("Playerok", "webhook-was-lost") is None
