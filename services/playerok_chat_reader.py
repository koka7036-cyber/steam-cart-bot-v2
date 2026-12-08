"""Явное read-only чтение чатов Playerok через закреплённый SDK."""
from __future__ import annotations

import asyncio
import inspect
import os
from collections.abc import Callable
from typing import Any


_LIMIT_CHATS = 24
_LIMIT_MESSAGES = 24
_TIMEOUT_SECONDS = 20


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
        for chat in chats:
            chat_id = _идентификатор(getattr(chat, "id", None), "ID чата")
            last_message = getattr(chat, "last_message", None)
            users = getattr(chat, "users", None)
            user = getattr(last_message, "user", None) if last_message is not None else None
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
        for message in messages:
            message_id = _идентификатор(getattr(message, "id", None), "ID сообщения")
            user = getattr(message, "user", None)
            if user is None:
                user = getattr(message, "event_by_user", None)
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

        return asyncio.run(run())


def создать_sdk_клиент_playerok(token: str) -> Any:
    """Лениво создать официальный по метаданным, неофициальный по статусу SDK-клиент."""
    from PyPlayerokAPI.account import AccountClient

    return AccountClient(
        token=token,
        requests_timeout=8,
        request_max_retries=1,
    )


def поставщик_чата_playerok(вид: str, chat_id: str | None = None) -> dict[str, Any]:
    """Создать клиента только при явном HTTP-действии Dashboard."""
    token = os.environ.get("PLAYEROK_TOKEN", "").strip()
    if not token:
        raise ValueError("PLAYEROK_TOKEN не настроен")
    reader = PlayerokChatReader(создать_sdk_клиент_playerok, token=token)
    if вид == "чаты" and chat_id is None:
        return reader.читать_чаты()
    if вид == "сообщения" and chat_id is not None:
        return reader.читать_сообщения(chat_id)
    raise ValueError("Запрошен неизвестный вид данных Playerok")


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
