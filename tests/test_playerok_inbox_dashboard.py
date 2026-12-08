from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from integrations.playerok_inbox_dashboard import (
    ОшибкаЧтенияВходящихPlayerok,
    PlayerokInboxReader,
)


class _User:
    def __init__(self, username: str):
        self.username = username


class _Message:
    def __init__(self, text: str, created_at: str, username: str):
        self.text = text
        self.created_at = created_at
        self.user = _User(username)


class _Chat:
    def __init__(self, chat_id: str, last_message: _Message, unread: int = 0):
        self.id = chat_id
        self.last_message = last_message
        self.unread_messages_counter = unread


class _Page:
    def __init__(self, field: str, records: list[object]):
        setattr(self, field, records)


class _FakeClient:
    def __init__(self):
        self.calls: list[tuple[object, ...]] = []
        self.closed = False
        self.chat = _Chat(
            "chat-001",
            _Message("Есть в наличии?", "2026-12-08T00:00:00Z", "buyer-1"),
            2,
        )

    async def get_chats(self, *, count: int):
        self.calls.append(("get_chats", count))
        return _Page("chats", [self.chat])

    async def get_chat_messages(self, chat_id: str, *, count: int):
        self.calls.append(("get_chat_messages", chat_id, count))
        return _Page("messages", [self.chat.last_message])

    async def close(self):
        self.closed = True

    async def send_message(self, **_kwargs):
        raise AssertionError("Просмотр чатов не должен отправлять сообщения")

    async def mark_chat_as_read(self, **_kwargs):
        raise AssertionError("Просмотр чатов не должен менять статус прочтения")


def test_reader_uses_bounded_sdk_get_methods_and_closes_client():
    client = _FakeClient()
    reader = PlayerokInboxReader(
        lambda: "fake-token",
        client_factory=lambda token: client if token == "fake-token" else None,
    )

    chats = reader.получить_чаты()
    messages = reader.получить_сообщения("chat-001")

    assert chats["чаты"] == [{
        "chat_id": "chat-001",
        "последнее_сообщение_от": "buyer-1",
        "последнее_сообщение": "Есть в наличии?",
        "дата_последнего_сообщения": "2026-12-08T00:00:00Z",
        "непрочитано": 2,
    }]
    assert messages["сообщения"] == [{
        "автор": "buyer-1",
        "текст": "Есть в наличии?",
        "создано": "2026-12-08T00:00:00Z",
    }]
    assert client.calls == [
        ("get_chats", 24),
        ("get_chat_messages", "chat-001", 24),
    ]
    assert client.closed is True


def test_reader_rejects_control_characters_before_creating_sdk_client():
    factory_calls = []
    reader = PlayerokInboxReader(
        lambda: "fake-token",
        client_factory=lambda token: factory_calls.append(token),
    )

    with pytest.raises(ValueError, match="Идентификатор чата"):
        reader.получить_сообщения("chat-001\nmark-read")

    assert factory_calls == []


def test_sdk_certificate_copy_stays_inside_project_and_is_removed(tmp_path, monkeypatch):
    shared_temp = tmp_path / "shared-temp"
    shared_temp.mkdir()
    shared_certificate = shared_temp / "cacert.pem"
    sentinel = b"existing shared certificate must remain untouched"
    shared_certificate.write_bytes(sentinel)

    captured_paths: list[Path] = []
    transport = ModuleType("PyPlayerokAPI.transport")
    original_tempfile_binding = SimpleNamespace(gettempdir=lambda: str(shared_temp))
    transport.tempfile = original_tempfile_binding

    class _SdkClient(_FakeClient):
        def __init__(self, *, token: str, requests_timeout: int, request_max_retries: int):
            super().__init__()
            assert token == "fake-token"
            assert requests_timeout == 10
            assert request_max_retries == 1
            self.certificate = Path(transport.tempfile.gettempdir()) / "cacert.pem"
            self.certificate.parent.mkdir(parents=True, exist_ok=True)
            self.certificate.write_bytes(b"private SDK certificate")
            captured_paths.append(self.certificate)

    account = ModuleType("PyPlayerokAPI.account")
    account.AccountClient = _SdkClient
    package = ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account.__path__ = []
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.transport", transport)

    reader = PlayerokInboxReader(lambda: "fake-token", project_root=tmp_path)
    result = reader.получить_чаты()

    assert result["источник"] == "Playerok"
    assert len(captured_paths) == 1
    assert tmp_path in captured_paths[0].parents
    assert not captured_paths[0].exists()
    assert shared_certificate.read_bytes() == sentinel
    assert transport.tempfile is original_tempfile_binding


def test_reader_uses_certifi_bundle_when_pypi_package_omits_sdk_ca_file(tmp_path, monkeypatch):
    import shutil

    package_dir = tmp_path / "site-packages" / "PyPlayerokAPI"
    package_dir.mkdir(parents=True)
    certifi_bundle = tmp_path / "certifi" / "cacert.pem"
    certifi_bundle.parent.mkdir()
    certifi_bundle.write_bytes(b"trusted CA bundle")
    monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(where=lambda: str(certifi_bundle)))

    transport = ModuleType("PyPlayerokAPI.transport")
    transport.__file__ = str(package_dir / "transport.py")
    original_tempfile_binding = SimpleNamespace(gettempdir=lambda: str(tmp_path))
    transport.tempfile = original_tempfile_binding
    original_shutil_binding = shutil
    transport.shutil = original_shutil_binding
    captured_paths: list[Path] = []

    class _SdkClient(_FakeClient):
        def __init__(self, *, token: str, requests_timeout: int, request_max_retries: int):
            super().__init__()
            assert token == "fake-token"
            assert requests_timeout == 10
            assert request_max_retries == 1
            target = Path(transport.tempfile.gettempdir()) / "cacert.pem"
            transport.shutil.copyfile(package_dir / "cacert.pem", target)
            captured_paths.append(target)

    account = ModuleType("PyPlayerokAPI.account")
    account.AccountClient = _SdkClient
    package = ModuleType("PyPlayerokAPI")
    package.__path__ = []
    account.__path__ = []
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.transport", transport)

    reader = PlayerokInboxReader(lambda: "fake-token", project_root=tmp_path)
    result = reader.получить_чаты()

    assert result["источник"] == "Playerok"
    assert len(captured_paths) == 1
    assert tmp_path in captured_paths[0].parents
    assert not captured_paths[0].exists()
    assert transport.tempfile is original_tempfile_binding
    assert transport.shutil is original_shutil_binding


def test_reader_does_not_expose_sdk_error_details_or_token():
    secret = "private-fake-token"

    class _BrokenClient(_FakeClient):
        async def get_chats(self, *, count: int):
            raise RuntimeError(f"request failed with {secret}")

    with pytest.raises(ОшибкаЧтенияВходящихPlayerok) as error:
        PlayerokInboxReader(
            lambda: secret,
            client_factory=lambda _token: _BrokenClient(),
        ).получить_чаты()

    assert secret not in str(error.value)
    assert str(error.value) == "Не удалось прочитать чаты Playerok"


def test_sdk_debug_logs_redact_playerok_token(caplog):
    secret = "private-log-token"

    class _LoggingClient(_FakeClient):
        async def get_chats(self, *, count: int):
            logging.getLogger("playerokapi").debug("Ошибка запроса: %s", secret)
            raise RuntimeError("network failure")

    with caplog.at_level(logging.DEBUG, logger="playerokapi"):
        with pytest.raises(ОшибкаЧтенияВходящихPlayerok):
            PlayerokInboxReader(
                lambda: secret,
                client_factory=lambda _token: _LoggingClient(),
            ).получить_чаты()

    assert secret not in caplog.text
    assert "***REDACTED***" in caplog.text
