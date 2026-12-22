"""Pure, read-only parser for the ASF 7.0.1.0 Inventory response."""
from __future__ import annotations

import re
from typing import Any, NoReturn
from collections import Counter
from collections.abc import Mapping

from services.steam_account_inventory import (
    SteamAccountInventorySnapshot,
    SteamInventoryCard,
    проверить_класс_steam,
)
from services.steam_asset_identity import сформировать_идентификатор_единицы

from steam_inventory import SteamInventoryPaginationError, collect_inventory_pages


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


def _проверить_полноту_ответа(data: dict[str, Any], count: int) -> None:
    # В штатном ответе ASF эти поля не требуются. Явное продолжение или
    # несовпадение размера нельзя превращать в завершённую страницу Steam.
    for key in ("more_items", "MoreItems"):
        if key in data and data[key] not in (False, 0, "0"):
            _ошибка_формата()
    for key in ("last_assetid", "LastAssetID"):
        if data.get(key) not in (None, ""):
            _ошибка_формата()
    for key in ("total_inventory_count", "TotalInventoryCount"):
        if key in data and _десятичный_id(data[key]) != str(count):
            _ошибка_формата()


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
    _проверить_полноту_ответа(payload, len(source_assets))
    _проверить_полноту_ответа(inventory, len(source_assets))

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
        # Отсутствие поля, строки и числа не подтверждают ограничение обмена.
        if type(description.get("tradable")) is bool:
            normalized_description["tradable"] = description["tradable"]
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


def _проверить_тип_предмета(tags: Any) -> None:
    if not isinstance(tags, list):
        _ошибка_формата()
    classes = []
    borders = []
    for tag in tags:
        if not isinstance(tag, dict):
            _ошибка_формата()
        name = tag.get("internal_name", "")
        category = tag.get("category")
        if not isinstance(name, str):
            _ошибка_формата()
        if category == "item_class" or name.startswith("item_class_"):
            if category not in (None, "item_class") or not re.fullmatch(r"item_class_[1-9][0-9]*", name):
                _ошибка_формата()
            classes.append(name)
        if category == "cardborder" or name.startswith("cardborder_"):
            if category not in (None, "cardborder") or name not in ("cardborder_0", "cardborder_1"):
                _ошибка_формата()
            borders.append(name)
    if len(classes) != 1 or len(borders) != (1 if classes[0] == "item_class_2" else 0):
        _ошибка_формата()


def validate_asf_reconciliation_page(page: dict[str, Any]) -> None:
    """Проверить единственную нормализованную страницу до удаления дублей пагинатором."""
    if not isinstance(page, dict) or page.get("success") is not True or page.get("more_items") is not False:
        _ошибка_формата()
    assets = page.get("assets")
    descriptions = page.get("descriptions")
    if not isinstance(assets, list) or not isinstance(descriptions, list):
        _ошибка_формата()
    _проверить_полноту_ответа(page, len(assets))
    described: set[tuple[str, str]] = set()
    present: set[tuple[str, str]] = set()
    seen: set[str] = set()
    try:
        for description in descriptions:
            if not isinstance(description, dict):
                _ошибка_формата()
            key = проверить_класс_steam(description.get("classid"), description.get("instanceid"))
            if key in described:
                _ошибка_формата()
            _проверить_тип_предмета(description.get("tags"))
            described.add(key)
        for asset in assets:
            if not isinstance(asset, dict) or asset.get("appid") != _APP_ID or asset.get("contextid") != _CONTEXT_ID:
                _ошибка_формата()
            asset_id = asset.get("assetid")
            if not isinstance(asset_id, str) or asset_id.startswith("0") or _десятичный_id(asset_id) in seen:
                _ошибка_формата()
            present.add(проверить_класс_steam(asset.get("classid"), asset.get("instanceid")))
            seen.add(asset_id)
    except ValueError:
        _ошибка_формата()
    if present != described:
        _ошибка_формата()


def snapshot_from_asf_inventory_page(
    page: dict[str, Any],
    steamid64: str,
) -> SteamAccountInventorySnapshot:
    """Convert one already parsed ASF page to an owner-scoped full snapshot.

    ASF inventory responses do not establish which configured account owns
    the inventory. The caller must complete the read-only ASF identity check
    before passing the configured SteamID64 here.
    """
    try:
        сформировать_идентификатор_единицы(steamid64, "1")
        assets, descriptions = collect_inventory_pages(lambda _cursor: page)
        cards = []
        seen_assets: set[str] = set()
        for asset in assets:
            asset_id = asset["assetid"]
            unit_id = сформировать_идентификатор_единицы(steamid64, asset_id)
            canonical_asset_id = unit_id.rsplit(":", 1)[1]
            if asset_id != canonical_asset_id or asset_id in seen_assets:
                _ошибка_формата()
            seen_assets.add(asset_id)
            description = descriptions[f"{asset['classid']}_{asset['instanceid']}"]
            tags = description.get("tags", [])
            if not isinstance(tags, list):
                _ошибка_формата()
            is_card = any(
                isinstance(tag, dict) and tag.get("internal_name") == "item_class_2"
                for tag in tags
            )
            is_normal = any(
                isinstance(tag, dict) and tag.get("internal_name") == "cardborder_0"
                for tag in tags
            )
            if not (is_card and is_normal):
                continue
            game_name = next((
                tag.get("localized_tag_name")
                for tag in tags
                if isinstance(tag, dict)
                and tag.get("category") == "Game"
                and isinstance(tag.get("localized_tag_name"), str)
                and tag["localized_tag_name"].strip()
            ), "Неизвестная игра")
            card_name = description.get("market_hash_name") or description.get("name") or "Card"
            if (
                not isinstance(game_name, str)
                or len(game_name) > 256
                or not isinstance(card_name, str)
                or len(card_name) > 256
            ):
                _ошибка_формата()
            class_id, instance_id = проверить_класс_steam(
                asset["classid"], asset["instanceid"],
            )
            cards.append(SteamInventoryCard(
                unit_id=unit_id,
                asset_id=canonical_asset_id,
                game_name=game_name,
                card_name=card_name,
                class_id=class_id,
                instance_id=instance_id,
                tradable=description.get("tradable") if type(description.get("tradable")) is bool else None,
            ))
        return SteamAccountInventorySnapshot(steamid64, tuple(cards))
    except Exception:
        raise SteamInventoryPaginationError(
            "Ответ ASF Inventory нельзя безопасно связать с профилем; снимок не создан."
        ) from None


def summarize_asf_inventory(
    page: dict[str, Any],
    *,
    profile_name: str,
    display_name: str,
    configured_steam_id: str,
    bot_name: str,
    set_rules=None,
    product_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return a bounded card summary without asset IDs or identity claims."""
    if (
        not isinstance(profile_name, str)
        or not profile_name
        or len(profile_name) > 80
        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
        or not isinstance(display_name, str)
        or not display_name
        or len(display_name) > 80
        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in display_name)
        or not isinstance(configured_steam_id, str)
        or len(configured_steam_id) != 17
        or not configured_steam_id.isascii()
        or not configured_steam_id.isdigit()
        or not _имя_бота_допустимо(bot_name)
    ):
        _ошибка_формата()

    try:
        assets, descriptions = collect_inventory_pages(lambda _cursor: page)
    except Exception:
        _ошибка_формата()

    grouped: dict[tuple[str, str, bool | None], int] = {}
    exchange = Counter()
    class_counts = Counter()
    for asset in assets:
        description = descriptions.get(f"{asset['classid']}_{asset['instanceid']}")
        if not isinstance(description, dict):
            _ошибка_формата()
        tags = description.get("tags", [])
        if not isinstance(tags, list):
            _ошибка_формата()
        is_card = any(
            isinstance(tag, dict) and tag.get("internal_name") == "item_class_2"
            for tag in tags
        )
        is_normal = any(
            isinstance(tag, dict) and tag.get("internal_name") == "cardborder_0"
            for tag in tags
        )
        if not (is_card and is_normal):
            continue
        class_counts[(asset["classid"], asset["instanceid"])] += 1
        game_name = next((
            tag.get("localized_tag_name")
            for tag in tags
            if isinstance(tag, dict)
            and tag.get("category") == "Game"
            and isinstance(tag.get("localized_tag_name"), str)
            and tag["localized_tag_name"].strip()
        ), "Неизвестная игра")
        card_name = description.get("market_hash_name") or description.get("name") or "Card"
        if (
            not isinstance(game_name, str)
            or len(game_name) > 256
            or not isinstance(card_name, str)
            or len(card_name) > 256
        ):
            _ошибка_формата()
        flag = description.get("tradable")
        if type(flag) is not bool:
            flag = None
        exchange[flag] += 1
        key = (game_name[:256], card_name[:256], flag)
        grouped[key] = grouped.get(key, 0) + 1

    rows = [
        {"игра": game, "карточка": card, "количество": count,
         **({"обменивается": flag} if flag is not None else {})}
        for (game, card, flag), count in sorted(
            grouped.items(), key=lambda item: (item[0][0].casefold(), item[0][1].casefold(), str(item[0][2])),
        )
    ]
    shown_rows = rows[:500]
    configured_sets = None
    if set_rules is not None and product_names is not None:
        from services.steam_set_product_rules import SteamSetProductRules

        if not isinstance(set_rules, SteamSetProductRules) or not isinstance(product_names, Mapping):
            _ошибка_формата()
        rows_by_product = []
        for product in set_rules.товары():
            name = product_names.get(product)
            if (not isinstance(name, str) or not name or len(name) > 256
                    or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in name)):
                _ошибка_формата()
            count = min(class_counts[pair] for pair in set_rules.классы(product))
            rows_by_product.append({"название": name, "наборов": count})
        rows_by_product.sort(key=lambda row: row["название"].casefold())
        configured_sets = {"строки": rows_by_product[:100], "обрезано": len(rows_by_product) > 100}

    return {
        "профиль": profile_name,
        "отображаемое_имя": display_name,
        "steam_id_из_конфигурации": configured_steam_id,
        "профиль_asf": bot_name,
        "связь_steamid64": "не подтверждена",
        "количество_карточек": sum(grouped.values()),
        "метки_обмена": {
            "обмениваемые": exchange[True],
            "необмениваемые": exchange[False],
            "нет_данных": exchange[None],
        },
        "полные_наборы": None,
        "доступность_наборов": "не подтверждена",
        "наборы_по_правилам": configured_sets,
        "список_обрезан": len(rows) > len(shown_rows),
        "карточки": shown_rows,
    }
