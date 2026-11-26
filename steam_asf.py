"""Безопасный адаптер для взаимодействия Steam Cart Bot с ArchiSteamFarm.

ASF остаётся отдельным внешним компонентом. Этот модуль скрывает IPC-детали
от бизнес-логики бота и не выполняет реальные торговые операции сам по себе.
"""

import os
from typing import Any

import requests


АДРЕС_IPC_ASF = os.getenv("ASF_IPC_URL", "http://127.0.0.1:1242/Api/Command")
ПАРОЛЬ_IPC_ASF = os.getenv("ASF_IPC_PASSWORD", "")
ТАЙМАУТ_IPC_ASF = 15


def выполнить_команду_asf(команда: str) -> tuple[bool, str]:
    """Отправить команду ASF через локальный IPC и вернуть нормализованный результат."""
    if not isinstance(команда, str) or not команда.strip():
        return False, "Команда ASF не задана."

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
    имя = str(имя_бота or "").strip()
    if not имя or any(char.isspace() or char in "\r\n;|&<>" for char in имя):
        return False, "Некорректное имя бота ASF."
    return выполнить_команду_asf(f"status {имя}")


def получить_код_2фа_asf(имя_бота: str) -> tuple[bool, str]:
    """Получить текущий код Steam Guard через ASF."""
    if not имя_бота.strip():
        return False, "Не задано имя бота ASF."
    return выполнить_команду_asf(f"2fa {имя_бота.strip()}")


def подтвердить_2фа_asf(имя_бота: str) -> tuple[bool, str]:
    """Подтвердить ожидающее Steam Guard действие через ASF."""
    if not имя_бота.strip():
        return False, "Не задано имя бота ASF."
    return выполнить_команду_asf(f"2faok {имя_бота.strip()}")
