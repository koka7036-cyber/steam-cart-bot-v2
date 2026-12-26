"""Явный реестр удалённых ASF IPC для чтения через HTTPS."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import stat
import string
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
)
from services.asf_read_only_client import AsfReadOnlyClient, _read_json_response

_LIMIT_BYTES = 64 * 1024
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z", re.ASCII)
_BOT = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)
_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z", re.ASCII)
_KEYS = {"id", "название", "адрес", "переменная_пароля", "боты"}


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("В конфигурации ASF обнаружены повторяющиеся поля.")
        result[key] = value
    return result


def _read_config(path: str | Path) -> dict[str, object]:
    target = Path(path).expanduser().absolute()
    if _сетевой_путь(target) or _каталог_и_родители_обычные(target.parent) is not True:
        raise ValueError("Конфигурация ASF должна находиться в обычном локальном каталоге.")
    before = target.lstat()
    if not stat.S_ISREG(before.st_mode) or _точка_перенаправления(before) or before.st_size > _LIMIT_BYTES:
        raise ValueError("Конфигурация ASF не является обычным файлом допустимого размера.")
    with target.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened):
            raise ValueError("Файл конфигурации ASF изменился во время чтения.")
        contents = stream.read(_LIMIT_BYTES + 1)
        after = target.lstat()
    if (
        len(contents) > _LIMIT_BYTES or not os.path.samestat(opened, after)
        or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise ValueError("Файл конфигурации ASF изменился или превышает допустимый размер.")
    try:
        document = json.loads(contents.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Конфигурация ASF должна быть корректным UTF-8 JSON.") from None
    if not isinstance(document, dict) or set(document) != {"экземпляры"}:
        raise ValueError("Конфигурация ASF содержит неизвестные или отсутствующие разделы.")
    return document


def _valid_password_env(value: object) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        return False
    prefix, suffix = "ASF_REMOTE_", "_PASSWORD"
    if not value.startswith(prefix) or not value.endswith(suffix):
        return False
    middle = value[len(prefix):-len(suffix)]
    return bool(middle) and all(char in string.ascii_uppercase + string.digits + "_" for char in middle)


def _valid_url_path(path: str) -> bool:
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "" or parts[-2:] != ["Api", "Command"]:
        return False
    allowed = string.ascii_letters + string.digits + "._~-"
    return all(part not in ("", ".", "..") and all(char in allowed for char in part) for part in parts[1:-2])


def _valid_url(value: object) -> bool:
    if (
        not isinstance(value, str) or not 1 <= len(value) <= 2048
        or any(char.isspace() or unicodedata.category(char).startswith("C") for char in value)
        or "\\" in value or "?" in value or "#" in value
    ):
        return False
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        if (
            parsed.scheme != "https" or not host or "%" in host or parsed.netloc.endswith(":") or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or port == 0 or not _valid_url_path(parsed.path)
        ):
            return False
        authority = f"[{host}]" if ":" in host else host
        if port is not None:
            authority += f":{port}"
        if parsed.netloc.casefold() != authority.casefold():
            return False
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if len(host) > 253 or not all(_HOST_LABEL.fullmatch(label) for label in host.split(".")):
                return False
        return True
    except ValueError:
        return False


class _RemoteReadOnlyClient(AsfReadOnlyClient):
    """Не передавать отражённый IPC пароль в текстовом ответе."""

    __slots__ = ()

    def _contains_password(self, value: object) -> bool:
        pending = [value]
        while pending:
            item = pending.pop()
            if isinstance(item, str) and self._password and self._password in item:
                return True
            if isinstance(item, dict):
                pending.extend(item.keys())
                pending.extend(item.values())
            elif isinstance(item, (list, tuple)):
                pending.extend(item)
        return False

    def _get_json(self, url, **kwargs):
        payload = super()._get_json(url, **kwargs)
        if self._contains_password(payload):
            raise kwargs["error_type"]("Ответ ASF скрыт из-за конфиденциальных данных.")
        return payload

    def get_instance_status(self):
        status = super().get_instance_status()
        if self._contains_password(status):
            return {"состояние": "неверный ответ", "версия": None}
        return status

    def get_plugins(self):
        plugins = super().get_plugins()
        if self._contains_password(plugins):
            raise ValueError("Ответ ASF скрыт из-за конфиденциальных данных.")
        return plugins

    def _execute_read_only_status(self, command: str) -> tuple[bool, str]:
        if not self._command_address_is_valid():
            return False, "Некорректный адрес ASF IPC."
        if command not in {"status", "freepackages"} and not re.fullmatch(
            r"(?:status|queuestatus) [A-Za-z0-9_-]{1,128}", command, re.ASCII,
        ):
            return False, "Команда ASF не разрешена."
        response = None
        try:
            response = self._transport.post(
                self._command_url, json={"Command": command}, headers=self._headers(),
                timeout=self._timeout, allow_redirects=False, stream=True,
            )
            if type(response.status_code) is not int or not 200 <= response.status_code < 300:
                return False, "ASF IPC вернул неожиданный HTTP-статус."
            response.raise_for_status()
            payload = _read_json_response(
                response, limit=64 * 1024, error_type=ValueError,
                oversized_message="Ответ ASF превышает допустимый размер.",
                invalid_size_message="ASF IPC вернул некорректный размер ответа.",
                invalid_body_message="ASF IPC вернул некорректный JSON.",
            )
        except (ValueError, requests.RequestException):
            return False, "Не удалось безопасно прочитать ответ ASF IPC."
        except Exception:
            return False, "Ошибка чтения ответа ASF IPC."
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
        if not isinstance(payload, dict) or type(payload.get("Success")) is not bool:
            return False, "ASF IPC вернул неожиданный формат ответа."
        result = payload.get("Result", "")
        result = str(result) if isinstance(result, (dict, list)) else str(result or "")
        if self._password and self._password in result:
            return False, "Ответ ASF скрыт из-за конфиденциальных данных."
        return payload["Success"], result


class _RemoteInstance:
    __slots__ = ("id", "name", "address", "password_env", "bots")

    def __init__(self, instance_id: str, name: str, address: str, password_env: str, bots: tuple[str, ...]):
        self.id = instance_id
        self.name = name
        self.address = address
        self.password_env = password_env
        self.bots = bots

    def __repr__(self) -> str:
        return "<удалённый ASF IPC>"


class RemoteAsfRegistry:
    """Реестр маршрутов ASF. Секреты извлекаются только при создании клиента."""

    __slots__ = ("_instances", "_by_bot", "_environment", "_transport")

    def __init__(self, instances: tuple[_RemoteInstance, ...], environment: Mapping[str, str], transport: Any):
        self._instances = instances
        self._by_bot = {bot.casefold(): instance for instance in instances for bot in instance.bots}
        self._environment = environment
        self._transport = transport

    def __repr__(self) -> str:
        return f"RemoteAsfRegistry(экземпляров={len(self._instances)})"

    def list_public(self) -> tuple[dict[str, object], ...]:
        """Вернуть только имена и привязки, без адресов и паролей."""
        return tuple({"id": item.id, "название": item.name, "боты": item.bots} for item in self._instances)

    def client_for_bot(self, bot_name: str) -> AsfReadOnlyClient | None:
        """Создать клиент явно привязанного бота или вернуть None для неизвестного имени."""
        if not isinstance(bot_name, str) or not _BOT.fullmatch(bot_name):
            raise ValueError("Некорректное имя ASF-бота.")
        instance = self._by_bot.get(bot_name.casefold())
        if instance is None:
            return None
        return self._client_for_instance(instance)

    def _client_for_instance(self, instance: _RemoteInstance) -> AsfReadOnlyClient:
        matches = [key for key in self._environment if key.casefold() == instance.password_env.casefold()]
        if len(matches) != 1:
            raise ValueError("Пароль удалённого ASF не настроен однозначно.")
        password = self._environment[matches[0]]
        if (
            not isinstance(password, str) or not password.strip() or len(password) > 4096
            or any(unicodedata.category(char).startswith("C") for char in password)
        ):
            raise ValueError("Пароль удалённого ASF не настроен корректно.")
        return _RemoteReadOnlyClient(instance.address, password, transport=self._transport)

    def inspect_instance(self, instance_id: str, bot_names: list[str], *, expected_ids: dict[str, str] | None = None) -> dict:
        """Проверить выбранные профили одного экземпляра без команд и раскрытия секретов.

        Выбор ограничен восемью явно назначенными ботами. При недоступном IPC
        запросы профилей не выполняются. Без expected_ids подключение не означает
        подтверждение владельца SteamID. Результат не содержит адресов и паролей.
        """
        instance = next((item for item in self._instances if item.id == instance_id), None)
        if instance is None:
            raise ValueError("Экземпляр ASF не найден.")
        if not isinstance(bot_names, list) or not 1 <= len(bot_names) <= 8:
            raise ValueError("Выберите от 1 до 8 профилей ASF.")
        allowed = {bot.casefold(): bot for bot in instance.bots}
        selected = []
        for name in bot_names:
            if not isinstance(name, str) or not _BOT.fullmatch(name) or name.casefold() not in allowed:
                raise ValueError("Профиль не назначен выбранному экземпляру ASF.")
            canonical = allowed[name.casefold()]
            if canonical in selected:
                raise ValueError("Профили ASF не должны повторяться.")
            selected.append(canonical)
        if expected_ids is None:
            expected_ids = {}
        if not isinstance(expected_ids, dict) or any(
            name not in selected or not isinstance(value, str) or len(value) != 17
            or not value.isascii() or not value.isdigit() for name, value in expected_ids.items()
        ):
            raise ValueError("Ожидаемые SteamID64 должны относиться к выбранным профилям.")

        rows = [{"профиль": name, "состояние": "не проверен", "совпадает": None} for name in selected]
        try:
            client = self._client_for_instance(instance)
        except ValueError:
            return {"id": instance.id, "состояние": "не настроен", "версия": None, "профили": rows}
        status = client.get_instance_status()
        if status["состояние"] != "доступен":
            return {"id": instance.id, **status, "профили": rows}
        for row in rows:
            name = row["профиль"]
            try:
                if name in expected_ids:
                    binding = client.check_steam_id_binding(name, expected_ids[name])
                    row["состояние"] = binding["состояние"]
                    row["совпадает"] = binding["совпадает"]
                else:
                    summary = client.get_bot_connection_summary(name)
                    row["состояние"] = "подключен, владелец не сверялся" if summary["подключено"] else "не_подключен"
            except (ValueError, OSError):
                row["состояние"] = "ошибка проверки"
        return {"id": instance.id, **status, "профили": rows}


def _parse_remote_instances(
    entries: object, *, environment: Mapping[str, str] | None = None,
    transport: Any = requests, allow_empty: bool = False,
) -> RemoteAsfRegistry:
    """Проверить структуру без сетевых обращений и чтения значений паролей."""
    if not isinstance(entries, list) or not (0 if allow_empty else 1) <= len(entries) <= 16:
        raise ValueError("Нужно указать от 1 до 16 удалённых экземпляров ASF.")
    instances = []
    ids: set[str] = set()
    names: set[str] = set()
    bots_seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != _KEYS:
            raise ValueError("Запись удалённого ASF содержит неизвестные или отсутствующие поля.")
        instance_id, name = entry["id"], entry["название"]
        address, password_env, bots = entry["адрес"], entry["переменная_пароля"], entry["боты"]
        if not isinstance(instance_id, str) or not _ID.fullmatch(instance_id) or instance_id.casefold() in ids:
            raise ValueError("Некорректный или повторяющийся идентификатор удалённого ASF.")
        if (
            not isinstance(name, str) or not 1 <= len(name) <= 80 or name != name.strip()
            or any(unicodedata.category(char).startswith("C") for char in name)
            or name.casefold() in names
        ):
            raise ValueError("Некорректное или повторяющееся название удалённого ASF.")
        if not _valid_url(address):
            raise ValueError("Адрес удалённого ASF должен быть HTTPS URL команды IPC без учётных данных.")
        if not _valid_password_env(password_env):
            raise ValueError("Некорректное имя переменной пароля удалённого ASF.")
        if not isinstance(bots, list) or not 1 <= len(bots) <= 100:
            raise ValueError("Нужно указать от 1 до 100 ботов удалённого ASF.")
        for bot in bots:
            if not isinstance(bot, str) or not _BOT.fullmatch(bot) or bot.casefold() in bots_seen:
                raise ValueError("Некорректное или повторяющееся имя удалённого ASF-бота.")
            bots_seen.add(bot.casefold())
        ids.add(instance_id.casefold())
        names.add(name.casefold())
        instances.append(_RemoteInstance(instance_id, name, address, password_env, tuple(bots)))
    return RemoteAsfRegistry(tuple(instances), os.environ if environment is None else environment, transport)


def load_remote_instances(
    path: str | Path, *, environment: Mapping[str, str] | None = None, transport: Any = requests,
) -> RemoteAsfRegistry:
    """Загрузить настройки без сетевых обращений и чтения значений паролей."""
    return _parse_remote_instances(
        _read_config(path)["экземпляры"], environment=environment, transport=transport,
    )
