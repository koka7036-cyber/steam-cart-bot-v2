"""Чистые правила сверки Steam offers без Telegram и сетевых вызовов."""
from __future__ import annotations

from typing import Any


def найти_строгие_подтверждения(orders: dict[str, Any], statuses: list[dict[str, Any]] | None) -> list[tuple[str, str, str]]:
    """Вернуть (ключ, прежний статус, offer_id) только для безопасного completion."""
    by_offer = {
        str(order.get("steam_trade_offer_id")): (key, order)
        for key, order in orders.items()
        if isinstance(order, dict) and order.get("steam_trade_offer_id")
    }
    changed = []
    for item in statuses or []:
        if item.get("status") != "accepted":
            continue
        match = by_offer.get(str(item.get("offer_id")))
        if not match:
            continue
        key, order = match
        if order.get("status") not in {"offer_sent", "offer_pending_confirmation"}:
            continue
        reservation = order.get("reservation")
        asset_ids = reservation.get("asset_ids") if isinstance(reservation, dict) else None
        expected_partner = str(order.get("steam_trade_partner_id") or "")
        actual_partner = str(item.get("partner_id") or "")
        expected_assets = len(asset_ids) if isinstance(asset_ids, list) else 0
        if not expected_partner or expected_partner != actual_partner:
            continue
        if expected_assets <= 0 or int(item.get("asset_count") or 0) != expected_assets:
            continue
        changed.append((key, str(order.get("status")), str(item.get("offer_id"))))
    return changed
