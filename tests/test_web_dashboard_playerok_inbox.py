"""Read-only HTTP contract for the explicitly refreshed Playerok inbox."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from system_status import КомпонентСостояния, Состояние, собрать_снимок
from web_dashboard import создать_сервер


TOKEN = "playerok-inbox-test-token-000000000000000000000000"


def _start(provider):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        TOKEN,
        порт=0,
        поставщик_чата_playerok=provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _get(server, path, *, token=TOKEN):
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}{path}",
        headers={"Authorization": f"Bearer {token}"} if token else {},
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        return response.status, json.loads(response.read().decode("utf-8")), response.headers


def test_inbox_requires_dashboard_auth_and_exposes_only_approved_fields():
    calls = []

    def provider(view, chat_id=None):
        calls.append((view, chat_id))
        if view == "чаты":
            return {"чаты": [{
                "чат_id": "chat-001", "заголовок": "Покупатель", "предпросмотр": "Вопрос",
                "непрочитано": 1, "дата": "2026-12-08T10:00:00Z", "token": "must-not-leak",
            }]}
        return {"сообщения": [{
            "сообщение_id": "message-001", "отправитель": "Покупатель",
            "текст": "Здравствуйте", "дата": "2026-12-08T10:01:00Z",
            "cookie": "must-not-leak",
        }]}

    server, thread = _start(provider)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            _get(server, "/api/playerok/inbox/chats", token="")
        assert error.value.code == 401
        assert calls == []

        status, chats, headers = _get(server, "/api/playerok/inbox/chats")
        assert status == 200
        assert chats == {"чаты": [{
            "чат_id": "chat-001", "заголовок": "Покупатель", "предпросмотр": "Вопрос",
            "непрочитано": 1, "дата": "2026-12-08T10:00:00Z",
        }]}
        assert headers["Cache-Control"] == "no-store"
        assert "must-not-leak" not in json.dumps(chats)

        status, messages, _headers = _get(
            server, "/api/playerok/inbox/messages?chat_id=chat-001",
        )
        assert status == 200
        assert messages == {"сообщения": [{
            "сообщение_id": "message-001", "отправитель": "Покупатель",
            "текст": "Здравствуйте", "дата": "2026-12-08T10:01:00Z",
        }]}
        assert calls == [("чаты", None), ("сообщения", "chat-001")]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_inbox_rejects_ambiguous_chat_ids_and_all_write_methods():
    calls = []
    server, thread = _start(lambda view, chat_id=None: calls.append((view, chat_id)) or {})
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            _get(server, "/api/playerok/inbox/messages?chat_id=a&chat_id=b")
        assert error.value.code == 400
        assert calls == []

        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/playerok/inbox/messages",
            data=b"{}",
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 405
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_duplicate_ids_after_normalization_are_rejected():
    def provider(view, chat_id):
        row = ({"чат_id": "id", "заголовок": "Чат", "предпросмотр": "Вопрос", "непрочитано": 2, "дата": ""}
               if view == "чаты" else {"сообщение_id": "id", "отправитель": "Автор", "текст": "Вопрос", "дата": ""})
        identity = "чат_id" if view == "чаты" else "сообщение_id"
        return {view: [row, {**row, identity: " id "}]}

    server, thread = _start(provider)
    try:
        for path in ("chats", "messages?chat_id=id"):
            with pytest.raises(urllib.error.HTTPError) as error:
                _get(server, "/api/playerok/inbox/" + path)
            assert error.value.code == 503
            assert "Вопрос" not in error.value.read().decode()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
