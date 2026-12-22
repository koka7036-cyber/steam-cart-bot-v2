"""Read-only account-scoped projection of Steam Community card inventory."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import math
from typing import Any

from services.steam_asset_identity import (
    разобрать_идентификатор_единицы,
    сформировать_идентификатор_единицы,
)
from services.steam_session_registry import SteamSessionRegistry
from steam_inventory import (
    SteamInventoryPaginationError,
    SteamInventoryRateLimitError,
    collect_inventory_pages,
    parse_retry_after_seconds,
)


@dataclass(frozen=True, slots=True)
class SteamInventoryCard:
    unit_id: str
    asset_id: str
    game_name: str
    card_name: str
    class_id: str | None = None
    instance_id: str | None = None
    tradable: bool | None = None


def проверить_класс_steam(class_id: object, instance_id: object) -> tuple[str, str]:
    """Проверить точную пару Steam classid/instanceid без названий карточек."""
    for value in (class_id, instance_id):
        if (not isinstance(value, str) or not value.isascii() or not value.isdigit()
                or len(value) > 32 or (len(value) > 1 and value.startswith("0"))):
            raise ValueError("Некорректный идентификатор класса Steam")
    if class_id == "0":
        raise ValueError("Класс Steam не может быть нулевым")
    return class_id, instance_id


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
            except SteamInventoryRateLimitError as exc:
                retry_after = parse_retry_after_seconds(exc.retry_after_seconds)
                raise SteamInventoryRateLimitError(
                    f"HTTP 429; retry after {retry_after}",
                    retry_after_seconds=retry_after,
                ) from None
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
                class_id, instance_id = проверить_класс_steam(asset["classid"], asset["instanceid"])
                cards.append(SteamInventoryCard(
                    unit_id=unit_id,
                    asset_id=canonical_asset_id,
                    game_name=game_name,
                    card_name=card_name,
                    class_id=class_id,
                    instance_id=instance_id,
                ))
            return SteamAccountInventorySnapshot(session.steamid64, tuple(cards))
        except SteamInventoryPaginationError:
            raise
        except Exception:
            raise SteamInventoryPaginationError(
                "Ответ Steam-инвентаря нельзя безопасно преобразовать; результат отброшен."
            ) from None

    def получить_несколько(
        self,
        steamid64_values: Iterable[str],
    ) -> tuple[SteamAccountInventorySnapshot, ...]:
        """Fetch complete, separate snapshots for several prevalidated accounts.

        All requested sessions are checked before the first network call. The
        method returns only after every snapshot succeeds and never merges
        account inventory into the legacy single-owner cache.
        """
        if isinstance(steamid64_values, (str, bytes)):
            raise ValueError("SteamID64 аккаунтов должны быть переданы отдельной последовательностью")
        try:
            raw_accounts = tuple(steamid64_values)
        except TypeError:
            raise ValueError("SteamID64 аккаунтов должны быть итерируемыми") from None
        if not raw_accounts:
            raise ValueError("Для чтения Steam-инвентаря укажи хотя бы один аккаунт")

        accounts: list[str] = []
        for raw_account in raw_accounts:
            if not isinstance(raw_account, str):
                raise ValueError("Каждый Steam-аккаунт должен иметь тип SteamID64")
            try:
                account = разобрать_идентификатор_единицы(
                    сформировать_идентификатор_единицы(raw_account, "1")
                ).steamid64
            except (TypeError, ValueError):
                raise ValueError("Для чтения инвентаря требуется корректный SteamID64") from None
            if account in accounts:
                raise ValueError("В списке Steam-аккаунтов повторяется SteamID64")
            accounts.append(account)

        # Validate every session before touching the network so a missing or
        # revoked profile cannot produce a misleading partial batch.
        for account in accounts:
            try:
                session = self._session_registry.get(account)
            except (TypeError, ValueError):
                session = None
            if session is None or session.steamid64 != account:
                raise ValueError("Steam web-сессия не подтверждена для выбранного аккаунта")

        snapshots = tuple(self.получить(account) for account in accounts)
        if any(snapshot.steamid64 != account for account, snapshot in zip(accounts, snapshots)):
            raise ValueError("В ответе Steam нарушена привязка снимка к аккаунту")
        return snapshots

    def получить_несколько_остатков(
        self,
        steamid64_values: Iterable[str],
        updated_at: int | float,
        *,
        orders: dict[str, Any] | list[Any] | tuple[Any, ...] | None = None,
        vouchers: dict[str, Any] | None = None,
        consumed_asset_ids: list[str] | tuple[str, ...] = (),
        consumed_asset_ids_by_steamid: dict[str, Any] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Fetch and owner-filter a complete batch without persisting it."""
        snapshots = self.получить_несколько(steamid64_values)
        from services.steam_account_inventory_projection import проецировать_остатки_снимков

        return проецировать_остатки_снимков(
            snapshots,
            updated_at,
            orders=orders,
            vouchers=vouchers,
            consumed_asset_ids=consumed_asset_ids,
            consumed_asset_ids_by_steamid=consumed_asset_ids_by_steamid,
        )


def сформировать_кэш_инвентаря(
    snapshot: SteamAccountInventorySnapshot,
    updated_at: int | float,
) -> dict[str, Any]:
    """Project a complete account snapshot to the legacy cache with its owner."""
    if not isinstance(snapshot, SteamAccountInventorySnapshot):
        raise ValueError("Для кэша требуется полный снимок Steam-инвентаря")
    if (
        isinstance(updated_at, bool)
        or not isinstance(updated_at, (int, float))
        or not math.isfinite(updated_at)
    ):
        raise ValueError("Время снимка Steam-инвентаря задано некорректно")
    games: dict[str, dict[str, list[str]]] = {}
    seen_units: set[str] = set()
    card_classes = {}
    has_classes = any(card.class_id is not None or card.instance_id is not None for card in snapshot.cards
                      if isinstance(card, SteamInventoryCard))
    for card in snapshot.cards:
        if (
            not isinstance(card, SteamInventoryCard)
            or not isinstance(card.game_name, str)
            or not card.game_name
            or not isinstance(card.card_name, str)
            or not card.card_name
            or not isinstance(card.asset_id, str)
        ):
            raise ValueError("Снимок Steam содержит некорректную складскую единицу")
        reference = сформировать_идентификатор_единицы(
            snapshot.steamid64, card.asset_id,
        )
        if card.unit_id != reference or card.unit_id in seen_units:
            raise ValueError("Снимок Steam содержит некорректную или повторную единицу")
        seen_units.add(card.unit_id)
        if has_classes:
            card_classes[card.asset_id] = list(проверить_класс_steam(card.class_id, card.instance_id))
        games.setdefault(card.game_name, {}).setdefault(card.card_name, []).append(card.asset_id)
    total_cards = sum(
        len(asset_ids)
        for cards in games.values()
        for asset_ids in cards.values()
    )
    cache = {
        "steamid64": snapshot.steamid64,
        "updated_at": float(updated_at),
        "total_cards": total_cards,
        "games": games,
    }
    if has_classes or not snapshot.cards:
        cache["card_classes"] = card_classes
    return cache


def снимок_из_кэша_steam(cache: dict[str, Any]) -> SteamAccountInventorySnapshot:
    """Восстановить снимок с точными классами. Старый кэш без классов отклоняется."""
    if not isinstance(cache, dict) or not isinstance(cache.get("games"), dict):
        raise ValueError("Некорректный кэш Steam")
    owner = cache.get("steamid64")
    сформировать_идентификатор_единицы(owner, "1")
    classes = cache.get("card_classes")
    if not isinstance(classes, dict):
        raise ValueError("В кэше Steam отсутствуют классы карточек")
    cards = []
    seen = set()
    for game, groups in cache["games"].items():
        if not isinstance(groups, dict):
            raise ValueError("Некорректная группа Steam")
        for name, assets in groups.items():
            if not isinstance(assets, list):
                raise ValueError("Некорректный список Steam")
            for asset in assets:
                if not isinstance(asset, str) or asset in seen:
                    raise ValueError("Повторный или некорректный актив Steam")
                unit = сформировать_идентификатор_единицы(owner, asset)
                if unit.rsplit(":", 1)[1] != asset:
                    raise ValueError("Неканонический актив Steam")
                pair = classes.get(asset)
                if not isinstance(pair, list) or len(pair) != 2:
                    raise ValueError("Для актива Steam отсутствует класс")
                class_id, instance_id = проверить_класс_steam(*pair)
                cards.append(SteamInventoryCard(unit, asset, game, name, class_id, instance_id))
                seen.add(asset)
    if set(classes) != seen or type(cache.get("total_cards")) is not int or cache["total_cards"] != len(seen):
        raise ValueError("Состав классов Steam не совпадает с кэшем")
    snapshot = SteamAccountInventorySnapshot(owner, tuple(cards))
    сформировать_кэш_инвентаря(snapshot, 0)
    return snapshot


def отфильтровать_классы_кэша_steam(cache: dict[str, Any]) -> dict[str, Any]:
    """Оставить метаданные только доступных активов после фильтрации."""
    if "card_classes" not in cache:
        return cache
    classes = cache["card_classes"]
    if not isinstance(classes, dict):
        return {key: value for key, value in cache.items() if key != "card_classes"}
    assets = {asset for groups in cache["games"].values() for ids in groups.values() for asset in ids}
    return {**cache, "card_classes": {asset: pair for asset, pair in classes.items() if asset in assets}}
