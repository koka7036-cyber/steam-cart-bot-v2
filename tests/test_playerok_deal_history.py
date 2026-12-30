"""История продаж Playerok на fake-клиентах и закреплённом SDK без сети."""
from enum import IntEnum
from types import SimpleNamespace as NS

import pytest

pytestmark = pytest.mark.usefixtures("isolated_playerok")

from services.playerok_deal_history import PlayerokDealHistoryReader


class Direction(IntEnum):
    IN = 0
    OUT = 1


class Status(IntEnum):
    PAID = 0
    SENT = 2


class Deal(NS):
    pass


def deal(identity="deal-1", **changes):
    return Deal(**({
        "id": identity, "direction": Direction.OUT, "status": Status.PAID,
        "has_problem": False, "created_at": "2026-12-01T10:00:00Z",
        "completed_at": None, "item": NS(id="item-1", user=NS(id="seller-1")),
        "props": "private", "user": NS(id="buyer-private"), "comment_from_buyer": "private",
    } | changes))


class Client:
    def __init__(self, deals, has_next=False, cursor=None):
        self.page = NS(deals=deals, page_info=NS(has_next_page=has_next, end_cursor=cursor))
        self.calls = []
        self.closed = False

    async def get_me(self, *, force_reload):
        self.calls.append(("me", force_reload))
        return NS(id="seller-1")

    async def get_deals(self, **kwargs):
        self.calls.append(("deals", kwargs))
        return self.page

    async def close(self):
        self.closed = True


def read(client, **kwargs):
    reader = PlayerokDealHistoryReader(lambda _: client, token="test-only")
    return reader.читать_продажи(deal_type=Deal, out_direction=Direction.OUT, status_type=Status, **kwargs)


def test_pagination_reads_owned_sales_without_private_fields():
    client = Client([deal()], True, "opaque+/=")
    result = read(client, cursor="previous", limit=3)
    assert client.closed
    assert client.calls == [
        ("me", True), ("deals", {"count": 3, "statuses": None, "direction": Direction.OUT, "after_cursor": "previous"}),
    ]
    assert result == {
        "сделки": [{"сделка_id": "deal-1", "лот_id": "item-1", "статус": "PAID",
                     "название_статуса": "Оплачена", "спор": False,
                     "создана": "2026-12-01T10:00:00+00:00", "завершена": None}],
        "есть_ещё": True, "следующий_курсор": "opaque+/=",
    }
    assert "private" not in repr(result)
    final = read(Client([]))
    assert final == {"сделки": [], "есть_ещё": False, "следующий_курсор": None}


@pytest.mark.parametrize("changes", [
    {"direction": Direction.IN}, {"direction": 1}, {"status": 0},
    {"item": NS(id="item-1", user=NS(id="other"))},
    {"item": None}, {"id": "../unsafe"}, {"has_problem": 1},
])
def test_unconfirmed_or_foreign_sale_rejected_and_client_closed(changes):
    client = Client([deal(**changes)])
    with pytest.raises(ValueError):
        read(client)
    assert client.closed


@pytest.mark.parametrize("client,cursor,limit", [
    (Client([deal(), deal()]), None, 24),
    (Client([], True, "next"), None, 24),
    (Client([deal()], True, "same"), "same", 24),
    (Client([deal()], True, None), None, 24),
    (Client([deal()], None), None, 24),
    (Client([deal(), deal("deal-2")]), None, 1),
])
def test_inconsistent_pages_rejected(client, cursor, limit):
    with pytest.raises(ValueError):
        read(client, cursor=cursor, limit=limit)
    assert client.closed


@pytest.mark.parametrize("cursor,limit", [("", 24), ("a" * 513, 24), ("a\nb", 24), (None, 0), (None, 25), (None, True)])
def test_invalid_request_never_creates_client(cursor, limit):
    calls = []
    reader = PlayerokDealHistoryReader(lambda token: calls.append(token), token="test-only")
    with pytest.raises(ValueError):
        reader.читать_продажи(cursor=cursor, limit=limit, deal_type=Deal,
                            out_direction=Direction.OUT, status_type=Status)
    assert calls == []


def test_pinned_sdk_uses_outgoing_read_only_query():
    module = pytest.importorskip("PyPlayerokAPI.account")
    from PyPlayerokAPI.types.enums import ItemDealDirections

    account = module.AccountClient.__new__(module.AccountClient)
    calls = []

    async def get_me(force_reload=False):
        return NS(id="seller-1")

    account.get_me = get_me

    class Transport:
        async def request(self, *, method, payload):
            calls.append((method, payload))
            return NS(json=lambda: {"data": {"deals": {
                "deals": [{"id": "deal-1", "direction": "OUT", "status": "PAID", "hasProblem": False,
                           "item": {"id": "item-1", "sellerType": "USER", "user": {"id": "seller-1"}}}],
                "pageInfo": {"hasNextPage": True, "endCursor": "cursor-2"}, "totalCount": 2,
            }}})

    account.transport = Transport()

    async def close():
        pass

    account.close = close
    reader = PlayerokDealHistoryReader(lambda _: account, token="test-only")
    result = reader.читать_продажи(cursor="cursor-1", limit=5)
    assert result["следующий_курсор"] == "cursor-2"
    assert result["сделки"][0]["статус"] == "PAID"
    assert len(calls) == 1
    method, payload = calls[0]
    assert method == "get" and payload["operationName"] == "deals"
    assert payload["variables"]["pagination"] == {"first": 5, "after": "cursor-1"}
    assert payload["variables"]["filter"]["direction"] == ItemDealDirections.OUT.name
    assert payload["variables"]["filter"]["userId"] == "seller-1"


def test_invalid_account_is_rejected_before_deals_query():
    class InvalidAccount(Client):
        async def get_me(self, *, force_reload):
            self.calls.append(("me", force_reload))
            return NS(id="../other")

    client = InvalidAccount([deal()])
    with pytest.raises(ValueError, match="Владелец аккаунта"):
        read(client)
    assert client.closed and client.calls == [("me", True)]


def test_factory_reads_token_only_on_explicit_call(monkeypatch):
    from services import playerok_deal_history as module
    monkeypatch.delenv("PLAYEROK_TOKEN", raising=False)
    calls = []
    client = Client([])
    monkeypatch.setattr(module, "создать_sdk_клиент_playerok",
                        lambda token, **kwargs: calls.append((token, kwargs)) or client)
    provider = module.поставщик_истории_продаж_playerok(каталог_проекта="project")
    assert calls == []
    with pytest.raises(ValueError, match="PLAYEROK_TOKEN"):
        provider()
    assert calls == []
    monkeypatch.setenv("PLAYEROK_TOKEN", "test-only")
    # Подменяем только типы SDK, чтобы тест выполнялся и без установленного SDK.
    original = module.PlayerokDealHistoryReader.читать_продажи

    def fake_read(self, cursor=None, limit=24):
        return original(self, cursor, limit, deal_type=Deal, out_direction=Direction.OUT, status_type=Status)

    monkeypatch.setattr(module.PlayerokDealHistoryReader, "читать_продажи", fake_read)
    assert provider()["сделки"] == []
    assert calls == [("test-only", {"project_root": "project"})] and client.closed
