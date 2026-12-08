"""Контракт read-only чтения чатов Playerok с fake-клиентом."""

from types import SimpleNamespace

import pytest


def _reader_type():
    from services.playerok_chat_reader import PlayerokChatReader

    return PlayerokChatReader


def test_read_chats_returns_bounded_fields_and_closes_the_client():
    calls = []

    class FakeClient:
        async def get_chats(self, *, count, type, status, after_cursor):
            calls.append(("get_chats", count, type, status, after_cursor))
            return SimpleNamespace(
                chats=[SimpleNamespace(
                    id="chat-001",
                    users=[SimpleNamespace(username="Покупатель")],
                    last_message=SimpleNamespace(
                        text="Здравствуйте <script>", created_at="2026-12-08T10:00:00Z",
                        user=SimpleNamespace(username="Покупатель"),
                    ),
                    unread_messages_counter=2,
                )],
            )

        async def mark_chat_as_read(self, *_args, **_kwargs):
            raise AssertionError("Чат нельзя автоматически отмечать прочитанным")

        async def send_message(self, *_args, **_kwargs):
            raise AssertionError("Просмотр чатов не должен отправлять сообщения")

        async def close(self):
            calls.append(("close",))

    reader = _reader_type()(lambda _token: FakeClient(), token="synthetic-test-token")

    result = reader.читать_чаты()

    assert result == {
        "чаты": [{
            "чат_id": "chat-001",
            "заголовок": "Покупатель",
            "предпросмотр": "Здравствуйте <script>",
            "непрочитано": 2,
            "дата": "2026-12-08T10:00:00Z",
        }],
    }
    assert calls == [("get_chats", 24, None, None, None), ("close",)]


def test_read_messages_only_reads_the_requested_chat_and_closes_the_client():
    calls = []

    class FakeClient:
        async def get_chat_messages(self, chat_id, *, count, after_cursor):
            calls.append(("get_chat_messages", chat_id, count, after_cursor))
            return SimpleNamespace(messages=[SimpleNamespace(
                id="message-001",
                text="Можно уточнить наличие?",
                created_at="2026-12-08T10:01:00Z",
                user=SimpleNamespace(username="Покупатель"),
            )])

        async def mark_chat_as_read(self, *_args, **_kwargs):
            raise AssertionError("Чтение сообщений не должно менять статус чата")

        async def send_message(self, *_args, **_kwargs):
            raise AssertionError("Просмотр сообщений не должен отвечать покупателю")

        async def close(self):
            calls.append(("close",))

    reader = _reader_type()(lambda _token: FakeClient(), token="synthetic-test-token")

    result = reader.читать_сообщения("chat-001")

    assert result == {
        "сообщения": [{
            "сообщение_id": "message-001",
            "отправитель": "Покупатель",
            "текст": "Можно уточнить наличие?",
            "дата": "2026-12-08T10:01:00Z",
        }],
    }
    assert calls == [("get_chat_messages", "chat-001", 24, None), ("close",)]


def test_missing_token_and_invalid_chat_id_are_rejected_before_client_creation():
    calls = []
    reader_type = _reader_type()

    with pytest.raises(ValueError, match="PLAYEROK_TOKEN"):
        reader_type(lambda token: calls.append(token), token=" ")

    reader = reader_type(lambda token: calls.append(token), token="synthetic-test-token")
    with pytest.raises(ValueError, match="ID чата"):
        reader.читать_сообщения("chat-001\n")

    assert calls == []
