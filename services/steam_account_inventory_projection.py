"""Owner-aware stock projection for isolated Steam account snapshots."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_account_inventory import отфильтровать_классы_кэша_steam


_ORDER_STATES = {
    "new", "awaiting_input", "input_received", "reserved", "review",
    "retry_required", "sending", "delivery_uncertain", "offer_sent",
    "offer_pending_confirmation", "completion_review", "refund_review",
    "completed", "delivered", "cancelled", "refunded", "refunded_cancelled",
}
_RESERVATION_REQUIRED_STATES = {
    "reserved", "sending", "delivery_uncertain", "offer_sent",
    "offer_pending_confirmation", "completion_review", "refund_review",
}
_VOUCHER_RESERVED_STATES = {
    "sending", "uncertain", "recipient_unverified", "sent", "created_unconfirmed",
}


def _account(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return сформировать_идентификатор_единицы(value, "1").split(":")[2]
    except (TypeError, ValueError):
        return None


def _asset_ids(values: object, *, strict: bool = False) -> set[str] | None:
    if not isinstance(values, (list, tuple)) or not values:
        return None
    result: set[str] = set()
    for value in values:
        asset_id = str(value)
        if strict and (asset_id.startswith("0") or len(asset_id) > 32):
            return None
        if not asset_id.isascii() or not asset_id.isdigit() or asset_id in result:
            return None
        result.add(asset_id)
    return result


def проектировать_остаток_аккаунта(
    cache_data: dict[str, Any],
    steamid64: str,
    orders: Mapping[str, Any] | list[Any] | tuple[Any, ...] | None = None,
    vouchers: Mapping[str, Any] | None = None,
    consumed_asset_ids: list[str] | tuple[str, ...] = (),
    consumed_asset_ids_by_steamid: Mapping[str, Any] | None = None,
    *, strict: bool = False,
) -> dict[str, Any]:
    """Filter one account snapshot without confusing equal IDs from other profiles.

    Legacy reservations or sold-asset tombstones with no owner cannot safely be
    assigned to a profile, so this projection returns an empty stock view until
    those records are reconciled. The function never mutates its inputs.
    """
    expected_owner = _account(steamid64)

    def empty_projection() -> dict[str, Any]:
        if strict:
            raise ValueError("Невозможно подтвердить остатки по журналам Steam")
        filtered = dict(cache_data) if isinstance(cache_data, dict) else {}
        games = cache_data.get("games", {}) if isinstance(cache_data, dict) else {}
        filtered["games"] = {
            game: {card: [] for card in cards}
            for game, cards in games.items()
            if isinstance(cards, dict)
        } if isinstance(games, dict) else {}
        filtered["total_cards"] = 0
        return отфильтровать_классы_кэша_steam(filtered)

    if (
        expected_owner is None
        or not isinstance(cache_data, dict)
        or cache_data.get("steamid64") != expected_owner
    ):
        return empty_projection()
    if orders is None:
        orders = {}
    elif isinstance(orders, (list, tuple)):
        orders = {str(index): order for index, order in enumerate(orders)}
    voucher_records = {} if vouchers is None else vouchers
    if not isinstance(orders, Mapping) or not isinstance(voucher_records, Mapping):
        return empty_projection()
    if not isinstance(consumed_asset_ids, (list, tuple)):
        return empty_projection()
    flat_tombstones: set[str] = set()
    if (
        any(not str(value).isascii() or not str(value).isdigit() for value in consumed_asset_ids)
        or len({str(value) for value in consumed_asset_ids}) != len(consumed_asset_ids)
    ):
        return empty_projection()
    flat_tombstones.update(str(value) for value in consumed_asset_ids)
    tombstones_by_owner = consumed_asset_ids_by_steamid or {}
    if not isinstance(tombstones_by_owner, Mapping):
        return empty_projection()

    reserved_ids: set[str] = set()
    for owner, values in tombstones_by_owner.items():
        canonical_owner = _account(owner)
        ids = _asset_ids(values, strict=strict)
        if canonical_owner is None or ids is None:
            return empty_projection()
        if canonical_owner == expected_owner:
            reserved_ids.update(ids)
    mapped_tombstones = {
        str(asset_id)
        for values in tombstones_by_owner.values()
        for asset_id in values
    }
    # A legacy flat list is safe only when every ID is represented by the
    # owner map. Never infer ownership from the current cache/profile.
    if not flat_tombstones.issubset(mapped_tombstones):
        return empty_projection()

    # В строгом режиме сводный список уже включает списания из самих заказов.
    # Разрешаем пересечение только со сводкой, сохраняя проверку между заказами.
    archived_ids = reserved_ids.copy() if strict else set()
    for record in orders.values():
        if not isinstance(record, dict):
            return empty_projection()
        status = record.get("status")
        if not isinstance(status, str) or status not in _ORDER_STATES:
            return empty_projection()

        if "consumed_asset_ids" in record:
            consumed = record.get("consumed_asset_ids")
            if not isinstance(consumed, list):
                return empty_projection()
            if consumed:
                owner = _account(record.get("consumed_steamid64"))
                ids = _asset_ids(consumed, strict=strict)
                if owner is None or ids is None:
                    return empty_projection()
                if owner == expected_owner:
                    if reserved_ids.intersection(ids) - archived_ids:
                        return empty_projection()
                    archived_ids.difference_update(ids)
                    reserved_ids.update(ids)

        reservation = record.get("reservation")
        if reservation is None:
            if status in _RESERVATION_REQUIRED_STATES or (
                status == "review"
                and record.get("manual_review_reason") in {"wrong_recipient", "recipient_unverified"}
            ):
                return empty_projection()
            continue
        if not isinstance(reservation, dict):
            return empty_projection()
        owner = _account(reservation.get("steamid64"))
        ids = _asset_ids(reservation.get("asset_ids"), strict=strict)
        if owner is None or ids is None:
            return empty_projection()
        if owner == expected_owner:
            if reserved_ids.intersection(ids):
                return empty_projection()
            reserved_ids.update(ids)

    for voucher in voucher_records.values():
        if not isinstance(voucher, dict):
            return empty_projection()
        state = voucher.get("delivery_state")
        if state is not None and state != "" and (
            not isinstance(state, str) or state not in (_VOUCHER_RESERVED_STATES | {"failed"})
        ):
            return empty_projection()
        used = voucher.get("used", False)
        if not isinstance(used, bool):
            return empty_projection()
        has_offer_id = "trade_offer_id" in voucher
        offer_id = voucher.get("trade_offer_id")
        if has_offer_id and (
            isinstance(offer_id, bool)
            or not isinstance(offer_id, (str, int))
            or not str(offer_id).strip()
        ):
            return empty_projection()
        has_reservation = "reserved_asset_ids" in voucher
        should_reserve = state in _VOUCHER_RESERVED_STATES or used or has_offer_id or has_reservation
        if not should_reserve:
            continue
        owner = _account(voucher.get("steamid64"))
        ids = _asset_ids(voucher.get("reserved_asset_ids"), strict=strict)
        if owner is None or ids is None:
            return empty_projection()
        if owner == expected_owner:
            if reserved_ids.intersection(ids):
                return empty_projection()
            reserved_ids.update(ids)

    games = cache_data.get("games")
    if not isinstance(games, dict):
        return empty_projection()
    filtered_games: dict[str, dict[str, list[str]]] = {}
    seen: set[str] = set()
    for game, cards in games.items():
        if not isinstance(cards, dict):
            return empty_projection()
        filtered_cards: dict[str, list[str]] = {}
        for card, raw_ids in cards.items():
            if not isinstance(raw_ids, list):
                return empty_projection()
            available: list[str] = []
            for raw_id in raw_ids:
                asset_id = str(raw_id)
                if not asset_id.isascii() or not asset_id.isdigit() or asset_id in seen:
                    return empty_projection()
                seen.add(asset_id)
                if asset_id not in reserved_ids:
                    available.append(asset_id)
            filtered_cards[card] = available
        filtered_games[game] = filtered_cards

    filtered = dict(cache_data)
    filtered["games"] = filtered_games
    filtered["total_cards"] = sum(len(ids) for cards in filtered_games.values() for ids in cards.values())
    return отфильтровать_классы_кэша_steam(filtered)


def проецировать_остатки_снимков(
    snapshots: list[Any] | tuple[Any, ...],
    updated_at: int | float,
    orders: Mapping[str, Any] | list[Any] | tuple[Any, ...] | None = None,
    vouchers: Mapping[str, Any] | None = None,
    consumed_asset_ids: list[str] | tuple[str, ...] = (),
    consumed_asset_ids_by_steamid: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compose complete read-only account snapshots with shared ledger views.

    The returned cache-shaped dictionaries remain separate by SteamID64 and
    no data is written to the runtime cache or any ledger.
    """
    from services.steam_account_inventory import (
        SteamAccountInventorySnapshot,
        сформировать_кэш_инвентаря,
    )

    if not isinstance(snapshots, (list, tuple)) or not snapshots:
        raise ValueError("Нужен непустой набор снимков Steam-инвентаря")
    result: dict[str, dict[str, Any]] = {}
    owners: set[str] = set()
    for snapshot in snapshots:
        if not isinstance(snapshot, SteamAccountInventorySnapshot):
            raise ValueError("Набор содержит объект, не являющийся снимком Steam-инвентаря")
        owner = snapshot.steamid64
        owner_key = _account(owner)
        if owner_key is None:
            raise ValueError("Снимок содержит некорректный SteamID64")
        if owner_key in owners:
            raise ValueError("В наборе повторяется владелец Steam-снимка")
        owners.add(owner_key)
        cache = сформировать_кэш_инвентаря(snapshot, updated_at)
        result[owner] = проектировать_остаток_аккаунта(
            cache,
            owner,
            orders=orders,
            vouchers=vouchers,
            consumed_asset_ids=consumed_asset_ids,
            consumed_asset_ids_by_steamid=consumed_asset_ids_by_steamid,
        )
    return result
