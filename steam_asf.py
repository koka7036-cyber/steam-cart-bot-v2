"""Безопасный адаптер для взаимодействия Steam Cart Bot с ArchiSteamFarm.

ASF остаётся отдельным внешним компонентом. Этот модуль скрывает IPC-детали
от бизнес-логики бота и не выполняет реальные торговые операции сам по себе.
"""

import ipaddress
import os
from typing import Any
from urllib.parse import urlsplit

import requests

from services.asf_read_only_client import AsfReadOnlyClient
from services.asf_dashboard_profiles import (
    create_asf_client_for_bot,
    get_asf_ipc_scope,
)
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
    try:
        return _создать_read_only_клиент_asf().check_availability()
    except ValueError:
        return False, "Параметры ASF IPC заданы некорректно."


def получить_статус_бота_asf(имя_бота: str) -> tuple[bool, str]:
    """Legacy read-only status using the shared ASF IPC settings."""
    нормализованное_имя = _нормализовать_имя_бота_asf(имя_бота)
    if нормализованное_имя is None:
        return False, "Некорректное имя бота ASF."
    try:
        return _создать_read_only_клиент_asf().get_bot_status(
            нормализованное_имя,
        )
    except ValueError:
        return False, "Параметры ASF IPC заданы некорректно."


def get_bot_status_for_dashboard(bot_name: str, *, client_factory=None) -> tuple[bool, str]:
    """Read-only profile-specific ASF status used only by the local Dashboard."""
    normalized_name = _нормализовать_имя_бота_asf(bot_name)
    if normalized_name is None:
        return False, "Некорректное имя бота ASF."
    try:
        return _dashboard_client(normalized_name, client_factory).get_bot_status(
            normalized_name,
        )
    except ValueError:
        return False, "Параметры ASF IPC заданы некорректно."


def _создать_read_only_клиент_asf() -> AsfReadOnlyClient:
    """Создать клиент из текущих настроек; секрет остаётся только в памяти."""
    return AsfReadOnlyClient(
        АДРЕС_IPC_ASF,
        ПАРОЛЬ_IPC_ASF,
        timeout=ТАЙМАУТ_IPC_ASF,
        transport=requests,
    )


def _создать_read_only_клиент_asf_для_бота(имя_бота: str, *, client_factory=None) -> AsfReadOnlyClient:
    """Выбрать endpoint для Dashboard/бота без изменения legacy 2FA globals."""
    нормализованное_имя = _нормализовать_имя_бота_asf(имя_бота)
    if нормализованное_имя is None:
        raise ValueError("Имя ASF-профиля для IPC задано некорректно.")
    if client_factory is not None:
        client = client_factory(нормализованное_имя)
        if client is not None:
            return client
    scope = get_asf_ipc_scope(нормализованное_имя)
    if scope == "shared":
        return _создать_read_only_клиент_asf()
    if scope != "per-profile":
        raise ValueError("Настройка отдельного ASF IPC неполная или неоднозначна.")
    return create_asf_client_for_bot(
        нормализованное_имя,
        transport=requests,
        fallback_url=АДРЕС_IPC_ASF,
        fallback_password=ПАРОЛЬ_IPC_ASF,
    )


def _dashboard_client(bot_name, client_factory=None):
    if client_factory is None:
        return _создать_read_only_клиент_asf_для_бота(bot_name)
    return _создать_read_only_клиент_asf_для_бота(bot_name, client_factory=client_factory)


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
    """Прочитать Steam Community 753/6 через legacy shared IPC."""
    try:
        return _создать_read_only_клиент_asf().get_inventory(имя_бота)
    except ValueError:
        raise SteamInventoryPaginationError("Параметры ASF IPC заданы некорректно.") from None


def get_inventory_for_dashboard(bot_name: str, *, client_factory=None) -> dict[str, Any]:
    """Read Steam inventory through the Dashboard's profile-specific IPC."""
    try:
        return _dashboard_client(bot_name, client_factory).get_inventory(bot_name)
    except ValueError:
        raise SteamInventoryPaginationError("Параметры ASF IPC заданы некорректно.") from None


def get_verified_inventory_for_dashboard(profile_name, binding, *, recipient=None, client_factory=None):
    """Запросить только инвентарь источника, проверив привязки до и после снимка."""
    from services.steam_asf_inventory_adapter import validate_asf_reconciliation_page
    from services.steam_profile_snapshot_source import (
        подтвердить_владельца_steam,
        прочитать_подтверждённые_снимки_профилей_steam,
    )

    bot = binding["asf_bot"]
    if recipient is not None:
        from services.steam_asset_identity import сформировать_идентификатор_единицы
        from services.steam_profile_snapshot_source import НеподтверждённаяПривязкаSteam

        other_bot, owner = recipient["asf_bot"], recipient["steam_id"]
        сформировать_идентификатор_единицы(owner, "1")
        if owner == binding["steam_id"] or other_bot.casefold() == bot.casefold():
            raise НеподтверждённаяПривязкаSteam("Требуются два разных аккаунта")
        other = _dashboard_client(other_bot, client_factory)
        подтвердить_владельца_steam(other.check_steam_id_binding, other_bot, owner)
    client = _dashboard_client(bot, client_factory)

    def verified_page(name):
        page = client.get_inventory(name)
        validate_asf_reconciliation_page(page)
        return page

    batch = прочитать_подтверждённые_снимки_профилей_steam(
        {"active": profile_name, "accounts": {profile_name: binding}},
        client.check_steam_id_binding, verified_page,
    )
    snapshot, = batch.снимки
    подтвердить_владельца_steam(client.check_steam_id_binding, bot, snapshot.steamid64)
    if recipient is not None:
        подтвердить_владельца_steam(other.check_steam_id_binding, other_bot, owner)
    return snapshot


def get_instance_status_for_dashboard(bot_name: str, *, client_factory=None) -> dict[str, str | None]:
    try:
        client = _dashboard_client(bot_name, client_factory)
    except ValueError:
        return {"состояние": "недоступен", "версия": None}
    return client.get_instance_status()


def get_farming_queue_for_dashboard(bot_name: str, *, client_factory=None) -> dict[str, Any]:
    """Прочитать ограниченный список AppID очереди без изменения ASF."""
    return _dashboard_client(bot_name, client_factory).get_farming_queue(bot_name)


def get_farming_status_for_dashboard(bot_name: str, *, client_factory=None) -> dict[str, Any]:
    """Read an allowlisted farming summary through the selected ASF profile IPC."""
    return _dashboard_client(bot_name, client_factory).get_farming_status(bot_name)


def get_plugins_for_dashboard(bot_name: str, *, client_factory=None) -> list[dict[str, str]]:
    """Прочитать через IPC выбранного профиля только названия и версии плагинов."""
    normalized_name = _нормализовать_имя_бота_asf(bot_name)
    if normalized_name is None:
        raise ValueError("Некорректное имя профиля ASF для списка плагинов.")
    return _dashboard_client(normalized_name, client_factory).get_plugins()


def get_freepackages_version_for_dashboard(bot_name: str, *, client_factory=None) -> tuple[bool, str]:
    """Запросить только версию FreePackages в выбранном read-only ASF-профиле."""
    normalized_name = _нормализовать_имя_бота_asf(bot_name)
    if normalized_name is None:
        raise ValueError("Некорректное имя профиля ASF для проверки FreePackages.")
    return _dashboard_client(normalized_name, client_factory).get_freepackages_version()


def get_freepackages_queue_status_for_dashboard(bot_name: str, *, client_factory=None) -> tuple[bool, str]:
    """Прочитать очередь FreePackages только для выбранного бота ASF."""
    normalized_name = _нормализовать_имя_бота_asf(bot_name)
    if normalized_name is None:
        return False, "Некорректное имя профиля ASF для чтения очереди FreePackages."
    return _dashboard_client(normalized_name, client_factory).get_freepackages_queue_status(
        normalized_name,
    )


def проверить_привязку_steamid_asf(имя_бота: str, ожидаемый_steam_id: str) -> dict[str, Any]:
    """Check Steam identity through the legacy shared IPC settings."""
    return _создать_read_only_клиент_asf().check_steam_id_binding(
        имя_бота, ожидаемый_steam_id,
    )


def check_steam_id_binding_for_dashboard(bot_name: str, expected_steam_id: str, *, client_factory=None) -> dict[str, Any]:
    """Check Steam identity through the Dashboard's profile-specific IPC."""
    return _dashboard_client(bot_name, client_factory).check_steam_id_binding(
        bot_name, expected_steam_id,
    )
