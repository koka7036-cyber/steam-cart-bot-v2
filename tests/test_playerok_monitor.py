"""No-network contract tests for the optional Playerok adapter."""
import asyncio
import sys
import types
import pytest

from playerok_monitor import PlayerokMonitor


class StopAfterListenerStart(Exception):
    """Stops the adapter test after proving the async listener was started."""


def test_monitor_awaits_async_listener_and_supports_private_router(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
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
            for sender in (None, types.SimpleNamespace(id="seller-id")):
                message = types.SimpleNamespace(
                    text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
                    user=sender,
                )
                await self._router.handlers["on_new_message"](
                    self.account, types.SimpleNamespace(message=message, chat=types.SimpleNamespace(id="chat-1"))
                )
            return

    async def stop_after_sync(_):
        raise StopAfterListenerStart()

    monkeypatch.setattr("playerok_monitor.asyncio.sleep", stop_after_sync)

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
    event = state["events"][2]
    assert event["is_initial_sync"] is True
    assert event["deal_id"] == "open-deal-1"
    assert event["sets"] == 1
    assert "tradeoffer/new" not in event["item_name"]
    assert "do-not-persist" not in event["item_name"]
    assert "trade_url" not in event
    assert [event["has_trade_url"] for event in state["events"][:2]] == [False, True]
    assert all("synthetic" not in str(event) for event in state["events"])
    assert monitor.status()["last_sync_count"] == 1
    assert monitor.status()["last_event_error"] == "SenderUnavailable"


@pytest.mark.parametrize("page, expected", [
    (types.SimpleNamespace(deals=None, page_info=types.SimpleNamespace(has_next_page=False)), "IncompleteDealPage"),
    (types.SimpleNamespace(deals={}, page_info=types.SimpleNamespace(has_next_page=False)), "IncompleteDealPage"),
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


def test_sync_marks_paid_deal_with_problem_as_problem(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="d", status="PAID", has_problem=True)],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (1, None)
    assert events[0]["status"] == "problem"


@pytest.mark.parametrize("event_type,status,has_problem,expected", [
    ("DEAL_HAS_PROBLEM", "PAID", True, "problem"),
    ("DEAL_PROBLEM_RESOLVED", "PAID", False, "problem_resolved"),
    ("DEAL_PROBLEM_RESOLVED", "PAID", True, "problem"),
    ("DEAL_STATUS_CHANGED", "CONFIRMED", True, "confirmed"),
])
def test_deal_problem_flag_and_events_take_precedence(event_type, status, has_problem, expected):
    from playerok_monitor import _deal_status

    deal = types.SimpleNamespace(status=status, has_problem=has_problem)
    assert _deal_status(deal, event_type) == expected


def test_listener_starts_before_sync_and_periodic_sync_reports_recovery(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    calls = []
    statuses = []
    events = []

    class Router:
        def __getattr__(self, name):
            if not name.startswith("on_"):
                raise AttributeError(name)
            return lambda: lambda callback: callback

    class Account:
        def __init__(self, **kwargs):
            pass

        @property
        def me(self):
            async def profile():
                return types.SimpleNamespace(username="seller", id="seller")
            return profile()

        async def get_deals(self, **kwargs):
            calls.append("sync")
            if calls.count("sync") == 1:
                raise OSError("private error details")
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="d", status="PAID")],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    class Listener:
        def __init__(self, account):
            self._router = Router()

        async def start(self):
            calls.append("start")

    sleeps = 0

    async def sleep(_):
        nonlocal sleeps
        sleeps += 1
        if sleeps >= 11:
            raise StopAfterListenerStart()

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = Account
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    types_package = types.ModuleType("PyPlayerokAPI.types")
    types_package.__path__ = []
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    for name, module in (
        ("PyPlayerokAPI", package), ("PyPlayerokAPI.account", account_module),
        ("PyPlayerokAPI.stream", stream_module), ("PyPlayerokAPI.types", types_package),
        ("PyPlayerokAPI.types.enums", enums),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr("playerok_monitor.asyncio.sleep", sleep)
    monitor = PlayerokMonitor(token="test", on_event=events.append, on_status=statuses.append)
    with pytest.raises(StopAfterListenerStart):
        asyncio.run(monitor._run())

    assert calls == ["start", "sync", "sync"]
    assert events[0]["is_initial_sync"] is False
    assert monitor.status()["last_sync_error"] is None
    assert monitor.status()["last_sync_count"] == 1
    assert any(state["last_sync_error"] == "OSError" for state in statuses)
    assert statuses[-1]["last_sync_error"] is None


@pytest.mark.parametrize("failure", [False, OSError("private data")])
def test_event_callback_failure_is_reported_without_leaking_details(failure):
    states = []
    results = [failure, None]

    def callback(_):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monitor = PlayerokMonitor(token="test", on_event=callback, on_status=states.append)
    monitor._set_status("listening")

    async def run():
        await monitor._dispatch_event({"seen_at": 1})
        assert monitor.status()["last_event_error"] in {"EventProcessingFailed", "OSError"}
        await monitor._dispatch_event({"seen_at": 2})

    asyncio.run(run())
    assert monitor.status()["last_event_error"] in {"EventProcessingFailed", "OSError"}
    assert monitor.status()["last_event_at"] == 2
    assert any(state.get("last_event_error") for state in states)
    assert "private data" not in repr(states)


@pytest.mark.parametrize("kind", ["duplicate", "cursor_cycle", "unknown_status"])
def test_sync_reports_inconsistent_pages(monkeypatch, kind):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        def __init__(self):
            self.calls = 0

        async def get_deals(self, **kwargs):
            self.calls += 1
            if kind == "cursor_cycle":
                cursor = "a" if self.calls != 2 else "b"
                return types.SimpleNamespace(
                    deals=[], page_info=types.SimpleNamespace(has_next_page=True, end_cursor=cursor)
                )
            status = None if kind == "unknown_status" else "PAID"
            deals = [types.SimpleNamespace(id="d", status=status)]
            if kind == "duplicate":
                deals.append(types.SimpleNamespace(id="d", status="PAID"))
            return types.SimpleNamespace(deals=deals, page_info=types.SimpleNamespace(has_next_page=False))

    account = Account()
    events = []
    count, error = asyncio.run(PlayerokMonitor(token="test", on_event=events.append)._sync_open_deals(account))
    assert error == ("IncompletePagination" if kind == "cursor_cycle" else "IncompleteDealPage")
    assert account.calls <= 3
    assert count == len(events)


def test_sync_timeout_is_visible_to_admin_without_exception_text(monkeypatch):
    states = []
    monitor = PlayerokMonitor(token="test", on_status=states.append)
    monitor._set_status("listening")

    async def stalled(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(monitor, "_sync_open_deals", stalled)
    monkeypatch.setattr("playerok_monitor._SYNC_TIMEOUT_SECONDS", 0.001)
    asyncio.run(monitor._update_sync(object(), is_initial_sync=False))
    assert monitor.status()["last_sync_error"] == "TimeoutError"
    assert states[-1]["last_sync_error"] == "TimeoutError"


@pytest.mark.parametrize("name", ["_forward_task", "_dispatch_task", "_websocket", "_deal_watcher"])
def test_stopped_sdk_task_is_detected(name):
    from playerok_monitor import PlayerokListenerStopped, _check_listener_tasks

    task = types.SimpleNamespace(done=lambda: True)
    listener = types.SimpleNamespace()
    if name in {"_websocket", "_deal_watcher"}:
        setattr(listener, name, types.SimpleNamespace(_task=task))
    else:
        setattr(listener, name, task)
    with pytest.raises(PlayerokListenerStopped):
        _check_listener_tasks(listener)


def test_stopped_sdk_task_exception_is_consumed_without_logging_details():
    from playerok_monitor import PlayerokListenerStopped, _check_listener_tasks

    async def run():
        async def fail():
            raise RuntimeError("private data")

        task = asyncio.create_task(fail())
        await asyncio.wait({task})
        with pytest.raises(PlayerokListenerStopped):
            _check_listener_tasks(types.SimpleNamespace(_dispatch_task=task))
        assert not task._log_traceback

    asyncio.run(run())
