"""Валидация и выбор профиля Steam/ASF без секретов и торговых действий."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from services.steam_asset_identity import сформировать_идентификатор_единицы


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("конфигурация Steam-аккаунтов содержит повторяющийся ключ")
        result[key] = value
    return result


def загрузить_аккаунты(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
        )
    except FileNotFoundError:
        return {"active": None, "accounts": {}}
    if not isinstance(data, dict) or not isinstance(data.get("accounts", {}), dict):
        raise ValueError("конфигурация Steam-аккаунтов повреждена")
    accounts = {}
    steam_ids: set[str] = set()
    asf_bots: set[str] = set()
    for name, raw in data["accounts"].items():
        if not isinstance(name, str) or not name or not isinstance(raw, dict):
            continue
        steam_id, asf_bot = str(raw.get("steam_id", "")).strip(), str(raw.get("asf_bot", "")).strip()
        try:
            сформировать_идентификатор_единицы(steam_id, "1")
        except (TypeError, ValueError):
            continue
        if asf_bot and all(c.isalnum() or c in "_-" for c in asf_bot):
            if steam_id in steam_ids:
                raise ValueError("конфигурация Steam-аккаунтов: SteamID повторяется")
            if asf_bot in asf_bots:
                raise ValueError("конфигурация Steam-аккаунтов: ASF-профиль повторяется")
            steam_ids.add(steam_id)
            asf_bots.add(asf_bot)
            accounts[name] = {"display_name": str(raw.get("display_name", name))[:80], "steam_id": steam_id, "asf_bot": asf_bot}
    requested_active = data.get("active")
    active = (
        requested_active
        if isinstance(requested_active, str) and requested_active in accounts
        else next(iter(accounts), None)
    )
    return {"active": active, "accounts": accounts}


def выбрать_аккаунт(config: dict[str, Any], name: str) -> dict[str, str]:
    account = config.get("accounts", {}).get(name)
    if not isinstance(account, dict):
        raise ValueError("Steam-аккаунт не найден")
    return {"name": name, "display_name": str(account["display_name"]), "steam_id": str(account["steam_id"]), "asf_bot": str(account["asf_bot"])}


def asf_бот_для_steam_id(
    config: dict[str, Any], account_name: str, configured_steam_id: str,
) -> str:
    """Разрешить ASF-бота только для профиля настроенной Steam web-сессии."""
    if (
        not isinstance(configured_steam_id, str)
        or len(configured_steam_id) != 17
        or not configured_steam_id.isascii()
        or not configured_steam_id.isdigit()
    ):
        raise ValueError("Настроенный STEAM_ID задан некорректно")
    account = выбрать_аккаунт(config, account_name)
    if account["steam_id"] != configured_steam_id:
        raise ValueError("Профиль ASF не совпадает с настроенным STEAM_ID")
    return account["asf_bot"]
