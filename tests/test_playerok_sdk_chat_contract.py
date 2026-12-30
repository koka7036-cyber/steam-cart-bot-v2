"""Контракт PyPlayerokAPI 1.1.5 на fake-транспорте без сети."""

import asyncio
from collections import deque
from importlib.metadata import PackageNotFoundError, version
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.usefixtures("isolated_playerok")


def test_pinned_listener_exposes_all_background_tasks_without_network(monkeypatch):
    try:
        sdk_version = version("PyPlayerokAPI")
    except PackageNotFoundError:
        pytest.skip("PyPlayerokAPI установлен только в отдельном SDK CI job")
    assert sdk_version == "1.1.5"

    from PyPlayerokAPI.stream import PlayerokAccountListener
    from playerok_monitor import _listener_background_tasks

    account = SimpleNamespace(
        transport=SimpleNamespace(_tmp_cert_path="", _proxy_string=None)
    )
    listener = PlayerokAccountListener(account)

    async def keep_running():
        await asyncio.Future()

    def start_worker(owner):
        owner._running = True
        owner._task = asyncio.create_task(keep_running())

    async def stop_worker(owner):
        owner._running = False
        if owner._task is not None and not owner._task.done():
            owner._task.cancel()
            await asyncio.gather(owner._task, return_exceptions=True)

    for owner in (listener._websocket, listener._deal_watcher, listener._review_watcher):
        monkeypatch.setattr(owner, "start", lambda owner=owner: start_worker(owner))
        monkeypatch.setattr(owner, "stop", lambda owner=owner: stop_worker(owner))

    async def exercise_listener():
        await listener.start()
        tasks = _listener_background_tasks(listener)
        assert len(tasks) == 5
        assert all(isinstance(task, asyncio.Task) and not task.done() for task in tasks)
        await listener.stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        assert all(task.done() for task in tasks)

    asyncio.run(exercise_listener())


def test_listing_status_names_match_pinned_sdk():
    enums = pytest.importorskip("PyPlayerokAPI.types.enums")
    from playerok_listing_status import STATUS_LABELS, observed_playerok_status

    assert {status.name for status in enums.ItemStatuses} == set(STATUS_LABELS)
    assert all(observed_playerok_status(status) == status.name for status in enums.ItemStatuses)


def test_chat_read_methods_use_queries_only_with_expected_filters_and_no_mutations():
    account_module = pytest.importorskip("PyPlayerokAPI.account")
    account = account_module.AccountClient.__new__(account_module.AccountClient)
    responses = deque([
        {"data": {"viewer": {"id": "seller-001", "username": "Seller"}}},
        {"data": {"user": {"id": "seller-001", "username": "Seller"}}},
        {"data": {"chats": {
            "chats": [{"id": "chat-001"}],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "totalCount": 1,
        }}},
        {"data": {"chat": {"id": "chat-001"}}},
        {"data": {"chatMessages": {
            "messages": [{"id": "message-001", "text": "Вопрос"}],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "totalCount": 1,
        }}},
    ])

    class FakeTransport:
        def __init__(self):
            self.calls = []

        async def request(self, *, method, payload):
            self.calls.append((method, payload))
            return SimpleNamespace(json=lambda: responses.popleft())

    transport = FakeTransport()
    account.transport = transport
    account._account_lock = asyncio.Lock()
    account._account_data = None
    account._account_last_update = 0

    async def exercise_reads():
        chats = await account.get_chats(count=24)
        chat = await account.get_chat("chat-001")
        messages = await account.get_chat_messages("chat-001", count=24)
        return chats, chat, messages

    chats, chat, messages = asyncio.run(exercise_reads())

    assert len(chats.chats) == 1 and chats.chats[0].id == "chat-001"
    assert chat.id == "chat-001"
    assert len(messages.messages) == 1 and messages.messages[0].text == "Вопрос"
    assert [(method, payload["operationName"]) for method, payload in transport.calls] == [
        ("post", "viewer"),
        ("get", "user"),
        ("get", "userChats"),
        ("get", "chat"),
        ("get", "chatMessages"),
    ]
    viewer_query = transport.calls[0][1]["query"].lower()
    assert "query" in viewer_query and "mutation" not in viewer_query
    assert transport.calls[2][1]["variables"]["pagination"]["first"] == 24
    assert transport.calls[2][1]["variables"]["filter"]["userId"] == "seller-001"
    assert transport.calls[3][1]["variables"]["id"] == "chat-001"
    assert transport.calls[4][1]["variables"]["filter"]["chatId"] == "chat-001"
    assert transport.calls[4][1]["variables"]["pagination"]["first"] == 24
    assert all(
        payload["operationName"] not in {"markChatAsRead", "createChatMessage"}
        for _method, payload in transport.calls
    )


def test_deal_read_uses_pinned_sdk_query_without_network():
    account_module = pytest.importorskip("PyPlayerokAPI.account")
    from PyPlayerokAPI.models.item import ItemDeal, Item
    from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses

    account = account_module.AccountClient.__new__(account_module.AccountClient)
    calls = []

    class FakeTransport:
        async def request(self, *, method, payload):
            calls.append((method, payload))
            return SimpleNamespace(json=lambda: {"data": {"deal": {
                "id": "deal-1", "status": "PAID", "direction": "OUT", "hasProblem": False,
            }}})

    account.transport = FakeTransport()
    result = asyncio.run(account.get_deal("deal-1"))
    assert type(result) is ItemDeal
    assert result.id == "deal-1" and result.status is ItemDealStatuses.PAID
    assert result.direction is ItemDealDirections.OUT and result.has_problem is False
    assert "item" in ItemDeal.model_fields and "user" in Item.model_fields
    assert len(calls) == 1 and calls[0][0] == "get"


def test_refund_verifier_uses_pinned_sdk_status_and_closes_transport(monkeypatch, tmp_path):
    pytest.importorskip("PyPlayerokAPI")
    from PyPlayerokAPI.models.item import ItemDeal
    from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
    from services import playerok_deal_reader as reader

    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic-only")
    calls = []
    deal = ItemDeal.model_construct(
        id="deal-1", direction=ItemDealDirections.OUT, status=ItemDealStatuses.ROLLED_BACK,
        has_problem=False, item=SimpleNamespace(id="listing-1", user=SimpleNamespace(id="seller-1")),
    )

    class Client:
        async def get_me(self, *, force_reload):
            calls.append(("me", force_reload))
            return SimpleNamespace(id="seller-1")

        async def get_deal(self, identity):
            calls.append(("deal", identity))
            return deal

        async def close(self):
            calls.append(("close",))

    monkeypatch.setattr(reader, "создать_sdk_клиент_playerok", lambda *args, **kwargs: Client())
    verify = reader.поставщик_сверки_возврата_playerok(tmp_path)
    record = {"deal_id": "deal-1", "item_id": "listing-1", "platform_status": "rolled_back",
              "fulfillment_status": "rolled_back"}
    assert verify("deal-1", record) is True
    assert calls == [("me", True), ("deal", "deal-1"), ("close",)]
    deal.status = ItemDealStatuses.PAID
    assert verify("deal-1", record) is False
