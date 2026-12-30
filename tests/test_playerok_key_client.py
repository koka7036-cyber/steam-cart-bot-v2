"""Контракт API-ключа через настоящий SDK и подставной HTTP-транспорт."""
import asyncio
import json
from types import SimpleNamespace

import pytest

httpx = pytest.importorskip("httpx")
pytest.importorskip("PlayerokAPI")
pytest.importorskip("PyPlayerokAPI")

from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
from PyPlayerokAPI.models.item import ItemDeal, MyItem

from services.playerok_credentials import получить_доступ_playerok
from services.playerok_key_client import PlayerokAccessError, PlayerokKeyClient, _quantity
from services.playerok_deal_history import PlayerokDealHistoryReader
from services.playerok_chat_reader import PlayerokChatReader


def connection(nodes):
    return {"edges": [{"node": node} for node in nodes], "totalCount": len(nodes),
            "pageInfo": {"hasNextPage": False, "hasPreviousPage": False,
                         "startCursor": None, "endCursor": None}}


def fixture_transport(*, owner="owner", status=200, malformed=False):
    calls = []
    item = {"id": "item-1", "name": "Лот", "description": "Описание", "status": "APPROVED",
            "user": {"id": owner, "username": "seller"}, "category": {"id": "category"}}
    deal = {"id": "deal-1", "status": "PAID", "direction": "OUT", "hasProblem": False,
            "item": {"id": "item-1", "name": "Лот"}, "chat": {"id": "chat-1"},
            "quantity": {"quantity": 5, "unitName": "единиц"},
            "createdAt": "2026-12-01T10:00:00Z"}
    def handle(request):
        body = json.loads(request.content)
        calls.append((body["operationName"], body["query"], request.headers.get("authorization")))
        if status != 200:
            return httpx.Response(status, json={"message": "secret-must-not-escape"},
                                  headers={"Retry-After": "30"} if status == 429 else {})
        data = {
            "viewer": {"viewer": {"id": "owner", "username": "seller"}},
            "Deal": {"deal": deal},
            "Item": {"item": item},
            "Deals": {"deals": connection([deal])},
            "Chats": {"chats": connection([{"id": "chat-1", "participants": [{"id": "buyer", "username": "buyer"}]}])},
            "ChatMessages": {"chatMessages": connection([{"id": "message-1", "text": "Привет",
                "user": {"id": "buyer", "username": "buyer"}, "createdAt": "2026-12-01T10:00:00Z"}])},
        }[body["operationName"]]
        if malformed and "deals" in data:
            data["deals"].pop("pageInfo")
        return httpx.Response(200, json={"data": data})
    return httpx.MockTransport(handle), calls


def test_key_reads_use_only_queries_and_confirm_owner():
    transport, calls = fixture_transport()
    async def read():
        client = PlayerokKeyClient("synthetic-key", http_transport=transport)
        try:
            assert (await client.get_me()).id == "owner"
            page = await client.get_deals(count=24, direction=ItemDealDirections.OUT)
            assert type(page.deals[0]) is ItemDeal
            assert page.deals[0].status is ItemDealStatuses.PAID
            assert page.deals[0].playerok_quantity == {"значение": 5, "единица": "единиц"}
            assert isinstance(await client.get_item(id="item-1"), MyItem)
            assert (await client.get_chats(count=24)).chats[0].id == "chat-1"
            assert (await client.get_chat_messages("chat-1", count=24)).messages[0].chat_id == "chat-1"
            assert (await client.get_deal("deal-1")).id == "deal-1"
        finally:
            await client.close()
    asyncio.run(read())
    assert calls and all(query.lstrip().startswith("query ") and auth == "Bearer synthetic-key"
                         for _, query, auth in calls)


@pytest.mark.parametrize("status,expected", [(401, "отозван"), (403, "запретил"), (429, "лимит")])
def test_access_errors_are_redacted(status, expected):
    transport, _ = fixture_transport(status=status)
    async def read():
        client = PlayerokKeyClient("synthetic-key", http_transport=transport)
        try:
            with pytest.raises(PlayerokAccessError, match=expected) as exc:
                await client.get_me()
            assert "secret-must-not-escape" not in str(exc.value)
            if status == 429:
                assert exc.value.retry_after == 30
        finally:
            await client.close()
    asyncio.run(read())


def test_foreign_item_and_missing_pagination_fail_closed():
    async def read(transport):
        client = PlayerokKeyClient("synthetic-key", http_transport=transport)
        try:
            with pytest.raises(PlayerokAccessError):
                await client.get_deals(count=24, direction=ItemDealDirections.OUT)
        finally:
            await client.close()
    asyncio.run(read(fixture_transport(owner="other")[0]))
    asyncio.run(read(fixture_transport(malformed=True)[0]))


def test_readonly_summary_does_not_fetch_deleted_item():
    transport, calls = fixture_transport()
    async def read():
        client = PlayerokKeyClient("synthetic-key", http_transport=transport)
        try:
            page = await client.get_deal_summaries(count=10, direction=ItemDealDirections.OUT)
            assert page.total_count == 1 and page.deals[0].status is ItemDealStatuses.PAID
            assert page.deals[0].item is None
        finally:
            await client.close()
    asyncio.run(read())
    assert [name for name, _, _ in calls] == ["viewer", "Deals"]


def test_read_only_guard_rejects_mutation_and_redirect():
    async def run():
        transport = httpx.MockTransport(lambda request: httpx.Response(302, headers={"Location": "https://example.com"}))
        client = PlayerokKeyClient("synthetic-key", http_transport=transport)
        try:
            with pytest.raises(PlayerokAccessError):
                await client._http.post("https://public-api.playerok.com/v2/graphql",
                                        json={"query": "mutation Change { change }"})
            with pytest.raises(PlayerokAccessError):
                await client._http.post("https://example.com", json={"query": "query Test { viewer }"})
            with pytest.raises(PlayerokAccessError):
                await client.get_me()
        finally:
            await client.close()
    asyncio.run(run())


def test_readers_and_quantity_do_not_infer_units():
    transport, _ = fixture_transport()
    factory = lambda key: PlayerokKeyClient(key, http_transport=transport)
    history = PlayerokDealHistoryReader(factory, token="synthetic-key").читать_продажи()
    assert history["сделки"][0]["количество"] == {"значение": 5, "единица": "единиц"}
    chat = PlayerokChatReader(factory, token="synthetic-key")
    assert chat.читать_чаты()["чаты"][0]["чат_id"] == "chat-1"
    assert chat.читать_сообщения("chat-1")["сообщения"][0]["текст"] == "Привет"
    for raw in ({}, {"quantity": True, "unitName": "шт"}, {"quantity": 5}, {"quantity": 0, "unitName": "шт"}):
        assert _quantity(SimpleNamespace(raw={"quantity": raw})) is None


def test_key_precedes_legacy_and_never_appears_in_repr(monkeypatch):
    monkeypatch.setenv("PLAYEROK_API_KEY", "synthetic-key")
    monkeypatch.setenv("PLAYEROK_TOKEN", "old-token")
    access = получить_доступ_playerok()
    assert access.mode == "api_key" and access.secret == "synthetic-key"
    assert "synthetic-key" not in repr(access)
