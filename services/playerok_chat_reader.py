"""Явное read-only чтение чатов Playerok через закреплённый SDK."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import importlib
import inspect
import logging
import os
from collections.abc import Callable
from pathlib import Path
import tempfile
from threading import RLock
from types import SimpleNamespace
from typing import Any


_LIMIT_CHATS = 24
_LIMIT_MESSAGES = 24
_TIMEOUT_SECONDS = 20
_SDK_CONSTRUCTOR_LOCK = RLock()


class _TokenLogFilter(logging.Filter):
    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        if self._token in message:
            record.msg = message.replace(self._token, "***REDACTED***")
            record.args = ()
        return True


@contextmanager
def _маскировать_токен_в_логах(token: str):
    logger = logging.getLogger("playerokapi")
    token_filter = _TokenLogFilter(token)
    logger.addFilter(token_filter)
    try:
        yield
    finally:
        logger.removeFilter(token_filter)


class _SdkClientLease:
    """Удерживает временный CA bundle до закрытия транспорта SDK."""

    def __init__(self, client: Any, temporary_directory: tempfile.TemporaryDirectory) -> None:
        if not callable(getattr(client, "close", None)):
            temporary_directory.cleanup()
            raise ValueError("SDK-клиент Playerok не поддерживает закрытие транспорта")
        self._client = client
        self._temporary_directory = temporary_directory
        self._closed = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            result = self._client.close()
            if inspect.isawaitable(result):
                await result
        finally:
            self._temporary_directory.cleanup()


class PlayerokChatReader:
    """Вызывает только методы чтения; каждый запрос создаёт и закрывает SDK-клиент."""

    def __init__(
        self,
        client_factory: Callable[[str], Any],
        *,
        token: str,
        timeout_seconds: float = _TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(token, str) or not token.strip():
            raise ValueError("Для чтения Playerok требуется PLAYEROK_TOKEN")
        if not callable(client_factory):
            raise TypeError("Фабрика SDK-клиента Playerok должна быть вызываемой")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 1 <= timeout_seconds <= 60
        ):
            raise ValueError("Тайм-аут чтения Playerok должен быть от 1 до 60 секунд")
        self._token = token.strip()
        self._client_factory = client_factory
        self._timeout_seconds = float(timeout_seconds)

    def читать_чаты(self) -> dict[str, list[dict[str, Any]]]:
        """Вернуть одну страницу до 24 чатов после отдельного запроса оператора."""
        result = self._выполнить(
            lambda client: client.get_chats(
                count=_LIMIT_CHATS,
                type=None,
                status=None,
                after_cursor=None,
            ),
        )
        chats = getattr(result, "chats", None)
        if not isinstance(chats, list) or len(chats) > _LIMIT_CHATS:
            raise ValueError("SDK вернул неподтверждённый список чатов Playerok")

        output = []
        seen = set()
        for chat in chats:
            chat_id = _идентификатор(getattr(chat, "id", None), "ID чата")
            if chat_id in seen:
                raise ValueError("SDK вернул повторный ID чата Playerok")
            seen.add(chat_id)
            last_message = getattr(chat, "last_message", None)
            users = getattr(chat, "users", None)
            user = _автор_сообщения(last_message, chat_id)
            if user is None and isinstance(users, list) and users:
                user = users[0]
            unread = getattr(chat, "unread_messages_counter", 0)
            if unread is None:
                unread = 0
            if type(unread) is not int or unread < 0:
                raise ValueError("SDK вернул неподтверждённый счётчик непрочитанных сообщений")
            output.append({
                "чат_id": chat_id,
                "заголовок": _текст(getattr(user, "username", None), 128) or "Чат Playerok",
                "предпросмотр": _текст(
                    getattr(last_message, "text", None) if last_message is not None else None,
                    300,
                ),
                "непрочитано": unread,
                "дата": _текст(
                    getattr(last_message, "created_at", None) if last_message is not None else None,
                    64,
                ),
            })
        return {"чаты": output}

    def читать_сообщения(self, chat_id: str) -> dict[str, list[dict[str, str]]]:
        """Прочитать одну страницу до 24 сообщений, не помечая чат прочитанным."""
        safe_chat_id = _идентификатор(chat_id, "ID чата")
        result = self._выполнить(
            lambda client: client.get_chat_messages(
                safe_chat_id,
                count=_LIMIT_MESSAGES,
                after_cursor=None,
            ),
        )
        messages = getattr(result, "messages", None)
        if not isinstance(messages, list) or len(messages) > _LIMIT_MESSAGES:
            raise ValueError("SDK вернул неподтверждённый список сообщений Playerok")

        output = []
        seen = set()
        for message in messages:
            message_id = _идентификатор(getattr(message, "id", None), "ID сообщения")
            if message_id in seen:
                raise ValueError("SDK вернул повторный ID сообщения Playerok")
            seen.add(message_id)
            user = _автор_сообщения(message, safe_chat_id)
            output.append({
                "сообщение_id": message_id,
                "отправитель": _текст(getattr(user, "username", None), 128) or "Системное событие",
                "текст": _текст(getattr(message, "text", None), 2000),
                "дата": _текст(getattr(message, "created_at", None), 64),
            })
        return {"сообщения": output}

    def _выполнить(self, operation: Callable[[Any], Any]) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError("Синхронный адаптер Playerok нельзя вызывать из активного event loop")

        async def run() -> Any:
            client = self._client_factory(self._token)
            try:
                result = await asyncio.wait_for(
                    operation(client), timeout=self._timeout_seconds,
                )
            finally:
                close = getattr(client, "close", None)
                if not callable(close):
                    raise ValueError("SDK-клиент Playerok не поддерживает закрытие транспорта")
                closed = close()
                if inspect.isawaitable(closed):
                    await closed
            return result

        with _маскировать_токен_в_логах(self._token):
            return asyncio.run(run())


def создать_sdk_клиент_playerok(
    token: str,
    *,
    project_root: str | Path | None = None,
) -> Any:
    """Лениво создать SDK-клиент с временным CA bundle внутри проекта."""
    account_module = importlib.import_module("PyPlayerokAPI.account")
    transport_module = importlib.import_module("PyPlayerokAPI.transport")
    runtime_root = (
        Path(project_root).resolve()
        if project_root is not None
        else Path(__file__).resolve().parents[1]
    ) / "var" / "runtime" / "playerok-inbox"
    runtime_root.mkdir(parents=True, exist_ok=True)
    temporary_directory = tempfile.TemporaryDirectory(
        prefix="playerok-", dir=str(runtime_root),
    )

    module_path = getattr(transport_module, "__file__", None)
    packaged_ca = (
        Path(module_path).resolve().with_name("cacert.pem")
        if isinstance(module_path, str)
        else None
    )
    try:
        with _SDK_CONSTRUCTOR_LOCK:
            original_tempfile = getattr(transport_module, "tempfile", None)
            original_shutil = getattr(transport_module, "shutil", None)
            if original_tempfile is None or not callable(
                getattr(original_tempfile, "gettempdir", None)
            ):
                raise ValueError("SDK-транспорт Playerok не поддерживает временный каталог")

            original_copyfile = getattr(original_shutil, "copyfile", None)
            had_tempfile = hasattr(transport_module, "tempfile")
            had_shutil = hasattr(transport_module, "shutil")

            def copyfile(source: object, destination: object, *args: Any, **kwargs: Any):
                source_path = Path(os.fsdecode(source))
                if (
                    packaged_ca is not None
                    and source_path.resolve() == packaged_ca
                    and not packaged_ca.is_file()
                ):
                    certifi = importlib.import_module("certifi")
                    source = certifi.where()
                    if not Path(source).is_file():
                        raise FileNotFoundError("Пакет certifi не содержит CA bundle")
                return original_copyfile(source, destination, *args, **kwargs)

            class _ShutilProxy:
                def __getattr__(self, name: str) -> Any:
                    return getattr(original_shutil, name)

                def copyfile(self, source: object, destination: object, *args: Any, **kwargs: Any):
                    if not callable(original_copyfile):
                        raise ValueError("SDK-транспорт Playerok не поддерживает копирование сертификата")
                    return copyfile(source, destination, *args, **kwargs)

            transport_module.tempfile = SimpleNamespace(
                gettempdir=lambda: temporary_directory.name,
            )
            if had_shutil:
                transport_module.shutil = _ShutilProxy()
            try:
                client = account_module.AccountClient(
                    token=token,
                    requests_timeout=8,
                    request_max_retries=1,
                )
            finally:
                if had_tempfile:
                    transport_module.tempfile = original_tempfile
                else:
                    delattr(transport_module, "tempfile")
                if had_shutil:
                    transport_module.shutil = original_shutil
                elif hasattr(transport_module, "shutil"):
                    delattr(transport_module, "shutil")
        return _SdkClientLease(client, temporary_directory)
    except Exception:
        temporary_directory.cleanup()
        raise


def доступ_и_фабрика_playerok(legacy_factory, project_root=None):
    from services.playerok_credentials import получить_доступ_playerok
    access = получить_доступ_playerok()
    if not access.secret:
        raise ValueError("PLAYEROK_API_KEY или PLAYEROK_TOKEN не настроен")
    if access.mode == "api_key":
        from services.playerok_key_client import PlayerokKeyClient
        return access.secret, PlayerokKeyClient
    return access.secret, lambda value: legacy_factory(value, project_root=project_root)


def поставщик_чата_playerok(
    вид: str,
    chat_id: str | None = None,
    *,
    каталог_данных: str | Path | None = None,
) -> dict[str, Any]:
    """Создать клиента только при явном HTTP-действии Dashboard."""
    token, client_factory = доступ_и_фабрика_playerok(создать_sdk_клиент_playerok, каталог_данных)
    reader = PlayerokChatReader(client_factory, token=token)
    if вид == "чаты" and chat_id is None:
        return reader.читать_чаты()
    if вид == "сообщения" and chat_id is not None:
        return reader.читать_сообщения(chat_id)
    raise ValueError("Запрошен неизвестный вид данных Playerok")


def _автор_сообщения(message: Any, chat_id: str) -> Any:
    # В PyPlayerokAPI 1.1.5 есть фильтр chatId в запросе, но нет chat_id в ChatMessage.
    # Чат вложенной сделки не удостоверяет принадлежность сообщения.
    scope = getattr(message, "chat_id", None)
    if scope is not None and scope != chat_id:
        raise ValueError("SDK вернул сообщение другого чата Playerok")
    if any(getattr(message, field, None) is not None for field in ("event", "event_by_user", "event_to_user")):
        return None
    return getattr(message, "user", None)


def _идентификатор(value: Any, label: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 256
        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)
    ):
        raise ValueError(f"SDK вернул неподтверждённый {label}")
    return value.strip()


def _текст(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    clean = "".join(" " if ord(char) < 32 and char not in "\r\n\t" else char for char in value)
    return clean.strip()[:limit]
