import asyncio
from types import SimpleNamespace as NS

import pytest

pytestmark = pytest.mark.usefixtures("isolated_playerok")

pytest.importorskip("PyPlayerokAPI")
from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
from playerok_monitor import PlayerokMonitor


def test_duplicate_deals_do_not_publish_partial_events():
    events = []
    monitor = PlayerokMonitor(token="synthetic", key_auth=True, on_event=events.append)
    deal = NS(id="deal-1", status=ItemDealStatuses.PAID, direction=ItemDealDirections.OUT,
              item=NS(id="item-1", name="Лот"), chat=None, has_problem=False)

    class Client:
        async def get_deals(self, **kwargs):
            return NS(deals=[deal, deal], total_count=2, page_info=NS(has_next_page=False, end_cursor=None))

    with pytest.raises(RuntimeError, match="UnexpectedDealInSync"):
        asyncio.run(monitor._poll_key_deals(Client(), {}, True))
    assert events == []


def test_disputed_paid_deal_never_publishes_paid_status():
    events = []
    monitor = PlayerokMonitor(token="synthetic", key_auth=True, on_event=events.append)
    deal = NS(id="deal-1", status=ItemDealStatuses.PAID, direction=ItemDealDirections.OUT,
              item=NS(id="item-1", name="Лот"), chat=None, has_problem=True)

    class Client:
        async def get_deals(self, **kwargs):
            return NS(deals=[deal], total_count=1, page_info=NS(has_next_page=False, end_cursor=None))

    asyncio.run(monitor._poll_key_deals(Client(), {}, True))
    assert len(events) == 1 and events[0]["status"] == "problem"

    async def resolve():
        seen = {}
        await monitor._poll_key_deals(Client(), seen, True)
        deal.has_problem = False
        await monitor._poll_key_deals(Client(), seen, False)
        deal.has_problem = True
        await monitor._poll_key_deals(Client(), seen, False)
    asyncio.run(resolve())
    assert [event["status"] for event in events[-3:]] == ["problem", "problem_resolved", "problem"]
    assert events[-2]["event_type"] == "DEAL_PROBLEM_RESOLVED"
    assert events[-1]["event_type"] == "DEAL_HAS_PROBLEM"


def test_key_poll_reconciles_then_emits_only_changes():
    events = []
    monitor = PlayerokMonitor(token="synthetic", key_auth=True, on_event=events.append,
                              one_set_item_id="item-1", five_set_item_id="item-5")
    deal = NS(id="deal-1", status=ItemDealStatuses.PAID, direction=ItemDealDirections.OUT,
              item=NS(id="item-1", name="Лот"), chat=NS(id="chat-1"), has_problem=False)
    class Client:
        async def get_deals(self, **kwargs):
            return NS(deals=[deal], total_count=1, page_info=NS(has_next_page=False, end_cursor=None))
    async def run():
        seen = {}
        assert await monitor._poll_key_deals(Client(), seen, True) == 1
        await monitor._poll_key_deals(Client(), seen, False)
        deal.status = ItemDealStatuses.ROLLED_BACK
        await monitor._poll_key_deals(Client(), seen, False)
    asyncio.run(run())
    assert [event["event_type"] for event in events] == ["INITIAL_SYNC", "DEAL_STATUS_CHANGED"]
    assert events[0]["is_initial_sync"] is True
    assert events[1]["status"] == "rolled_back"


def test_incomplete_poll_does_not_publish_partial_events():
    events = []
    monitor = PlayerokMonitor(token="synthetic", key_auth=True, on_event=events.append)
    class Client:
        async def get_deals(self, **kwargs):
            return NS(deals=[NS(id="d", status=ItemDealStatuses.PAID, direction=ItemDealDirections.OUT,
                                 item=NS(id="i", name="Лот"), chat=None, has_problem=False)],
                      total_count=2, page_info=NS(has_next_page=False, end_cursor=None))
    with pytest.raises(RuntimeError, match="IncompleteDealCount"):
        asyncio.run(monitor._poll_key_deals(Client(), {}, True))
    assert events == []


def test_chat_baseline_only_reports_new_verified_buyer_messages():
    events = []
    monitor = PlayerokMonitor(token="synthetic", key_auth=True, on_event=events.append)
    monitor._key_chat_seen = {}
    def message(id, user, date, text=""):
        return NS(id=id, user=NS(id=user), chat_id="chat", created_at=date, text=text,
                  event=None, event_by_user=None, event_to_user=None)
    old = message("old", "buyer", "2026-12-01T10:00:00+00:00")
    buyer = message("new", "buyer", "2026-12-01T11:00:00+00:00",
                    "https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc")
    own = message("own", "owner", "2026-12-01T12:00:00+00:00")
    class Client:
        messages = [old]
        async def get_chat_messages(self, *args, **kwargs):
            return NS(messages=self.messages)
    client = Client()
    snapshots = {"deal": ("PAID", "item", "Лот", "chat")}
    async def run():
        await monitor._poll_key_messages(client, snapshots, "owner")
        client.messages = [own, buyer, old]
        await monitor._poll_key_messages(client, snapshots, "owner")
        await monitor._poll_key_messages(client, snapshots, "owner")
        client.messages = [message("missing", "buyer", "2026-12-01T13:00:00+00:00")]
        with pytest.raises(RuntimeError, match="ChatHistoryNeedsReview"):
            await monitor._poll_key_messages(client, snapshots, "owner")
    asyncio.run(run())
    assert len(events) == 1 and events[0]["has_trade_url"] is True
    assert "token=" not in str(events[0])
