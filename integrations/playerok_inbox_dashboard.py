"""Ручное чтение чатов Playerok для локальной read-only панели."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager
import importlib
import inspect
import logging
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
from typing import Any, Callable, Mapping


_КОЛИЧЕСТВО_ЗАПИСЕЙ = 24
_МАКС_ИДЕНТИФИКАТОР = 256
_МАКС_ТЕКСТ_СООБЩЕНИЯ = 2000
_РАЗДЕЛИТЕЛИ_УПРАВЛЕНИЯ = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_ЗАМОК_КОНСТРУКТОРА_SDK = RLock()


class _ФильтрТокена(logging.Filter):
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
    redact_filter = _ФильтрТокена(token)
    logger.addFilter(redact_filter)
    try:
        yield
    finally:
        logger.removeFilter(redact_filter)


class ОшибкаЧтенияВходящихPlayerok(RuntimeError):
    """Безопасная для интерфейса ошибка чтения входящих сообщений."""


def _поле(значение: object, имя: str, по_умолчанию: Any = None) -> Any:
    if isinstance(значение, Mapping):
        return значение.get(имя, по_умолчанию)
    return getattr(значение, имя, по_умолчанию)


def _текст(значение: object, предел: int, резерв: str = "") -> str:
    if not isinstance(значение, str):
        return резерв
    return _РАЗДЕЛИТЕЛИ_УПРАВЛЕНИЯ.sub(" ", значение).strip()[:предел]


def _идентификатор_чата(значение: object) -> str:
    if not isinstance(значение, str):
        raise ValueError("Идентификатор чата Playerok задан некорректно")
    value = _текст(значение, _МАКС_ИДЕНТИФИКАТОР)
    if not value or value != значение.strip():
        raise ValueError("Идентификатор чата Playerok задан некорректно")
    return value


def _сводка_чата(чат: object) -> dict[str, Any]:
    chat_id = _идентификатор_чата(_поле(чат, "id"))
    last_message = _поле(чат, "last_message")
    author = _поле(_поле(last_message, "user"), "username")
    unread = _поле(чат, "unread_messages_counter", 0)
    if isinstance(unread, bool) or not isinstance(unread, int) or unread < 0:
        unread = 0
    return {
        "chat_id": chat_id,
        "последнее_сообщение_от": _текст(author, 100, "Участник чата"),
        "последнее_сообщение": _текст(_поле(last_message, "text"), 180),
        "дата_последнего_сообщения": _текст(_поле(last_message, "created_at"), 80),
        "непрочитано": min(unread, 1_000_000),
    }


def _сводка_сообщения(сообщение: object) -> dict[str, str]:
    return {
        "автор": _текст(_поле(_поле(сообщение, "user"), "username"), 100, "Участник чата"),
        "текст": _текст(_поле(сообщение, "text"), _МАКС_ТЕКСТ_СООБЩЕНИЯ),
        "создано": _текст(_поле(сообщение, "created_at"), 80),
    }


class PlayerokInboxReader:
    """Выполняет только два подтверждённых GET-запроса по явному действию."""

    def __init__(
        self,
        token_provider: Callable[[], str] | None = None,
        *,
        project_root: str | Path | None = None,
        client_factory: Callable[[str], object] | None = None,
    ) -> None:
        self._token_provider = token_provider or (lambda: os.getenv("PLAYEROK_TOKEN", ""))
        self._project_root = Path(project_root).resolve() if project_root else Path(__file__).resolve().parents[1]
        self._client_factory = client_factory

    def получить_чаты(self) -> dict[str, Any]:
        token = self._получить_токен()
        with _маскировать_токен_в_логах(token):
            return asyncio.run(self._прочитать_чаты(token))

    def получить_сообщения(self, chat_id: str) -> dict[str, Any]:
        safe_chat_id = _идентификатор_чата(chat_id)
        token = self._получить_токен()
        with _маскировать_токен_в_логах(token):
            return asyncio.run(self._прочитать_сообщения(token, safe_chat_id))

    def _получить_токен(self) -> str:
        try:
            token = self._token_provider()
        except Exception:
            raise ОшибкаЧтенияВходящихPlayerok("Не удалось получить настройки Playerok") from None
        if not isinstance(token, str) or not token.strip():
            raise ОшибкаЧтенияВходящихPlayerok("В настройках не задан токен Playerok")
        return token.strip()

    async def _прочитать_чаты(self, token: str) -> dict[str, Any]:
        try:
            async with self._клиент(token) as client:
                page = await client.get_chats(count=_КОЛИЧЕСТВО_ЗАПИСЕЙ)
                chats = _поле(page, "chats")
                if not isinstance(chats, (list, tuple)):
                    raise ValueError("SDK вернул неподтверждённый список чатов")
                rows = [_сводка_чата(chat) for chat in chats[:_КОЛИЧЕСТВО_ЗАПИСЕЙ]]
            return {"источник": "Playerok", "чаты": rows}
        except ОшибкаЧтенияВходящихPlayerok:
            raise
        except Exception:
            raise ОшибкаЧтенияВходящихPlayerok("Не удалось прочитать чаты Playerok") from None

    async def _прочитать_сообщения(self, token: str, chat_id: str) -> dict[str, Any]:
        try:
            async with self._клиент(token) as client:
                page = await client.get_chat_messages(chat_id, count=_КОЛИЧЕСТВО_ЗАПИСЕЙ)
                messages = _поле(page, "messages") or ()
                if not isinstance(messages, (list, tuple)):
                    raise ValueError("SDK вернул неподтверждённый список сообщений")
                rows = [_сводка_сообщения(message) for message in messages[:_КОЛИЧЕСТВО_ЗАПИСЕЙ]]
            return {"источник": "Playerok", "chat_id": chat_id, "сообщения": rows}
        except ОшибкаЧтенияВходящихPlayerok:
            raise
        except Exception:
            raise ОшибкаЧтенияВходящихPlayerok("Не удалось прочитать сообщения Playerok") from None

    @asynccontextmanager
    async def _клиент(self, token: str):
        if self._client_factory is not None:
            client = self._client_factory(token)
            try:
                yield client
            finally:
                await self._закрыть(client)
            return

        try:
            account_module = importlib.import_module("PyPlayerokAPI.account")
            transport_module = importlib.import_module("PyPlayerokAPI.transport")
            client_type = account_module.AccountClient
        except Exception:
            raise ОшибкаЧтенияВходящихPlayerok(
                "Не установлен необязательный пакет PyPlayerokAPI==1.1.5"
            ) from None

        runtime_root = self._project_root / "var" / "runtime" / "playerok-inbox"
        try:
            runtime_root.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise ОшибкаЧтенияВходящихPlayerok(
                "Не удалось подготовить временную папку Playerok внутри проекта"
            ) from None

        try:
            with TemporaryDirectory(prefix="playerok-", dir=runtime_root) as private_temp:
                with _ЗАМОК_КОНСТРУКТОРА_SDK:
                    original_tempfile = transport_module.tempfile
                    original_shutil = getattr(transport_module, "shutil", None)
                    transport_module.tempfile = SimpleNamespace(
                        gettempdir=lambda: private_temp,
                    )
                    if original_shutil is not None and callable(
                        getattr(original_shutil, "copyfile", None)
                    ):
                        original_copyfile = original_shutil.copyfile

                        def copyfile(source: object, destination: object, *args: Any, **kwargs: Any):
                            source_path = Path(os.fsdecode(source))
                            module_path = getattr(transport_module, "__file__", None)
                            packaged_ca = (
                                Path(module_path).resolve().with_name("cacert.pem")
                                if isinstance(module_path, str)
                                else None
                            )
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

                        transport_module.shutil = SimpleNamespace(copyfile=copyfile)
                    try:
                        client = client_type(
                            token=token,
                            requests_timeout=10,
                            request_max_retries=1,
                        )
                    finally:
                        transport_module.tempfile = original_tempfile
                        if original_shutil is not None:
                            transport_module.shutil = original_shutil
                try:
                    yield client
                finally:
                    await self._закрыть(client)
        except ОшибкаЧтенияВходящихPlayerok:
            raise
        except Exception:
            raise ОшибкаЧтенияВходящихPlayerok(
                "Не удалось безопасно подготовить подключение Playerok"
            ) from None

    @staticmethod
    async def _закрыть(client: object) -> None:
        close = getattr(client, "close", None)
        if not callable(close):
            return
        try:
            result = close()
            if inspect.isawaitable(result):
                await result
        except Exception:
            # Не заменяем исходный результат чтения подробностями SDK.
            return
