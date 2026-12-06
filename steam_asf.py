"""Безопасный адаптер для взаимодействия Steam Cart Bot с ArchiSteamFarm.

ASF остаётся отдельным внешним компонентом. Этот модуль скрывает IPC-детали
от бизнес-логики бота и не выполняет реальные торговые операции сам по себе.
"""

import ipaddress
import os
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import requests

from services.steam_asf_inventory_adapter import parse_asf_inventory_response
from steam_inventory import SteamInventoryPaginationError


АДРЕС_IPC_ASF = os.getenv("ASF_IPC_URL", "http://127.0.0.1:1242/Api/Command")
ПАРОЛЬ_IPC_ASF = os.getenv("ASF_IPC_PASSWORD", "")
ТАЙМАУТ_IPC_ASF = 15


def _адрес_ipc_asf_безопасен(адрес: str) -> bool:
    if not isinstance(адрес, str) or any(ord(char) < 32 for char in адрес):
        return False
    try:
        parsed = urlsplit(адрес)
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


def выполнить_команду_asf(команда: str) -> tuple[bool, str]:
    """Отправить команду ASF через локальный IPC и вернуть нормализованный результат."""
    if not isinstance(команда, str) or not команда.strip():
        return False, "Команда ASF не задана."
    if not _адрес_ipc_asf_безопасен(АДРЕС_IPC_ASF):
        return False, "Удалённый ASF IPC требует HTTPS."

    заголовки: dict[str, str] = {}
    if ПАРОЛЬ_IPC_ASF:
        заголовки["Authentication"] = ПАРОЛЬ_IPC_ASF

    try:
        ответ = requests.post(
            АДРЕС_IPC_ASF,
            json={"Command": команда.strip()},
            headers=заголовки or None,
            timeout=ТАЙМАУТ_IPC_ASF,
        )
        ответ.raise_for_status()
        данные: Any = ответ.json()
    except requests.RequestException as ошибка:
        return False, f"ASF IPC недоступен: {type(ошибка).__name__}"
    except ValueError:
        return False, "ASF IPC вернул некорректный JSON."
    except Exception as ошибка:
        return False, f"Ошибка ASF IPC: {type(ошибка).__name__}"

    if not isinstance(данные, dict):
        return False, "ASF IPC вернул неожиданный формат ответа."

    успешно = bool(данные.get("Success", False))
    результат = данные.get("Result", "")
    if isinstance(результат, (dict, list)):
        результат = str(результат)
    else:
        результат = str(результат or "")

    return успешно, результат


def проверить_доступность_asf() -> tuple[bool, str]:
    """Проверить доступность ASF безопасной командой status."""
    return выполнить_команду_asf("status")


def получить_статус_бота_asf(имя_бота: str) -> tuple[bool, str]:
    """Read-only status for one ASF bot; reject command-injection characters."""
    имя = _нормализовать_имя_бота_asf(имя_бота)
    if имя is None:
        return False, "Некорректное имя бота ASF."
    return выполнить_команду_asf(f"status {имя}")


def _нормализовать_имя_бота_asf(имя_бота: str) -> str | None:
    имя = str(имя_бота or "").strip()
    if not имя or any(char.isspace() or char in "\r\n;|&<>" for char in имя):
        return None
    return имя


def получить_код_2фа_asf(имя_бота: str) -> tuple[bool, str]:
    """Получить текущий код Steam Guard через ASF."""
    имя = _нормализовать_имя_бота_asf(имя_бота)
    if имя is None:
        return False, "Некорректное имя бота ASF."
    return выполнить_команду_asf(f"2fa {имя}")


def подтвердить_2фа_asf(имя_бота: str) -> tuple[bool, str]:
    """Подтвердить ожидающее Steam Guard действие через ASF."""
    имя = _нормализовать_имя_бота_asf(имя_бота)
    if имя is None:
        return False, "Некорректное имя бота ASF."
    return выполнить_команду_asf(f"2faok {имя}")


def получить_инвентарь_asf(имя_бота: str) -> dict[str, Any]:
    """Прочитать Steam Community 753/6 у одного ASF bot через GET-only IPC."""
    имя = _нормализовать_имя_бота_asf(имя_бота)
    if имя is None or имя in {".", ".."} or "/" in имя or "\\" in имя:
        raise SteamInventoryPaginationError("Некорректное имя бота ASF для Inventory.")

    if not _адрес_ipc_asf_безопасен(АДРЕС_IPC_ASF):
        raise SteamInventoryPaginationError("Адрес ASF IPC для Inventory небезопасен.")
    parsed = urlsplit(АДРЕС_IPC_ASF)
    command_path = parsed.path.rstrip("/")
    suffix = "/Api/Command"
    if parsed.query or not command_path.endswith(suffix):
        raise SteamInventoryPaginationError("Адрес ASF IPC для Inventory задан некорректно.")

    prefix = command_path[:-len(suffix)]
    path = f"{prefix}/Api/Bot/{quote(имя, safe='')}/Inventory/753/6"
    inventory_url = urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
    headers = {"Authentication": ПАРОЛЬ_IPC_ASF} if ПАРОЛЬ_IPC_ASF else None

    try:
        response = requests.get(
            inventory_url,
            headers=headers,
            timeout=ТАЙМАУТ_IPC_ASF,
            allow_redirects=False,
        )
        status_code = getattr(response, "status_code", None)
        if type(status_code) is not int or not 200 <= status_code < 300:
            raise SteamInventoryPaginationError(
                "ASF Inventory IPC вернул неожиданный HTTP-статус; результат не обновлён."
            )
        response.raise_for_status()
        payload = response.json()
    except SteamInventoryPaginationError:
        raise
    except requests.RequestException as exc:
        raise SteamInventoryPaginationError(
            f"Не удалось прочитать ASF Inventory: {type(exc).__name__}."
        ) from None
    except ValueError:
        raise SteamInventoryPaginationError("ASF Inventory IPC вернул некорректный JSON.") from None
    except Exception as exc:
        raise SteamInventoryPaginationError(
            f"Ошибка чтения ASF Inventory: {type(exc).__name__}."
        ) from None

    return parse_asf_inventory_response(payload, имя)


def проверить_привязку_steamid_asf(имя_бота: str, ожидаемый_steam_id: str) -> dict[str, Any]:
    """Сверить профиль с активным ASF-ботом через один безопасный GET."""
    имя = _нормализовать_имя_бота_asf(имя_бота)
    if имя is None or имя in {".", ".."} or "/" in имя or "\\" in имя:
        raise ValueError("Некорректное имя бота ASF для проверки профиля.")
    if (
        not isinstance(ожидаемый_steam_id, str)
        or len(ожидаемый_steam_id) != 17
        or not ожидаемый_steam_id.isascii()
        or not ожидаемый_steam_id.isdigit()
    ):
        raise ValueError("Настроенный SteamID64 задан некорректно.")
    if not _адрес_ipc_asf_безопасен(АДРЕС_IPC_ASF):
        raise ValueError("Адрес ASF IPC для проверки профиля небезопасен.")

    parsed = urlsplit(АДРЕС_IPC_ASF)
    command_path = parsed.path.rstrip("/")
    suffix = "/Api/Command"
    if parsed.query or not command_path.endswith(suffix):
        raise ValueError("Адрес ASF IPC для проверки профиля задан некорректно.")
    prefix = command_path[:-len(suffix)]
    path = f"{prefix}/Api/Bot/{quote(имя, safe='')}"
    url = urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
    headers = {"Authentication": ПАРОЛЬ_IPC_ASF} if ПАРОЛЬ_IPC_ASF else None

    try:
        response = requests.get(
            url, headers=headers, timeout=ТАЙМАУТ_IPC_ASF, allow_redirects=False,
        )
        status_code = getattr(response, "status_code", None)
        if type(status_code) is not int or not 200 <= status_code < 300:
            raise ValueError("ASF IPC вернул неожиданный HTTP-статус.")
        response.raise_for_status()
        payload = response.json()
    except ValueError:
        raise
    except requests.RequestException as exc:
        raise ValueError(f"Не удалось проверить профиль ASF: {type(exc).__name__}.") from None
    except Exception as exc:
        raise ValueError(f"Ошибка проверки профиля ASF: {type(exc).__name__}.") from None

    result = payload.get("Result") if isinstance(payload, dict) and payload.get("Success") is True else None
    if not isinstance(result, dict) or set(result) != {имя}:
        raise ValueError("ASF IPC вернул неожиданный формат профиля.")
    bot = result[имя]
    if not isinstance(bot, dict) or type(bot.get("IsConnectedAndLoggedOn")) is not bool:
        raise ValueError("ASF IPC вернул некорректное состояние профиля.")
    if not bot["IsConnectedAndLoggedOn"]:
        return {"состояние": "не_подключен", "подключено": False, "совпадает": None}

    steam_id = bot.get("s_SteamID")
    if (
        not isinstance(steam_id, str)
        or len(steam_id) != 17
        or not steam_id.isascii()
        or not steam_id.isdigit()
    ):
        raise ValueError("ASF IPC не предоставил корректный SteamID64.")
    совпадает = steam_id == ожидаемый_steam_id
    return {
        "состояние": "подтверждено" if совпадает else "не_совпадает",
        "подключено": True,
        "совпадает": совпадает,
    }
