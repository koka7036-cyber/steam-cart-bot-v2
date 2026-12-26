"""Контракт read-only чтения чатов Playerok с fake-клиентом."""

import asyncio
import logging
from pathlib import Path
import shutil
import sys
import threading
from types import ModuleType, SimpleNamespace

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


def _page_reader(*, chats=None, messages=None):
    class FakeClient:
        async def get_chats(self, **kwargs):
            return SimpleNamespace(chats=chats)

        async def get_chat_messages(self, chat_id, **kwargs):
            return SimpleNamespace(messages=messages)

        async def close(self):
            pass

    return _reader_type()(lambda _token: FakeClient(), token="synthetic-test-token")


@pytest.mark.parametrize("view", ["чаты", "сообщения"])
def test_duplicate_ids_reject_the_whole_page(view):
    rows = [SimpleNamespace(id="id-1"), SimpleNamespace(id=" id-1 ")]
    reader = _page_reader(chats=rows, messages=rows)
    with pytest.raises(ValueError, match="повторный ID"):
        if view == "чаты":
            reader.читать_чаты()
        else:
            reader.читать_сообщения("chat-001")


def test_explicit_chat_mismatch_rejects_preview_and_messages():
    foreign = SimpleNamespace(id="message-1", chat_id="other-chat", text="Чужой текст")
    reader = _page_reader(
        chats=[SimpleNamespace(id="chat-001", last_message=foreign)],
        messages=[SimpleNamespace(id="message-0", chat_id="chat-001"), foreign],
    )
    for read in (reader.читать_чаты, lambda: reader.читать_сообщения("chat-001")):
        with pytest.raises(ValueError, match="другого чата") as error:
            read()
        assert "Чужой текст" not in str(error.value)
        assert "other-chat" not in str(error.value)


def test_event_initiator_is_not_a_message_sender():
    user = SimpleNamespace(username="Собеседник")
    rows = [
        SimpleNamespace(id="m1", event_by_user=user),
        SimpleNamespace(id="m2", user=user, event=SimpleNamespace(), chat_id="chat-001"),
        SimpleNamespace(id="m3", user=user, event=None, event_by_user=None, chat_id=None),
    ]
    messages = _page_reader(messages=rows).читать_сообщения("chat-001")["сообщения"]
    assert [m["отправитель"] for m in messages] == ["Системное событие", "Системное событие", "Собеседник"]


def test_missing_token_and_invalid_chat_id_are_rejected_before_client_creation():
    calls = []
    reader_type = _reader_type()

    with pytest.raises(ValueError, match="PLAYEROK_TOKEN"):
        reader_type(lambda token: calls.append(token), token=" ")

    reader = reader_type(lambda token: calls.append(token), token="synthetic-test-token")
    with pytest.raises(ValueError, match="ID чата"):
        reader.читать_сообщения("chat-001\n")

    assert calls == []


def test_missing_sdk_ca_file_uses_certifi_in_project_scoped_tempdir(tmp_path, monkeypatch):
    package_dir = tmp_path / "site-packages" / "PyPlayerokAPI"
    package_dir.mkdir(parents=True)
    shared_temp = tmp_path / "shared-temp"
    shared_temp.mkdir()
    shared_certificate = shared_temp / "cacert.pem"
    sentinel = b"shared certificate must remain untouched"
    shared_certificate.write_bytes(sentinel)
    certifi_bundle = tmp_path / "certifi" / "cacert.pem"
    certifi_bundle.parent.mkdir()
    certifi_bundle.write_bytes(b"trusted CA bundle")

    transport = ModuleType("PyPlayerokAPI.transport")
    original_tempfile = SimpleNamespace(gettempdir=lambda: str(shared_temp))
    transport.tempfile = original_tempfile
    transport.shutil = shutil
    transport.__file__ = str(package_dir / "transport.py")
    created_paths = []

    class FakeAccountClient:
        def __init__(self, *, token, requests_timeout, request_max_retries):
            assert token == "fake-token"
            assert requests_timeout == 8
            assert request_max_retries == 1
            target = Path(transport.tempfile.gettempdir()) / "cacert.pem"
            transport.shutil.copyfile(package_dir / "cacert.pem", target)
            created_paths.append(target)

        async def close(self):
            return None

    account = ModuleType("PyPlayerokAPI.account")
    account.AccountClient = FakeAccountClient
    package = ModuleType("PyPlayerokAPI")
    package.__path__ = []
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.transport", transport)
    monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(where=lambda: str(certifi_bundle)))

    from services.playerok_chat_reader import создать_sdk_клиент_playerok

    client = создать_sdk_клиент_playerok("fake-token", project_root=tmp_path)
    assert len(created_paths) == 1
    certificate_copy = created_paths[0]
    assert tmp_path / "var" / "runtime" / "playerok-inbox" in certificate_copy.parents
    assert certificate_copy.read_bytes() == b"trusted CA bundle"
    assert transport.tempfile is original_tempfile
    assert transport.shutil is shutil

    asyncio.run(client.close())

    assert not certificate_copy.exists()
    assert shared_certificate.read_bytes() == sentinel


def test_sdk_debug_log_does_not_expose_playerok_token(caplog):
    secret = "private-fake-token"
    logger = logging.getLogger("playerokapi")

    class FakeClient:
        async def get_chats(self, **_kwargs):
            logger.debug("request authorization=%s", secret)
            return SimpleNamespace(chats=[])

        async def close(self):
            return None

    reader = _reader_type()(lambda _token: FakeClient(), token=secret)

    with caplog.at_level(logging.DEBUG, logger="playerokapi"):
        reader.читать_чаты()

    assert secret not in caplog.text
    assert "***REDACTED***" in caplog.text


def test_provider_places_sdk_runtime_in_configured_project_data(tmp_path, monkeypatch):
    import services.playerok_chat_reader as reader_module

    seen = []

    class FakeClient:
        async def get_chats(self, **_kwargs):
            return SimpleNamespace(chats=[])

        async def close(self):
            return None

    def fake_client_factory(token, *, project_root=None):
        seen.append((token, project_root))
        return FakeClient()

    monkeypatch.setenv("PLAYEROK_TOKEN", "fake-token")
    monkeypatch.setattr(
        reader_module,
        "создать_sdk_клиент_playerok",
        fake_client_factory,
    )

    assert reader_module.поставщик_чата_playerok(
        "чаты", каталог_данных=tmp_path,
    ) == {"чаты": []}
    assert seen == [("fake-token", tmp_path)]


def test_concurrent_sdk_construction_restores_original_transport_modules(tmp_path, monkeypatch):
    package_dir = tmp_path / "site-packages" / "PyPlayerokAPI"
    package_dir.mkdir(parents=True)
    shared_temp = tmp_path / "shared-temp"
    shared_temp.mkdir()
    certifi_bundle = tmp_path / "certifi" / "cacert.pem"
    certifi_bundle.parent.mkdir()
    certifi_bundle.write_bytes(b"trusted CA bundle")
    first_constructor_entered = threading.Event()
    release_first_constructor = threading.Event()
    second_tempfile_read = threading.Event()
    second_lock_attempted = threading.Event()
    errors = []

    class TrackingTransport(ModuleType):
        def __getattribute__(self, name):
            if name == "tempfile" and threading.current_thread().name == "second-sdk-constructor":
                second_tempfile_read.set()
            return super().__getattribute__(name)

    transport = TrackingTransport("PyPlayerokAPI.transport")
    original_tempfile = SimpleNamespace(gettempdir=lambda: str(shared_temp))
    transport.tempfile = original_tempfile
    transport.shutil = shutil
    transport.__file__ = str(package_dir / "transport.py")

    class TrackingLock:
        def __init__(self):
            self._lock = threading.Lock()

        def __enter__(self):
            if threading.current_thread().name == "second-sdk-constructor":
                second_lock_attempted.set()
            self._lock.acquire()
            return self

        def __exit__(self, _exc_type, _exc_value, _traceback):
            self._lock.release()

    import services.playerok_chat_reader as reader_module

    monkeypatch.setattr(reader_module, "_SDK_CONSTRUCTOR_LOCK", TrackingLock())

    class FakeAccountClient:
        def __init__(self, *, token, requests_timeout, request_max_retries):
            if token == "first-token":
                first_constructor_entered.set()
                if not release_first_constructor.wait(timeout=5):
                    raise TimeoutError("Тест не освободил первый конструктор")
            target = Path(transport.tempfile.gettempdir()) / "cacert.pem"
            target.parent.mkdir(parents=True, exist_ok=True)
            transport.shutil.copyfile(package_dir / "cacert.pem", target)

        async def close(self):
            return None

    account = ModuleType("PyPlayerokAPI.account")
    account.AccountClient = FakeAccountClient
    package = ModuleType("PyPlayerokAPI")
    package.__path__ = []
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI", package)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.account", account)
    monkeypatch.setitem(sys.modules, "PyPlayerokAPI.transport", transport)
    monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(where=lambda: str(certifi_bundle)))

    from services.playerok_chat_reader import создать_sdk_клиент_playerok

    def create_and_close(token):
        try:
            client = reader_module.создать_sdk_клиент_playerok(token, project_root=tmp_path)
            asyncio.run(client.close())
        except Exception as error:  # noqa: BLE001 - собирать ошибку фонового тестового потока
            errors.append(error)

    first = threading.Thread(target=create_and_close, args=("first-token",), name="first-sdk-constructor")
    second = threading.Thread(target=create_and_close, args=("second-token",), name="second-sdk-constructor")
    first.start()
    observed_stale_read = False
    try:
        assert first_constructor_entered.wait(timeout=2)
        second.start()
        assert second_lock_attempted.wait(timeout=2)
        observed_stale_read = second_tempfile_read.is_set()
    finally:
        release_first_constructor.set()
        first.join(timeout=5)
        second.join(timeout=5)

    assert not first.is_alive()
    assert not second.is_alive()
    assert not errors
    assert not observed_stale_read
    assert transport.tempfile is original_tempfile
    assert transport.shutil is shutil
