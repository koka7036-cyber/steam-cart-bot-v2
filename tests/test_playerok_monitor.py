"""No-network contract tests for the optional Playerok adapter."""
import asyncio
import sys
import types
import pytest

from playerok_monitor import PlayerokMonitor


class StopAfterListenerStart(Exception):
    """Stops the adapter test after proving the async listener was started."""


def test_monitor_awaits_async_listener_and_supports_private_router(monkeypatch):
    state = {"listener": None, "started": False, "events": []}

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
                return types.SimpleNamespace(username="seller-test", id="seller-id")
            return load_profile()

        async def get_deals(self, *, count, statuses, direction, after_cursor):
            assert count == 24
            assert after_cursor is None
            deal = types.SimpleNamespace(
                id="open-deal-1",
                status="PAID",
                item=types.SimpleNamespace(id="one", name="One-set lot https://steamcommunity.com/tradeoffer/new/?partner=1&token=do-not-persist"),
                chat=types.SimpleNamespace(id="chat-1"),
            )
            page_info = types.SimpleNamespace(has_next_page=False, end_cursor=None)
            return types.SimpleNamespace(deals=[deal], page_info=page_info)

    class FakePlayerokListener:
        def __init__(self, account):
            self._router = FakeRouter()
            self.account = account
            state["listener"] = self

        async def start(self):
            state["started"] = True
            for text in (
                "https://steamcommunity.com/tradeoffer/new/?partner=123",
                "https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
            ):
                message = types.SimpleNamespace(text=text, user=types.SimpleNamespace(id="buyer"))
                event = types.SimpleNamespace(message=message, chat=types.SimpleNamespace(id="chat-1"))
                await self._router.handlers["on_new_message"](self.account, event)
            raise StopAfterListenerStart()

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
        on_event=state["events"].append,
    )
    with pytest.raises(StopAfterListenerStart):
        asyncio.run(monitor._run())

    assert state["started"] is True
    assert state["listener"] is not None
    assert "on_item_paid" in state["listener"]._router.handlers
    assert "on_new_message" in state["listener"]._router.handlers
    assert len(state["events"]) == 3
    event = state["events"][0]
    assert event["is_initial_sync"] is True
    assert event["deal_id"] == "open-deal-1"
    assert event["sets"] == 1
    assert "tradeoffer/new" not in event["item_name"]
    assert "do-not-persist" not in event["item_name"]
    assert "trade_url" not in event
    assert [event["has_trade_url"] for event in state["events"][1:]] == [False, True]
    assert all("synthetic" not in str(event) for event in state["events"])
    assert monitor.status()["last_sync_count"] == 1


@pytest.mark.parametrize("page, expected", [
    (types.SimpleNamespace(deals=None, page_info=types.SimpleNamespace(has_next_page=False)), "IncompleteDealPage"),
    (types.SimpleNamespace(deals=[], page_info=None), "IncompleteDealPage"),
    (types.SimpleNamespace(deals=[], page_info=types.SimpleNamespace(has_next_page=True, end_cursor=None)), "IncompletePagination"),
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


def test_sync_reports_when_five_page_limit_is_reached(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            cursor = int(kwargs["after_cursor"] or 0) + 1
            return types.SimpleNamespace(
                deals=[], page_info=types.SimpleNamespace(has_next_page=True, end_cursor=str(cursor))
            )

    assert asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(Account())) == (0, "SyncPageLimitReached")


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
                deals=[types.SimpleNamespace(id=None), types.SimpleNamespace(id="valid", status="PAID")],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (1, "IncompleteDealPage")
    assert [event["deal_id"] for event in events] == ["valid"]


def test_sync_reports_callback_persistence_failure(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="d", status="PAID")],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=lambda event: False)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "EventProcessingFailed")


def test_startup_sync_failure_blocks_listener_start(monkeypatch):
    state = {"started": False}

    class FakeAccountClient:
        def __init__(self, *, token, user_agent):
            pass

        @property
        def me(self):
            async def load_profile():
                return types.SimpleNamespace(username="seller-test", id="seller-id")
            return load_profile()

        async def get_deals(self, **kwargs):
            raise RuntimeError("synthetic sync failure")

    class FakePlayerokListener:
        def __init__(self, account):
            self.router = types.SimpleNamespace()

        async def start(self):
            state["started"] = True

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

    monitor = PlayerokMonitor(token="test-token")
    asyncio.run(monitor._run())

    assert state["started"] is False
    assert monitor.status()["state"] == "error"
    assert monitor.status()["last_sync_error"] == "RuntimeError"
