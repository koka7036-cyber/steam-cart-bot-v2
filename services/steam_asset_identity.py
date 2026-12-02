"""Глобально уникальная идентичность Steam Card asset для общего склада."""
from __future__ import annotations

from dataclasses import dataclass


_PREFIX = "steam-card:v1"
_STEAM_ID64_BASE = 76_561_197_960_265_728
_MAX_STEAM_ACCOUNT_ID = _STEAM_ID64_BASE + (1 << 32) - 1
_MAX_ASSET_ID_LENGTH = 32


@dataclass(frozen=True, slots=True)
class SteamAssetReference:
    """Пара аккаунта и asset ID, извлечённая из идентификатора складской единицы."""

    steamid64: str
    asset_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "steamid64", _steamid64(self.steamid64))
        object.__setattr__(self, "asset_id", _asset_id(self.asset_id))


def _steamid64(value: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 17
        or not value.isascii()
        or not value.isdigit()
    ):
        raise ValueError("SteamID64 должен состоять из 17 ASCII-цифр")
    numeric = int(value)
    if not _STEAM_ID64_BASE < numeric <= _MAX_STEAM_ACCOUNT_ID:
        raise ValueError("SteamID64 находится вне диапазона личного аккаунта Steam")
    return value


def _asset_id(value: str | int) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Steam asset ID должен быть десятичной строкой или целым числом")
    raw = str(value)
    if (
        not raw
        or len(raw) > _MAX_ASSET_ID_LENGTH
        or not raw.isascii()
        or not raw.isdigit()
    ):
        raise ValueError("Steam asset ID задан некорректно")
    canonical = raw.lstrip("0")
    if not canonical:
        raise ValueError("Steam asset ID должен быть положительным")
    return canonical


def сформировать_идентификатор_единицы(steamid64: str, asset_id: str | int) -> str:
    """Сформировать канонический unit ID без доступа к сессии или Steam API."""
    account_id = _steamid64(steamid64)
    inventory_asset_id = _asset_id(asset_id)
    return f"{_PREFIX}:{account_id}:{inventory_asset_id}"


def разобрать_идентификатор_единицы(unit_id: str) -> SteamAssetReference:
    """Проверить unit ID и вернуть account/asset компоненты для будущего адаптера."""
    if not isinstance(unit_id, str) or len(unit_id) > 80:
        raise ValueError("Идентификатор Steam-единицы задан некорректно")
    parts = unit_id.split(":")
    if len(parts) != 4 or ":".join(parts[:2]) != _PREFIX:
        raise ValueError("Формат идентификатора Steam-единицы не поддерживается")
    account_id = _steamid64(parts[2])
    asset_id = _asset_id(parts[3])
    if parts[3] != asset_id:
        raise ValueError("Идентификатор Steam-единицы не канонический")
    return SteamAssetReference(steamid64=account_id, asset_id=asset_id)
