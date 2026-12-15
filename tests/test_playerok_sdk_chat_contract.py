"""Контракт PyPlayerokAPI 1.1.5 на fake-транспорте без сети."""

import asyncio
from collections import deque
from types import SimpleNamespace

import pytest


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
