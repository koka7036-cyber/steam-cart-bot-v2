"""Read-only account-scoped projection of Steam Community card inventory."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_session_registry import SteamSessionRegistry
from steam_inventory import SteamInventoryPaginationError, collect_inventory_pages


@dataclass(frozen=True, slots=True)
class SteamInventoryCard:
    unit_id: str
    asset_id: str
    game_name: str
    card_name: str


@dataclass(frozen=True, slots=True)
class SteamAccountInventorySnapshot:
    steamid64: str
    cards: tuple[SteamInventoryCard, ...]


class SteamAccountInventoryReader:
    """Fetch all pages through a validated account session and scope every ID.

    The injected fetcher receives ``(steamid64, cookie, cursor)``. This class
    neither persists inventory nor writes to the shared stock or runtime cache.
    """

    def __init__(
        self,
        session_registry: SteamSessionRegistry,
        fetch_page: Callable[[str, str, str | None], dict[str, Any]],
    ) -> None:
        if not isinstance(session_registry, SteamSessionRegistry):
            raise ValueError("Для чтения Steam-инвентаря нужен реестр проверенных сессий")
        if not callable(fetch_page):
            raise ValueError("Для чтения Steam-инвентаря нужен page fetcher")
        self._session_registry = session_registry
        self._fetch_page = fetch_page

    def получить(self, steamid64: str) -> SteamAccountInventorySnapshot:
        session = self._session_registry.get(steamid64)
        if session is None:
            raise ValueError("Steam web-сессия не подтверждена для выбранного аккаунта")

        def fetch(cursor: str | None) -> dict[str, Any]:
            try:
                return self._fetch_page(session.steamid64, session.cookie, cursor)
            except Exception:
                raise SteamInventoryPaginationError(
                    "Ошибка чтения страницы Steam-инвентаря; результат отброшен."
                ) from None

        try:
            assets, descriptions = collect_inventory_pages(fetch)
            cards: list[SteamInventoryCard] = []
            for asset in assets:
                description = descriptions[f"{asset['classid']}_{asset['instanceid']}"]
                tags = description.get("tags", [])
                if not isinstance(tags, list):
                    continue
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
                game_name = next(
                    (
                        tag.get("localized_tag_name")
                        for tag in tags
                        if isinstance(tag, dict)
                        and tag.get("category") == "Game"
                        and isinstance(tag.get("localized_tag_name"), str)
                        and tag["localized_tag_name"].strip()
                    ),
                    "Неизвестная игра",
                )
                raw_name = description.get("market_hash_name") or description.get("name")
                card_name = raw_name if isinstance(raw_name, str) and raw_name else "Card"
                unit_id = сформировать_идентификатор_единицы(
                    session.steamid64, asset["assetid"],
                )
                canonical_asset_id = unit_id.rsplit(":", 1)[1]
                cards.append(SteamInventoryCard(
                    unit_id=unit_id,
                    asset_id=canonical_asset_id,
                    game_name=game_name,
                    card_name=card_name,
                ))
            return SteamAccountInventorySnapshot(session.steamid64, tuple(cards))
        except SteamInventoryPaginationError:
            raise
        except Exception:
            raise SteamInventoryPaginationError(
                "Ответ Steam-инвентаря нельзя безопасно преобразовать; результат отброшен."
            ) from None
