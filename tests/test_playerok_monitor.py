"""No-network contract tests for the optional Playerok adapter."""
import asyncio
import sys
import types
import pytest

from playerok_monitor import PlayerokMonitor


class StopAfterListenerStart(Exception):
    """Stops the adapter test after proving the async listener was started."""


@pytest.mark.parametrize("account_id", [None, "", True, ["seller"], " seller ", "x" * 129])
def test_invalid_profile_id_prevents_listener_start(monkeypatch, account_id):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    started = []

    class Account:
        def __init__(self, **kwargs):
            pass

        @property
        def me(self):
            async def profile():
                return types.SimpleNamespace(username="seller", id=account_id)
            return profile()

    class Listener:
        def __init__(self, account):
            started.append(True)
            raise StopAfterListenerStart()

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = Account
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)
    monitor = PlayerokMonitor(token="synthetic")
    with pytest.raises(RuntimeError, match="profile"):
        asyncio.run(monitor._run())
    assert not started


@pytest.mark.parametrize("one,five", [
    ("x" * 129, "five"), ("https://example.test/a", "five"), (" one ", "five"),
])
def test_invalid_mapping_configuration_not_reported_ready(one, five):
    monitor = PlayerokMonitor(token="synthetic", one_set_item_id=one, five_set_item_id=five)
    state = monitor.status()
    assert state["one_set_mapping_ready"] is False
    assert state["mappings_distinct"] is False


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
                message = types.SimpleNamespace(id="message-1", text=text, user=types.SimpleNamespace(id="buyer"))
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
    assert state["events"][1]["message_id"] == "message-1"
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


def test_sync_recovers_completed_deals_when_callback_was_lost(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            assert kwargs == {
                "count": 24,
                "statuses": None,
                "direction": "OUT",
                "after_cursor": None,
            }
            return types.SimpleNamespace(
                deals=[
                    types.SimpleNamespace(
                        id="sent-without-callback", status="SENT",
                        item=types.SimpleNamespace(id="listing-1"),
                    ),
                    types.SimpleNamespace(
                        id="confirmed-without-callback", status="CONFIRMED",
                        item=types.SimpleNamespace(id="listing-1"),
                    ),
                    types.SimpleNamespace(
                        id="rolled-back-without-callback", status="ROLLED_BACK",
                        item=types.SimpleNamespace(id="listing-1"),
                    ),
                ],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(
        token="synthetic",
        one_set_item_id="listing-1",
        on_event=events.append,
    )

    assert asyncio.run(monitor._sync_open_deals(Account())) == (3, None)
    assert [(event["deal_id"], event["status"]) for event in events] == [
        ("sent-without-callback", "sent"),
        ("confirmed-without-callback", "confirmed"),
        ("rolled-back-without-callback", "rolled_back"),
    ]
    assert all(event["is_initial_sync"] is True for event in events)


@pytest.mark.parametrize("totals, expected", [
    ([2], "IncompleteDealCount"),
    ([2, 3], "InconsistentDealCount"),
])
def test_sync_rejects_incomplete_or_changing_total_count(monkeypatch, totals, expected):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)

    class Account:
        def __init__(self):
            self.calls = 0

        async def get_deals(self, **kwargs):
            self.calls += 1
            total = totals[min(self.calls - 1, len(totals) - 1)]
            has_next = self.calls == 1 and expected == "InconsistentDealCount"
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id=f"deal-{self.calls}", status="PAID")],
                total_count=total,
                page_info=types.SimpleNamespace(
                    has_next_page=has_next,
                    end_cursor=f"cursor-{self.calls}" if has_next else None,
                ),
            )

    account = Account()
    result = asyncio.run(PlayerokMonitor(token="test")._sync_open_deals(account))
    assert result[1] == expected


def test_oversized_deal_page_is_rejected_before_dispatch(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id=f"deal-{index}", status="PAID") for index in range(25)],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    result = asyncio.run(PlayerokMonitor(token="test", on_event=events.append)._sync_open_deals(Account()))

    assert result == (0, "IncompleteDealPage")
    assert events == []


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


@pytest.mark.parametrize("bad_cursor", [None, "", 5, "x" * 4097, "cursor-1"])
def test_invalid_next_cursor_resets_progress_for_next_reconciliation_cycle(
    monkeypatch, bad_cursor,
):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    cursors = []

    class Account:
        calls = 0

        async def get_deals(self, **kwargs):
            self.calls += 1
            cursor = kwargs["after_cursor"]
            cursors.append(cursor)
            if self.calls == 1:
                deals = [types.SimpleNamespace(id="deal-a", status="PAID")]
                page_info = types.SimpleNamespace(has_next_page=True, end_cursor="cursor-1")
            elif cursor == "cursor-1":
                deals = [types.SimpleNamespace(id="deal-b", status="PAID")]
                page_info = types.SimpleNamespace(has_next_page=True, end_cursor=bad_cursor)
            else:
                deals = []
                page_info = types.SimpleNamespace(has_next_page=False, end_cursor=None)
            return types.SimpleNamespace(deals=deals, page_info=page_info)

    monitor = PlayerokMonitor(token="synthetic", on_event=lambda _event: None)
    account = Account()

    assert asyncio.run(monitor._sync_open_deals(account)) == (2, "IncompletePagination")
    assert asyncio.run(monitor._sync_open_deals(account, is_initial_sync=False)) == (0, None)
    assert cursors == [None, "cursor-1", None]


def test_sync_resumes_large_reconciliation_and_validates_total_across_passes(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    cursors = []

    class Account:
        async def get_deals(self, **kwargs):
            cursor = kwargs["after_cursor"]
            cursors.append(cursor)
            page_number = int(cursor or 0) + 1
            start = (page_number - 1) * 24
            end = min(start + 24, 130)
            deals = [
                types.SimpleNamespace(id=f"deal-{index}", status="PAID")
                for index in range(start, end)
            ]
            return types.SimpleNamespace(
                deals=deals,
                total_count=130,
                page_info=types.SimpleNamespace(
                    has_next_page=end < 130,
                    end_cursor=str(page_number) if end < 130 else None,
                ),
            )

    monitor = PlayerokMonitor(token="synthetic")
    account = Account()
    assert asyncio.run(monitor._sync_open_deals(account)) == (120, "SyncPageLimitReached")
    # A process restart starts safely from the head; only the durable inbox is
    # expected to deduplicate the repeated events in the real callback chain.
    restarted_monitor = PlayerokMonitor(token="synthetic")
    assert asyncio.run(restarted_monitor._sync_open_deals(account)) == (
        120, "SyncPageLimitReached",
    )
    assert asyncio.run(monitor._sync_open_deals(account, is_initial_sync=False)) == (10, None)
    assert asyncio.run(monitor._sync_open_deals(account, is_initial_sync=False)) == (
        120, "SyncPageLimitReached",
    )
    assert cursors == [
        None, "1", "2", "3", "4",
        None, "1", "2", "3", "4",
        "5",
        None, "1", "2", "3", "4",
    ]


def test_sync_restarts_walk_when_total_changes_between_passes(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    cursors = []

    class Account:
        async def get_deals(self, **kwargs):
            cursor = kwargs["after_cursor"]
            cursors.append(cursor)
            page_number = int(cursor or 0) + 1
            total = 130 if len(cursors) <= 5 else 131
            start = (page_number - 1) * 24
            end = min(start + 24, total)
            deals = [
                types.SimpleNamespace(id=f"deal-{index}", status="PAID")
                for index in range(start, end)
            ]
            return types.SimpleNamespace(
                deals=deals,
                total_count=total,
                page_info=types.SimpleNamespace(
                    has_next_page=end < total,
                    end_cursor=str(page_number) if end < total else None,
                ),
            )

    monitor = PlayerokMonitor(token="synthetic")
    account = Account()
    assert asyncio.run(monitor._sync_open_deals(account)) == (120, "SyncPageLimitReached")
    assert asyncio.run(monitor._sync_open_deals(account, is_initial_sync=False)) == (
        0, "InconsistentDealCount",
    )
    assert asyncio.run(monitor._sync_open_deals(account, is_initial_sync=False)) == (
        120, "SyncPageLimitReached",
    )
    assert cursors[5:7] == ["5", None]


def test_page_limit_keeps_all_published_deals_and_reports_incomplete(monkeypatch):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        def __init__(self):
            self.calls = 0

        async def get_deals(self, **kwargs):
            self.calls += 1
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id=f"{self.calls}-{index}", status="PAID") for index in range(24)],
                page_info=types.SimpleNamespace(has_next_page=True, end_cursor=str(self.calls)),
            )

    account = Account()
    monitor = PlayerokMonitor(token="synthetic", on_event=events.append)
    asyncio.run(monitor._update_sync(account, is_initial_sync=True))
    assert account.calls == 5
    assert len({event["deal_id"] for event in events}) == 120
    assert monitor.status()["last_sync_count"] == 120
    assert monitor.status()["last_sync_error"] == "SyncPageLimitReached"


@pytest.mark.parametrize("message, expected", [
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic", True),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&amp;token=synthetic", True),
    ("http://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=abc&token=synthetic", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic&token=", False),
    ("https://steamcommunity.com/tradeoffer/new/?partner=123&partner=&token=synthetic", False),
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


@pytest.mark.parametrize("has_problem", [False, True])
def test_sync_unknown_status_does_not_dispatch_deal(monkeypatch, has_problem):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="d", status="FUTURE_STATUS", has_problem=has_problem)],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="synthetic", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "IncompleteDealPage")
    assert events == []


@pytest.mark.parametrize("deal_id", [True, ["d"], "x" * 129])
def test_sync_rejects_invalid_deal_id_without_success(monkeypatch, deal_id):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    events = []

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id=deal_id, status="PAID")],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    assert asyncio.run(monitor._sync_open_deals(Account())) == (0, "IncompleteDealPage")
    assert events == []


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


@pytest.mark.parametrize("failure", [False, OSError("synthetic private detail")])
def test_sync_retry_does_not_hide_callback_failure(monkeypatch, failure):
    enums = types.ModuleType("PyPlayerokAPI.types.enums")
    enums.ItemDealStatuses = types.SimpleNamespace(PAID="PAID", PENDING="PENDING")
    enums.ItemDealDirections = types.SimpleNamespace(OUT="OUT")
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.types.enums", enums)
    results = [failure, None]
    states = []

    def callback(_):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[types.SimpleNamespace(id="d", status="PAID")],
                page_info=types.SimpleNamespace(has_next_page=False),
            )

    monitor = PlayerokMonitor(token="test", on_event=callback, on_status=states.append)
    monitor._set_status("listening")
    async def run():
        await monitor._update_sync(Account(), is_initial_sync=True)
        await monitor._update_sync(Account(), is_initial_sync=False)
    asyncio.run(run())
    assert monitor.status()["last_sync_error"] is None
    assert monitor.status()["last_event_error"] in {"EventProcessingFailed", "OSError"}
    assert states[-1]["last_event_error"]
    assert "synthetic private detail" not in repr(states)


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


def test_stopped_listener_is_not_reported_listening_after_initial_sync(monkeypatch):
    from playerok_monitor import PlayerokListenerStopped

    monkeypatch.setenv("CARD_BOT_MODE", "production")
    statuses = []

    class Account:
        def __init__(self, **kwargs):
            pass

        @property
        def me(self):
            async def profile():
                return types.SimpleNamespace(username="seller", id="seller")
            return profile()

    class Router:
        def __getattr__(self, name):
            return lambda: lambda callback: callback

    class Listener:
        def __init__(self, account):
            self._router = Router()
            self._dispatch_task = types.SimpleNamespace(done=lambda: True)

        async def start(self):
            pass

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = Account
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)
    monitor = PlayerokMonitor(token="synthetic", on_status=statuses.append)

    async def sync(*args, **kwargs):
        pass

    monkeypatch.setattr(monitor, "_update_sync", sync)
    with pytest.raises(PlayerokListenerStopped):
        asyncio.run(monitor._run())
    assert all(state["state"] != "listening" for state in statuses)


def test_incomplete_event_router_does_not_start_listener(monkeypatch):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    started = []

    class Account:
        def __init__(self, **kwargs):
            pass

        @property
        def me(self):
            async def profile():
                return types.SimpleNamespace(username="seller", id="seller")
            return profile()

    class Router:
        def on_item_paid(self):
            return lambda callback: callback

    class Listener:
        def __init__(self, account):
            self._router = Router()

        async def start(self):
            started.append(True)
            raise StopAfterListenerStart()

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = Account
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)
    with pytest.raises(RuntimeError, match="event routes"):
        asyncio.run(PlayerokMonitor(token="synthetic")._run())
    assert not started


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


@pytest.mark.parametrize("failure", [SystemExit, KeyboardInterrupt])
def test_baseexception_from_event_callback_does_not_stop_next_event(failure):
    seen = []

    def callback(event):
        seen.append(event["seen_at"])
        if event["seen_at"] == 1:
            raise failure("synthetic private detail")

    monitor = PlayerokMonitor(token="test", on_event=callback)

    async def run():
        await monitor._dispatch_event({"seen_at": 1})
        await monitor._dispatch_event({"seen_at": 2})

    asyncio.run(run())
    assert seen == [1, 2]
    assert monitor.status()["last_event_error"] == failure.__name__
    assert monitor.status()["last_event_at"] == 2


def test_baseexception_from_status_callback_does_not_stop_events():
    seen = []

    def report(_):
        raise SystemExit("synthetic private detail")

    def callback(event):
        seen.append(event["seen_at"])
        if event["seen_at"] == 1:
            raise OSError("synthetic")

    monitor = PlayerokMonitor(token="synthetic", on_event=callback, on_status=report)
    monitor._set_status("listening")

    async def run():
        await monitor._dispatch_event({"seen_at": 1})
        await monitor._dispatch_event({"seen_at": 2})

    asyncio.run(run())
    assert seen == [1, 2]
    assert monitor.status()["last_event_error"] == "OSError"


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


def test_sync_polls_durable_queues_even_when_no_open_deals_exist(monkeypatch):
    calls = []

    class Account:
        async def get_deals(self, **kwargs):
            return types.SimpleNamespace(
                deals=[], page_info=types.SimpleNamespace(has_next_page=False)
            )

    monitor = PlayerokMonitor(token="test", on_sync=lambda: calls.append("poll"))
    asyncio.run(monitor._update_sync(Account(), is_initial_sync=False))

    assert calls == ["poll"]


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


@pytest.mark.parametrize("failure", [SystemExit, KeyboardInterrupt, asyncio.CancelledError])
def test_monitor_thread_reports_baseexception_before_terminating(monkeypatch, caplog, failure):
    monitor = PlayerokMonitor(token="test")
    monitor._set_status("listening")

    def fail(_):
        raise failure("synthetic private detail")

    async def inert():
        return None

    def run(coro):
        coro.close()
        fail(None)

    monkeypatch.setattr(monitor, "_run", inert)
    monkeypatch.setattr("playerok_monitor.asyncio.run", run)
    monitor._thread_main()
    assert monitor.status()["state"] == "error"
    assert monitor.status()["last_error"] == failure.__name__
    assert "synthetic private detail" not in caplog.text


def test_repeated_start_reconnects_after_transient_error_on_one_thread(monkeypatch):
    import threading
    from operation_guard import OperationBlockedError

    monkeypatch.setattr("playerok_monitor.require_production_operation", lambda *_: None)
    delay_entered = threading.Event()
    release_delay = threading.Event()
    listener_entered = threading.Event()
    release_listener = threading.Event()
    calls = []
    delays = []

    async def run():
        calls.append(threading.current_thread())
        if len(calls) == 1:
            raise RuntimeError("synthetic private detail")
        listener_entered.set()
        if not release_listener.wait(5):
            raise OperationBlockedError("synthetic stop")
        raise OperationBlockedError("synthetic stop")

    def wait_before_retry(delay):
        delays.append(delay)
        delay_entered.set()
        release_delay.wait(5)

    monitor = PlayerokMonitor(token="synthetic")
    monkeypatch.setattr(monitor, "_run", run)
    monkeypatch.setattr(monitor, "_wait_before_reconnect", wait_before_retry)
    assert monitor.start()
    assert delay_entered.wait(5)
    first = monitor._thread
    assert monitor.start()
    assert monitor._thread is first
    release_delay.set()
    assert listener_entered.wait(5)
    assert monitor.start()
    assert monitor._thread is first
    release_listener.set()
    first.join(timeout=5)
    assert not first.is_alive()
    assert delays == [5]
    assert calls == [first, first]
    assert monitor.status()["state"] == "blocked_by_policy"


def test_stop_interrupts_reconnect_backoff_and_joins_worker(monkeypatch):
    import threading

    monkeypatch.setattr("playerok_monitor.require_production_operation", lambda *_: None)
    reconnecting = threading.Event()
    attempts = []

    def on_status(status):
        if status["state"] == "reconnecting":
            reconnecting.set()

    async def fail_once():
        attempts.append(True)
        raise RuntimeError("synthetic failure")

    monitor = PlayerokMonitor(token="synthetic", on_status=on_status)
    monitor._run = fail_once

    assert monitor.start()
    assert reconnecting.wait(5)
    assert monitor.stop(timeout=2)
    assert monitor._thread is not None and not monitor._thread.is_alive()
    assert attempts == [True]
    assert monitor.status()["state"] == "stopped"


@pytest.mark.parametrize("stop_fails", [False, True])
def test_stop_closes_active_sdk_listener_and_stops_monitor_thread(monkeypatch, stop_fails):
    import threading

    monkeypatch.setenv("CARD_BOT_MODE", "production")
    monkeypatch.setattr("playerok_monitor.require_production_operation", lambda *_: None)
    listener_started = threading.Event()
    listener_stopped = threading.Event()

    class Account:
        def __init__(self, **kwargs):
            pass

        @property
        def me(self):
            async def profile():
                return types.SimpleNamespace(username="seller", id="seller")
            return profile()

    class Router:
        def __getattr__(self, name):
            if not name.startswith("on_"):
                raise AttributeError(name)
            return lambda: lambda callback: callback

    class Listener:
        def __init__(self, account):
            self._router = Router()

        async def start(self):
            listener_started.set()

        async def stop(self):
            listener_stopped.set()
            if stop_fails:
                raise OSError("synthetic cleanup error")

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = Account
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)

    monitor = PlayerokMonitor(token="synthetic")

    async def sync(*args, **kwargs):
        return None

    monitor._update_sync = sync
    assert monitor.start()
    assert listener_started.wait(5)
    stopped_cleanly = monitor.stop(timeout=5)
    assert listener_stopped.wait(1)
    assert stopped_cleanly is (not stop_fails)
    assert monitor.status()["state"] == ("error" if stop_fails else "stopped")
    if stop_fails:
        assert monitor.status()["last_error"] == "ListenerStopFailed"


def test_monitor_retries_with_capped_backoff_without_logging_exception_text(monkeypatch, caplog):
    from operation_guard import OperationBlockedError

    monitor = PlayerokMonitor(token="synthetic")
    calls = []
    delays = []

    async def inert():
        return None

    def run(coro):
        coro.close()
        calls.append(True)
        if len(calls) < 9:
            raise RuntimeError("token=private-value")
        raise OperationBlockedError("synthetic stop")

    monkeypatch.setattr(monitor, "_run", inert)
    monkeypatch.setattr("playerok_monitor.asyncio.run", run)
    monkeypatch.setattr(monitor, "_wait_before_reconnect", delays.append)

    monitor._thread_main()

    assert len(calls) == 9
    assert delays == [5, 10, 20, 40, 80, 160, 300, 300]
    assert monitor.status()["state"] == "blocked_by_policy"
    assert "private-value" not in caplog.text


def test_stable_playerok_session_resets_reconnect_backoff(monkeypatch):
    from operation_guard import OperationBlockedError

    monitor = PlayerokMonitor(token="synthetic")
    calls = []
    delays = []
    monotonic_values = iter([100.0, 400.0])

    async def inert():
        return None

    def run(coro):
        coro.close()
        calls.append(True)
        if len(calls) <= 2:
            raise RuntimeError("synthetic")
        if len(calls) == 3:
            monitor._set_status("listening", username="seller")
            raise RuntimeError("synthetic")
        raise OperationBlockedError("synthetic stop")

    monkeypatch.setattr(monitor, "_run", inert)
    monkeypatch.setattr("playerok_monitor.asyncio.run", run)
    monkeypatch.setattr(monitor, "_wait_before_reconnect", delays.append)
    monkeypatch.setattr("playerok_monitor.time.monotonic", lambda: next(monotonic_values))

    monitor._thread_main()

    assert delays == [5, 10, 5]
    assert monitor.status()["state"] == "blocked_by_policy"


def test_monitor_does_not_retry_missing_optional_sdk(monkeypatch):
    monitor = PlayerokMonitor(token="synthetic")
    calls = []

    async def inert():
        return None

    def run(coro):
        coro.close()
        calls.append(True)
        monitor._set_status("missing_dependency", error="OptionalSdkNotInstalled")

    monkeypatch.setattr(monitor, "_run", inert)
    monkeypatch.setattr("playerok_monitor.asyncio.run", run)
    monitor._thread_main()
    assert calls == [True]
    assert monitor.status()["state"] == "missing_dependency"


def test_monitor_does_not_retry_sdk_authentication_error(monkeypatch):
    monitor = PlayerokMonitor(token="synthetic")
    calls = []

    async def inert():
        return None

    UnauthorizedError = type(
        "UnauthorizedError",
        (Exception,),
        {"__module__": "PyPlayerokAPI.types.exceptions"},
    )

    def run(coro):
        coro.close()
        calls.append(True)
        raise UnauthorizedError("token=private-value")

    monkeypatch.setattr(monitor, "_run", inert)
    monkeypatch.setattr("playerok_monitor.asyncio.run", run)
    monkeypatch.setattr(monitor, "_wait_before_reconnect", lambda _delay: pytest.fail("must not retry"))

    monitor._thread_main()

    assert calls == [True]
    assert monitor.status()["state"] == "authentication_error"
    assert monitor.status()["last_error"] == "UnauthorizedError"


def test_unexpected_normal_listener_return_is_retried(monkeypatch):
    from operation_guard import OperationBlockedError

    monitor = PlayerokMonitor(token="synthetic")
    calls = []
    delays = []

    async def inert():
        return None

    def run(coro):
        coro.close()
        calls.append(True)
        if len(calls) == 1:
            return None
        raise OperationBlockedError("synthetic stop")

    monkeypatch.setattr(monitor, "_run", inert)
    monkeypatch.setattr("playerok_monitor.asyncio.run", run)
    monkeypatch.setattr(monitor, "_wait_before_reconnect", delays.append)
    monitor._thread_main()
    assert calls == [True, True]
    assert delays == [5]


@pytest.mark.parametrize("event_type, event, expected", [
    ("ITEM_PAID", types.SimpleNamespace(), "DealIdUnavailable"),
    ("ITEM_PAID", types.SimpleNamespace(
        deal=types.SimpleNamespace(id="d", status="FUTURE_STATUS"),
    ), "DealStatusUnavailable"),
    ("NEW_MESSAGE", types.SimpleNamespace(
        chat=types.SimpleNamespace(id="chat"),
        message=types.SimpleNamespace(
            id="m", user=types.SimpleNamespace(id="buyer"),
            deal=types.SimpleNamespace(id="d", status="FUTURE_STATUS"),
            text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        ),
    ), "DealStatusUnavailable"),
    ("ITEM_PAID", types.SimpleNamespace(deal=types.SimpleNamespace(id=["d"])), "DealIdUnavailable"),
    ("ITEM_PAID", types.SimpleNamespace(deal=types.SimpleNamespace(id="x" * 129)), "DealIdUnavailable"),
    ("ITEM_PAID", types.SimpleNamespace(
        deal=types.SimpleNamespace(id="d", item=types.SimpleNamespace(id="")),
    ), "ItemIdUnavailable"),
    ("ITEM_PAID", types.SimpleNamespace(
        deal=types.SimpleNamespace(id="d"),
        message=types.SimpleNamespace(deal=types.SimpleNamespace(id="other")),
    ), "DealIdConflict"),
    ("ITEM_PAID", types.SimpleNamespace(
        chat=types.SimpleNamespace(id="chat-a"),
        deal=types.SimpleNamespace(id="d", chat=types.SimpleNamespace(id="chat-b")),
    ), "ChatIdConflict"),
    ("NEW_MESSAGE", types.SimpleNamespace(
        chat=types.SimpleNamespace(id="chat-a"),
        message=types.SimpleNamespace(
            id="m", user=types.SimpleNamespace(id="buyer"),
            deal=types.SimpleNamespace(id="d", chat=types.SimpleNamespace(id="chat-b")),
            text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        ),
    ), "ChatIdConflict"),
    ("NEW_MESSAGE", types.SimpleNamespace(
        chat=types.SimpleNamespace(id="chat"),
        message=types.SimpleNamespace(
            id=["m"], user=types.SimpleNamespace(id="buyer"),
            text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        ),
    ), "MessageIdUnavailable"),
    ("NEW_MESSAGE", types.SimpleNamespace(
        chat=types.SimpleNamespace(id="chat"),
        message=types.SimpleNamespace(
            id="m", user=types.SimpleNamespace(id=["buyer"]),
            text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        ),
    ), "SenderUnavailable"),
    ("NEW_MESSAGE", types.SimpleNamespace(
        message=types.SimpleNamespace(
            user=types.SimpleNamespace(id="buyer"),
            text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        )
    ), "ChatIdUnavailable"),
    ("NEW_MESSAGE", types.SimpleNamespace(
        chat=types.SimpleNamespace(id="chat"),
        message=types.SimpleNamespace(
            user=types.SimpleNamespace(id="buyer"),
            text="https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        )
    ), "MessageIdUnavailable"),
])
def test_incomplete_stream_event_is_reported(monkeypatch, event_type, event, expected):
    monkeypatch.setenv("CARD_BOT_MODE", "production")
    events = []

    class Router:
        def __init__(self):
            self.handlers = {}

        def __getattr__(self, name):
            if not name.startswith("on_"):
                raise AttributeError(name)
            def register():
                def decorate(handler):
                    self.handlers[name] = handler
                    return handler
                return decorate
            return register

    class Account:
        def __init__(self, **kwargs):
            pass

        @property
        def me(self):
            async def profile():
                return types.SimpleNamespace(username="seller", id="seller")
            return profile()

    class Listener:
        def __init__(self, account):
            self._router = Router()
            self.account = account

        async def start(self):
            await self._router.handlers["on_" + event_type.lower()](self.account, event)
            raise StopAfterListenerStart()

    package = types.ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account_module = types.ModuleType("PyPlayerokAPI.account")
    account_module.AccountClient = Account
    stream_module = types.ModuleType("PyPlayerokAPI.stream")
    stream_module.PlayerokAccountListener = Listener
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account_module)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.stream", stream_module)

    monitor = PlayerokMonitor(token="test", on_event=events.append)
    with pytest.raises(StopAfterListenerStart):
        asyncio.run(monitor._run())
    assert monitor.status()["last_event_error"] == expected
    assert not events
