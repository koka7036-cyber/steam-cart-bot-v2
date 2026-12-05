"""Pure, read-only parser for the ASF 7.0.1.0 Inventory response."""
from __future__ import annotations

from typing import Any, NoReturn

from steam_inventory import SteamInventoryPaginationError


_APP_ID = "753"
_CONTEXT_ID = "6"
_MAX_ID_LENGTH = 32
_MAX_BOT_NAME_LENGTH = 128
_FORMAT_ERROR = "ASF вернул неполный или неподдерживаемый инвентарь; результат не обновлён."


def _ошибка_формата() -> NoReturn:
    raise SteamInventoryPaginationError(_FORMAT_ERROR)


def _десятичный_id(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        _ошибка_формата()
    result = str(value)
    if (
        not result
        or len(result) > _MAX_ID_LENGTH
        or not result.isascii()
        or not result.isdigit()
    ):
        _ошибка_формата()
    return result


def _имя_бота_допустимо(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= _MAX_BOT_NAME_LENGTH
        and all(ord(char) >= 32 and not 127 <= ord(char) <= 159 for char in value)
        and "/" not in value
        and "\\" not in value
    )


def parse_asf_inventory_response(
    payload: Any,
    bot_name: str,
) -> dict[str, Any]:
    """Convert one exact ASF bot response into the existing Steam page contract.

    This function performs no HTTP or IPC. The ASF DTO does not include SteamID64,
    so the returned page is not evidence that the bot belongs to a configured
    Steam account. Account binding remains the caller's responsibility.
    """
    if not _имя_бота_допустимо(bot_name):
        _ошибка_формата()
    if not isinstance(payload, dict) or payload.get("Success") is not True:
        _ошибка_формата()

    results = payload.get("Result")
    if (
        not isinstance(results, dict)
        or len(results) != 1
        or bot_name not in results
    ):
        _ошибка_формата()

    inventory = results[bot_name]
    if not isinstance(inventory, dict):
        _ошибка_формата()
    source_assets = inventory.get("Assets")
    source_descriptions = inventory.get("Descriptions")
    if not isinstance(source_assets, list) or not isinstance(source_descriptions, list):
        # In ASF's nullable DTO, null is unknown/incomplete, not an empty inventory.
        _ошибка_формата()

    assets: list[dict[str, str]] = []
    for asset in source_assets:
        if not isinstance(asset, dict):
            _ошибка_формата()
        normalized = {
            key: _десятичный_id(asset.get(key))
            for key in ("appid", "contextid", "assetid", "classid", "instanceid")
        }
        if normalized["appid"] != _APP_ID or normalized["contextid"] != _CONTEXT_ID:
            _ошибка_формата()
        assets.append(normalized)

    descriptions: list[dict[str, Any]] = []
    for description in source_descriptions:
        if not isinstance(description, dict):
            _ошибка_формата()
        normalized_description: dict[str, Any] = {
            "classid": _десятичный_id(description.get("classid")),
            "instanceid": _десятичный_id(description.get("instanceid")),
        }
        for field in ("name", "market_hash_name"):
            value = description.get(field)
            if value is not None:
                if not isinstance(value, str):
                    _ошибка_формата()
                normalized_description[field] = value

        source_tags = description.get("tags", [])
        if not isinstance(source_tags, list):
            _ошибка_формата()
        tags: list[dict[str, str]] = []
        for tag in source_tags:
            if not isinstance(tag, dict):
                _ошибка_формата()
            normalized_tag = {
                key: value
                for key in ("category", "internal_name", "localized_tag_name")
                if isinstance((value := tag.get(key)), str)
            }
            tags.append(normalized_tag)
        normalized_description["tags"] = tags
        descriptions.append(normalized_description)

    return {
        "success": True,
        "assets": assets,
        "descriptions": descriptions,
        "more_items": False,
    }
