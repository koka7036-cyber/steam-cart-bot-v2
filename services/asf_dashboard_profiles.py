"""Выбор ASF IPC для read-only диагностики Dashboard без хранения паролей."""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

import requests

from services.asf_read_only_client import AsfReadOnlyClient


_DEFAULT_URL = "http://127.0.0.1:1242/Api/Command"
_BOT_NAME = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)


def _legacy_profile(environment: Mapping[str, str]) -> tuple[str, str, bool]:
    has_default_url, default_url = _environment_value(environment, "ASF_IPC_URL")
    has_default_password, default_password = _environment_value(
        environment, "ASF_IPC_PASSWORD",
    )
    return (
        default_url if has_default_url else _DEFAULT_URL,
        default_password if has_default_password else "",
        False,
    )


def _environment_value(
    environment: Mapping[str, str], name: str,
) -> tuple[bool, str]:
    matches = [key for key in environment if key.casefold() == name.casefold()]
    if len(matches) > 1:
        raise ValueError("Настройка ASF IPC неоднозначна.")
    if not matches:
        return False, ""
    value = environment[matches[0]]
    if not isinstance(value, str):
        raise ValueError("Настройка ASF IPC имеет неверный тип.")
    return True, value


def _resolve_profile(
    bot_name: str,
    environment: Mapping[str, str],
) -> tuple[str, str, bool]:
    if (
        not isinstance(bot_name, str)
        or not bot_name.strip()
        or len(bot_name) > 128
        or any(char.isspace() or char in "\r\n;|&<>/\\" for char in bot_name)
        or bot_name in {".", ".."}
    ):
        raise ValueError("Имя ASF-профиля для IPC задано некорректно.")
    if not _BOT_NAME.fullmatch(bot_name):
        return _legacy_profile(environment)

    prefix = f"ASF_IPC_PROFILE_{bot_name}_"
    has_url, profile_url = _environment_value(environment, prefix + "URL")
    has_password, profile_password = _environment_value(environment, prefix + "PASSWORD")
    if has_password and not has_url:
        raise ValueError("Для отдельного ASF IPC не задан URL.")
    if has_url:
        if not profile_url.strip():
            raise ValueError("Для отдельного ASF IPC задан пустой URL.")
        return profile_url.strip(), profile_password, True

    return _legacy_profile(environment)


def create_asf_client_for_bot(
    bot_name: str,
    *,
    environment: Mapping[str, str] | None = None,
    transport: Any = requests,
    fallback_url: str | None = None,
    fallback_password: str | None = None,
) -> AsfReadOnlyClient:
    """Создать IPC-клиент для выбранного ASF-бота; пароль остаётся в памяти.

    Отдельный профиль берётся из `ASF_IPC_PROFILE_<BOT>_URL` и необязательного
    `ASF_IPC_PROFILE_<BOT>_PASSWORD`. Если отдельного URL нет, используется
    прежняя пара `ASF_IPC_URL`/`ASF_IPC_PASSWORD`.
    """
    selected_environment = os.environ if environment is None else environment
    url, password, is_profile_specific = _resolve_profile(
        bot_name, selected_environment,
    )
    if not is_profile_specific:
        if fallback_url is not None:
            url = fallback_url
        if fallback_password is not None:
            password = fallback_password
    return AsfReadOnlyClient(url, password, transport=transport)


def get_asf_ipc_scope(
    bot_name: str,
    *,
    environment: Mapping[str, str] | None = None,
) -> str:
    """Вернуть безопасную подпись источника без адреса IPC и credentials."""
    selected_environment = os.environ if environment is None else environment
    try:
        _, _, is_profile_specific = _resolve_profile(bot_name, selected_environment)
    except ValueError:
        return "not-configured"
    return "per-profile" if is_profile_specific else "shared"
