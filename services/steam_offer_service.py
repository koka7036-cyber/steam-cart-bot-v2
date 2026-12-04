"""Чистые правила сверки Steam offers без Telegram и сетевых вызовов."""
from __future__ import annotations

from typing import Any

STEAM_ID64_BASE = 76561197960265728


def normalize_steam_account_id(value: Any) -> str:
    """Normalize accountid3, SteamID64, and ``[U:1:...]`` identifiers."""
    raw = str(value or "").strip()
    if raw.startswith("[U:1:") and raw.endswith("]"):
        raw = raw[5:-1]
    if not raw.isascii() or not raw.isdigit() or len(raw) > 17:
        return ""
    number = int(raw)
    account_id_limit = 1 << 32
    if STEAM_ID64_BASE <= number < STEAM_ID64_BASE + account_id_limit:
        number -= STEAM_ID64_BASE
    if not 0 < number < account_id_limit:
        return ""
    return str(number)


def classify_recipient_match(expected: Any, actual: Any) -> str:
    """Classify recipient evidence without treating missing IDs as a match."""
    expected_id = normalize_steam_account_id(expected)
    actual_id = normalize_steam_account_id(actual)
    if expected_id and actual_id and expected_id == actual_id:
        return "same_profile"
    if expected_id and actual_id:
        return "wrong_recipient"
    return "unknown_recipient"


def validate_trade_recipient(
    expected: Any,
    trade_partner: Any,
) -> tuple[bool, str]:
    """Require an independently recorded recipient; a buyer URL is not evidence."""
    match = classify_recipient_match(expected, trade_partner)
    if match == "same_profile":
        return True, ""
    if match == "wrong_recipient":
        return False, "Steam-отправка заблокирована: получатель не совпадает с ожидаемым."
    return False, "Steam-отправка заблокирована: ожидаемый получатель не подтверждён."


def найти_строгие_подтверждения(orders: dict[str, Any], statuses: list[dict[str, Any]] | None) -> list[tuple[str, str, str]]:
    """Вернуть (ключ, прежний статус, offer_id) только для безопасного completion."""
    by_offer: dict[str, tuple[str, dict[str, Any]] | None] = {}
    for key, order in orders.items():
        if not isinstance(order, dict) or not order.get("steam_trade_offer_id"):
            continue
        offer_id = str(order["steam_trade_offer_id"])
        if offer_id in by_offer:
            # One external offer cannot safely prove completion for a single
            # local order when the ledger binds it to multiple records.
            by_offer[offer_id] = None
        else:
            by_offer[offer_id] = (key, order)
    accepted_by_offer: dict[str, tuple[str, str | None]] = {}
    ambiguous_status_offers: set[str] = set()
    for item in statuses or []:
        if not isinstance(item, dict):
            continue
        if item.get("status") != "accepted":
            continue
        offer_id = str(item.get("offer_id"))
        raw_asset_count = item.get("asset_count")
        if isinstance(raw_asset_count, bool):
            asset_count = None
        elif isinstance(raw_asset_count, int):
            asset_count = str(raw_asset_count) if raw_asset_count >= 0 else None
        elif (
            isinstance(raw_asset_count, str)
            and raw_asset_count.isascii()
            and raw_asset_count.isdigit()
        ):
            asset_count = raw_asset_count.lstrip("0") or "0"
        else:
            asset_count = None
        evidence = (normalize_steam_account_id(item.get("partner_id")), asset_count)
        previous_evidence = accepted_by_offer.get(offer_id)
        if previous_evidence is None:
            accepted_by_offer[offer_id] = evidence
        elif previous_evidence != evidence:
            ambiguous_status_offers.add(offer_id)

    changed = []
    for offer_id, (actual_partner, actual_asset_count) in accepted_by_offer.items():
        if offer_id in ambiguous_status_offers:
            continue
        match = by_offer.get(offer_id)
        if not match:
            continue
        key, order = match
        if order.get("status") not in {"offer_sent", "offer_pending_confirmation"}:
            continue
        reservation = order.get("reservation")
        asset_ids = reservation.get("asset_ids") if isinstance(reservation, dict) else None
        expected_partner = normalize_steam_account_id(order.get("expected_steam_partner_id"))
        expected_assets = len(asset_ids) if isinstance(asset_ids, list) else 0
        if not expected_partner or expected_partner != actual_partner:
            continue
        if expected_assets <= 0 or actual_asset_count != str(expected_assets):
            continue
        changed.append((key, str(order.get("status")), offer_id))
    return changed
