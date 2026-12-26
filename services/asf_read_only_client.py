"""Изолированный read-only IPC-клиент для одного экземпляра ASF."""
from __future__ import annotations

import ipaddress
import json
import math
import re
import unicodedata
from typing import Any, Type
from urllib.parse import quote, urlsplit, urlunsplit

import requests

from services.steam_asf_inventory_adapter import parse_asf_inventory_response
from steam_inventory import SteamInventoryPaginationError


_COMMAND_SUFFIX = "/Api/Command"
_TIMEOUT_SECONDS = 15
_MAX_ASF_PLUGINS_RESPONSE_BYTES = 64 * 1024
_MAX_ASF_JSON_RESPONSE_BYTES = 16 * 1024 * 1024
_ASF_PLUGIN_NAME = re.compile(r"[\w .()+-]+\Z", re.UNICODE)
_ASF_PLUGIN_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z")
_ASF_PLUGIN_SECRET_WORD = re.compile(
    r"(?i)(?:bearer|token|secret|password|credential|cookie|api[_ -]?key)"
)
_ASF_PLUGIN_TOKEN = re.compile(r"(?i)(?<![A-Za-z0-9])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9])")


class _AsfIdentityReadError(ValueError):
    """Тип для ошибок IPC identity, не смешиваемый с ошибками JSON decoder."""


class _AsfPluginReadError(ValueError):
    """Безопасная ошибка чтения списка ASF-плагинов."""


def _read_json_response(
    response,
    *,
    limit: int,
    error_type: Type[Exception],
    oversized_message: str,
    invalid_size_message: str,
    invalid_body_message: str,
) -> Any:
    """Прочитать JSON-ответ ASF с жёсткой границей памяти."""
    headers = getattr(response, "headers", {})
    content_length = headers.get("Content-Length") if hasattr(headers, "get") else None
    if content_length is not None:
        if (
            not isinstance(content_length, str)
            or not content_length.isascii()
            or not content_length.isdecimal()
        ):
            raise error_type(invalid_size_message)
        if len(content_length) > 20 or int(content_length) > limit:
            raise error_type(oversized_message)

    body = bytearray()
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if not isinstance(chunk, bytes):
            raise error_type(invalid_body_message)
        if len(body) + len(chunk) > limit:
            raise error_type(oversized_message)
        body.extend(chunk)
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise error_type(invalid_body_message) from None


def valid_asf_instance_version(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,10}){1,3}", value) is not None


def safe_asf_plugin_field(value: Any, *, version: bool = False) -> str | None:
    """Проверить видимое имя или версию ASF без передачи путей и секретов."""
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized or any(unicodedata.category(char).startswith("C") for char in normalized):
        return None
    if _ASF_PLUGIN_SECRET_WORD.search(normalized) or _ASF_PLUGIN_TOKEN.search(normalized):
        return None
    if version:
        return normalized if _ASF_PLUGIN_VERSION.fullmatch(normalized) else None
    if (
        len(normalized) > 128
        or _ASF_PLUGIN_NAME.fullmatch(normalized) is None
    ):
        return None
    return normalized


def _safe_address(address: str) -> bool:
    if not isinstance(address, str) or any(ord(char) < 32 for char in address):
        return False
    try:
        parsed = urlsplit(address)
        hostname = parsed.hostname
        if (
            not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            return False
        if parsed.scheme.lower() == "https":
            return True
        if parsed.scheme.lower() != "http":
            return False
        hostname = hostname.rstrip(".").lower()
        if hostname == "localhost":
            return True
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _valid_bot_name(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= 128
        and all(not char.isspace() and char not in "\r\n;|&<>" for char in value)
        and value not in {".", ".."}
        and "/" not in value
        and "\\" not in value
    )


def valid_asf_exact_bot_name(value: object) -> bool:
    """Имя одного бота без селекторов ASF и разделителей групп."""
    return (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", value) is not None
            and value.casefold() not in {"all", "online", "offline"})


def _normalize_bot_name(value: Any) -> str | None:
    name = str(value or "").strip()
    return name if _valid_bot_name(name) else None


class AsfReadOnlyClient:
    """Один ASF IPC endpoint с независимыми параметрами и только read-only API.

    Пароль хранится только в памяти процесса. Клиент намеренно не предлагает
    произвольную консоль ASF, Steam Guard или методы изменения состояния.
    """

    __slots__ = ("_command_url", "_password", "_timeout", "_transport")

    def __init__(
        self,
        command_url: str,
        password: str = "",
        timeout: int | float = _TIMEOUT_SECONDS,
        transport: Any = requests,
    ) -> None:
        if not isinstance(command_url, str):
            raise ValueError("Адрес ASF IPC должен быть строкой.")
        if not isinstance(password, str):
            raise ValueError("Пароль ASF IPC должен быть строкой.")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError("Таймаут ASF IPC задан некорректно.")
        if not callable(getattr(transport, "get", None)) or not callable(
            getattr(transport, "post", None)
        ):
            raise ValueError("Транспорт ASF IPC должен поддерживать GET и POST.")
        self._command_url = command_url
        self._password = password
        self._timeout = timeout
        self._transport = transport

    def __repr__(self) -> str:
        return "AsfReadOnlyClient(<конфигурация IPC скрыта>)"

    def _headers(self) -> dict[str, str] | None:
        return {"Authentication": self._password} if self._password else None

    def _command_address_is_valid(self) -> bool:
        if not _safe_address(self._command_url):
            return False
        try:
            parsed = urlsplit(self._command_url)
        except ValueError:
            return False
        return not parsed.query and parsed.path.rstrip("/").endswith(_COMMAND_SUFFIX)

    def _execute_read_only_status(self, command: str) -> tuple[bool, str]:
        if not self._command_address_is_valid():
            return False, "Удалённый ASF IPC требует HTTPS."
        try:
            response = self._transport.post(
                self._command_url,
                json={"Command": command},
                headers=self._headers(),
                timeout=self._timeout,
                allow_redirects=False,
            )
            status_code = getattr(response, "status_code", None)
            if type(status_code) is not int or not 200 <= status_code < 300:
                return False, "ASF IPC вернул неожиданный HTTP-статус."
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            return False, f"ASF IPC недоступен: {type(exc).__name__}"
        except ValueError:
            return False, "ASF IPC вернул некорректный JSON."
        except Exception as exc:
            return False, f"Ошибка ASF IPC: {type(exc).__name__}"

        if not isinstance(payload, dict):
            return False, "ASF IPC вернул неожиданный формат ответа."
        success = payload.get("Success")
        if type(success) is not bool:
            return False, "ASF IPC вернул неожиданный формат ответа."
        result = payload.get("Result", "")
        if isinstance(result, (dict, list)):
            result = str(result)
        else:
            result = str(result or "")
        return success, result

    def check_availability(self) -> tuple[bool, str]:
        """Выполнить только документированную read-only команду `status`."""
        return self._execute_read_only_status("status")

    def get_bot_status(self, bot_name: str) -> tuple[bool, str]:
        name = _normalize_bot_name(bot_name)
        if name is None:
            return False, "Некорректное имя бота ASF."
        return self._execute_read_only_status(f"status {name}")

    def get_freepackages_version(self) -> tuple[bool, str]:
        """Выполнить только документированную read-only команду версии FreePackages."""
        return self._execute_read_only_status("freepackages")

    def get_freepackages_queue_status(self, bot_name: str) -> tuple[bool, str]:
        """Прочитать очередь FreePackages для одного уже выбранного ASF-бота."""
        name = _normalize_bot_name(bot_name)
        if name is None:
            return False, "Некорректное имя профиля ASF для чтения очереди FreePackages."
        return self._execute_read_only_status(f"queuestatus {name}")

    def _get_url(self, suffix: str, error_type: Type[Exception], error_message: str) -> str:
        if not _safe_address(self._command_url):
            raise error_type(error_message)
        try:
            parsed = urlsplit(self._command_url)
        except ValueError:
            raise error_type(error_message) from None
        command_path = parsed.path.rstrip("/")
        if parsed.query or not command_path.endswith(_COMMAND_SUFFIX):
            raise error_type(error_message)
        prefix = command_path[:-len(_COMMAND_SUFFIX)]
        path = f"{prefix}{suffix}"
        return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))

    def _get_json(
        self,
        url: str,
        *,
        error_type: Type[Exception],
        invalid_status_message: str,
        request_error_message: str,
        invalid_json_message: str,
    ) -> Any:
        response = None
        try:
            response = self._transport.get(
                url,
                headers=self._headers(),
                timeout=self._timeout,
                allow_redirects=False,
                stream=True,
            )
            status_code = getattr(response, "status_code", None)
            if type(status_code) is not int or not 200 <= status_code < 300:
                raise error_type(invalid_status_message)
            response.raise_for_status()
            return _read_json_response(
                response,
                limit=_MAX_ASF_JSON_RESPONSE_BYTES,
                error_type=error_type,
                oversized_message="Ответ ASF превышает допустимый размер.",
                invalid_size_message="ASF IPC вернул некорректный размер ответа.",
                invalid_body_message=invalid_json_message,
            )
        except error_type:
            raise
        except requests.RequestException as exc:
            raise error_type(f"{request_error_message}: {type(exc).__name__}.") from None
        except ValueError:
            raise error_type(invalid_json_message) from None
        except Exception as exc:
            raise error_type(f"{request_error_message}: {type(exc).__name__}.") from None
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

    def get_instance_status(self) -> dict[str, str | None]:
        response = None
        try:
            url = self._get_url("/Api/ASF", ValueError, "Некорректный адрес ASF IPC.")
            response = self._transport.get(
                url, headers=self._headers(), timeout=self._timeout,
                allow_redirects=False, stream=True,
            )
        except (ValueError, requests.RequestException):
            return {"состояние": "недоступен", "версия": None}
        except Exception:
            return {"состояние": "недоступен", "версия": None}

        try:
            if response.status_code in {401, 403}:
                return {"состояние": "нет доступа", "версия": None}
            if response.status_code != 200:
                return {"состояние": "недоступен", "версия": None}
            response.raise_for_status()
            try:
                payload = _read_json_response(
                    response,
                    limit=_MAX_ASF_PLUGINS_RESPONSE_BYTES,
                    error_type=ValueError,
                    oversized_message="Ответ статуса ASF превышает допустимый размер.",
                    invalid_size_message="ASF IPC вернул некорректный размер ответа.",
                    invalid_body_message="ASF IPC вернул некорректный JSON.",
                )
            except ValueError:
                return {"состояние": "неверный ответ", "версия": None}
            result = payload.get("Result") if isinstance(payload, dict) and payload.get("Success") is True else None
            version = result.get("Version") if isinstance(result, dict) else None
            if not valid_asf_instance_version(version):
                return {"состояние": "неверный ответ", "версия": None}
            return {"состояние": "доступен", "версия": version}
        except requests.RequestException:
            return {"состояние": "недоступен", "версия": None}
        except Exception:
            return {"состояние": "недоступен", "версия": None}
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

    def get_inventory(self, bot_name: str) -> dict[str, Any]:
        name = _normalize_bot_name(bot_name)
        if name is None:
            raise SteamInventoryPaginationError("Некорректное имя бота ASF для Inventory.")
        url = self._get_url(
            f"/Api/Bot/{quote(name, safe='')}/Inventory/753/6",
            SteamInventoryPaginationError,
            "Адрес ASF IPC для Inventory задан некорректно.",
        )
        payload = self._get_json(
            url,
            error_type=SteamInventoryPaginationError,
            invalid_status_message=(
                "ASF Inventory IPC вернул неожиданный HTTP-статус; результат не обновлён."
            ),
            request_error_message="Не удалось прочитать ASF Inventory",
            invalid_json_message="ASF Inventory IPC вернул некорректный JSON.",
        )
        return parse_asf_inventory_response(payload, name)

    def _read_bot_identity(self, bot_name: str) -> tuple[bool, str | None]:
        """Прочитать только точный профиль и проверить минимальные поля ответа."""
        name = _normalize_bot_name(bot_name)
        if name is None:
            raise ValueError("Некорректное имя ASF-бота для проверки профиля.")
        url = self._get_url(
            f"/Api/Bot/{quote(name, safe='')}", _AsfIdentityReadError,
            "Адрес ASF IPC для проверки профиля задан некорректно.",
        )
        payload = self._get_json(
            url, error_type=_AsfIdentityReadError,
            invalid_status_message="ASF IPC вернул неожиданный HTTP-статус.",
            request_error_message="Не удалось проверить профиль ASF",
            invalid_json_message="ASF IPC вернул некорректный JSON.",
        )
        result = payload.get("Result") if isinstance(payload, dict) and payload.get("Success") is True else None
        if not isinstance(result, dict) or set(result) != {name}:
            raise ValueError("ASF IPC вернул неожиданный формат профиля.")
        bot = result[name]
        if not isinstance(bot, dict) or type(bot.get("IsConnectedAndLoggedOn")) is not bool:
            raise ValueError("ASF IPC вернул некорректное состояние профиля.")
        if not bot["IsConnectedAndLoggedOn"]:
            return False, None
        steam_id = bot.get("s_SteamID")
        if (not isinstance(steam_id, str) or len(steam_id) != 17
                or not steam_id.isascii() or not steam_id.isdigit()):
            raise ValueError("ASF IPC не предоставил корректный SteamID64.")
        return True, steam_id

    def get_bot_connection_summary(self, bot_name: str) -> dict[str, bool]:
        """Проверить подключение точного профиля без возврата SteamID или конфигурации."""
        connected, steam_id = self._read_bot_identity(bot_name)
        return {"подключено": connected, "steamid_доступен": steam_id is not None}

    def check_steam_id_binding(self, bot_name: str, expected_steam_id: str) -> dict[str, Any]:
        if (
            not isinstance(expected_steam_id, str)
            or len(expected_steam_id) != 17
            or not expected_steam_id.isascii()
            or not expected_steam_id.isdigit()
        ):
            raise ValueError("Настроенный SteamID64 задан некорректно.")
        connected, steam_id = self._read_bot_identity(bot_name)
        if not connected:
            return {"состояние": "не_подключен", "подключено": False, "совпадает": None}
        matches = steam_id == expected_steam_id
        return {
            "состояние": "подтверждено" if matches else "не_совпадает",
            "подключено": True,
            "совпадает": matches,
        }

    def get_plugins(self) -> list[dict[str, str]]:
        """Прочитать из ASF только разрешённые поля названия и версии плагинов."""
        url = self._get_url(
            "/Api/Plugins",
            _AsfPluginReadError,
            "Адрес ASF IPC для списка плагинов задан некорректно.",
        )
        response = None
        try:
            response = self._transport.get(
                url,
                headers=self._headers(),
                timeout=self._timeout,
                allow_redirects=False,
                stream=True,
            )
            status_code = getattr(response, "status_code", None)
            if type(status_code) is not int or not 200 <= status_code < 300:
                raise _AsfPluginReadError("ASF IPC вернул неожиданный HTTP-статус.")
            response.raise_for_status()
            content_length = getattr(response, "headers", {}).get("Content-Length")
            if content_length is not None:
                if not isinstance(content_length, str) or not content_length.isascii() or not content_length.isdecimal():
                    raise _AsfPluginReadError("ASF IPC вернул некорректный размер ответа.")
                if len(content_length) > 5 or int(content_length) > _MAX_ASF_PLUGINS_RESPONSE_BYTES:
                    raise _AsfPluginReadError("Ответ ASF со списком плагинов слишком большой.")
            body = bytearray()
            for chunk in response.iter_content(chunk_size=8192):
                if not isinstance(chunk, bytes):
                    raise _AsfPluginReadError("ASF IPC вернул некорректный ответ.")
                if len(body) + len(chunk) > _MAX_ASF_PLUGINS_RESPONSE_BYTES:
                    raise _AsfPluginReadError("Ответ ASF со списком плагинов слишком большой.")
                body.extend(chunk)
            payload = json.loads(bytes(body).decode("utf-8"))
        except _AsfPluginReadError:
            raise
        except requests.RequestException as exc:
            raise _AsfPluginReadError(
                f"Не удалось прочитать список плагинов ASF: {type(exc).__name__}."
            ) from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise _AsfPluginReadError("ASF IPC вернул некорректный JSON.") from None
        except Exception as exc:
            raise _AsfPluginReadError(
                f"Не удалось прочитать список плагинов ASF: {type(exc).__name__}."
            ) from None
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass
        if (
            not isinstance(payload, dict)
            or type(payload.get("Success")) is not bool
            or payload["Success"] is not True
            or not isinstance(payload.get("Result"), list)
            or len(payload["Result"]) > 256
        ):
            raise _AsfPluginReadError("ASF IPC вернул некорректный список плагинов.")

        plugins: list[dict[str, str]] = []
        for item in payload["Result"]:
            if not isinstance(item, dict):
                raise _AsfPluginReadError("ASF IPC вернул некорректный список плагинов.")
            name = safe_asf_plugin_field(item.get("Name"))
            version = safe_asf_plugin_field(item.get("Version"), version=True)
            if name is None or version is None:
                raise _AsfPluginReadError("ASF IPC вернул некорректный список плагинов.")
            plugins.append({"название": name, "версия": version})
        return plugins

    def get_farming_status(self, bot_name: str) -> dict[str, Any]:
        """Return only allowlisted connection and card-farming status fields."""
        return self._get_farming_status(bot_name)

    def get_farming_queue(self, bot_name: str) -> dict[str, Any]:
        """Прочитать ограниченную очередь AppID без имён игр и данных IPC."""
        if not valid_asf_exact_bot_name(bot_name):
            raise ValueError("Нужна однозначная привязка одного ASF-бота.")
        status = self._get_farming_status(bot_name, include_queue=True)
        return {
            "подключено": status["подключено"],
            "игр_в_очереди": status["игр_в_очереди"],
            "app_ids": status.get("app_ids", []),
            "неполная": status.get("неполная", True),
        }

    def _get_farming_status(self, bot_name: str, *, include_queue: bool = False) -> dict[str, Any]:
        name = _normalize_bot_name(bot_name)
        if name is None:
            raise ValueError("Некорректное имя бота ASF для чтения фарма.")
        url = self._get_url(
            f"/Api/Bot/{quote(name, safe='')}",
            _AsfIdentityReadError,
            "Адрес ASF IPC для чтения фарма задан некорректно.",
        )
        payload = self._get_json(
            url,
            error_type=_AsfIdentityReadError,
            invalid_status_message="ASF IPC вернул неожиданный HTTP-статус.",
            request_error_message="Не удалось прочитать состояние фарма ASF",
            invalid_json_message="ASF IPC вернул некорректный JSON.",
        )
        if (
            not isinstance(payload, dict)
            or payload.get("Success") is not True
            or type(payload.get("Success")) is not bool
        ):
            raise ValueError("ASF IPC вернул некорректный ответ состояния фарма.")
        result = payload.get("Result")
        if not isinstance(result, dict):
            raise ValueError("ASF IPC вернул неожиданный профиль для состояния фарма.")
        matching_names = [
            key for key in result
            if isinstance(key, str) and key.casefold() == name.casefold()
        ]
        if len(matching_names) != 1 or (include_queue and len(result) != 1):
            raise ValueError("ASF IPC вернул неожиданный профиль для состояния фарма.")
        bot = result[matching_names[0]]
        if not isinstance(bot, dict) or type(bot.get("IsConnectedAndLoggedOn")) is not bool:
            raise ValueError("ASF IPC вернул некорректное подключение профиля.")
        base: dict[str, Any] = {
            "профиль_asf": name,
            "подключено": bot["IsConnectedAndLoggedOn"],
            "состояние_фарма": "не подтверждено",
            "игр_сейчас": None,
            "игр_в_очереди": None,
        }
        if not bot["IsConnectedAndLoggedOn"]:
            return base

        farmer = bot.get("CardsFarmer")
        if (
            not isinstance(farmer, dict)
            or type(farmer.get("NowFarming")) is not bool
            or type(farmer.get("Paused")) is not bool
        ):
            raise ValueError("ASF IPC вернул некорректное состояние фарма.")

        current = farmer.get("CurrentGamesFarming")
        queued = farmer.get("GamesToFarm")
        if not isinstance(current, list) or not isinstance(queued, list):
            raise ValueError("ASF IPC вернул некорректный список игр фарма.")
        state = "приостановлен" if farmer["Paused"] else (
            "активен" if farmer["NowFarming"] else "не активен"
        )
        games = safe_asf_farming_games([
            {"app_id": game.get("AppID"), "название": game.get("GameName")}
            for game in current[:32] if isinstance(game, dict)
        ])
        result = {
            **base,
            "состояние_фарма": state,
            "игр_сейчас": len(current),
            "игр_в_очереди": len(queued),
            "текущие_игры": games,
        }
        if include_queue:
            ids = [game.get("AppID") if isinstance(game, dict) else None for game in queued[:16]]
            valid = all(type(app_id) is int and 1 <= app_id <= 4_294_967_295 for app_id in ids)
            if not valid or len(set(ids)) != len(ids):
                ids = []
                valid = False
            result["app_ids"] = ids
            result["неполная"] = not valid or len(queued) > 16
        return result


def safe_asf_farming_games(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    games = []
    for row in value[:32]:
        if not isinstance(row, dict):
            continue
        app_id = row.get("app_id")
        name = row.get("название")
        if type(app_id) is not int or not 1 <= app_id <= 4_294_967_295:
            continue
        if not isinstance(name, str) or not name.strip() or len(name) > 160 or not name.isprintable():
            continue
        games.append({"app_id": app_id, "название": name.strip()})
    return games
