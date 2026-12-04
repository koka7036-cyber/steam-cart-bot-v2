"""Safe, dependency-free Playerok deal ledger.

Only non-secret metadata is persisted. Trade URLs, message bodies, session tokens,
cookies, and buyer credentials must never be written to this ledger.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from threading import RLock
from typing import Any


ACTIVE_INPUT_STATUSES = {"awaiting_trade_url", "manual_review", "needs_review"}
FINAL_PLATFORM_STATUSES = {"confirmed", "rolled_back"}
CLOSED_FOR_INPUT_STATUSES = {"sent", "confirmed", "rolled_back", "problem", "problem_resolved"}
MAX_PENDING_EVENTS = 1000
MAX_PENDING_NOTIFICATIONS = 1000
MAX_PENDING_NOTIFICATION_TEXT = 3500
MAX_UNMATCHED_TRADE_MESSAGES = 10000
MAX_TRADE_MESSAGE_IDS_PER_DEAL = 1000
MAX_CONFLICTING_CHAT_IDS_PER_DEAL = 100
_HISTORY_NAMES_RU = {
    "unmatched_trade_messages": "несопоставленных сообщений",
    "trade_message_ids": "ID трейд-сообщений одной сделки",
    "conflicting_chat_ids": "конфликтующих чатов одной сделки",
}
_PLAYEROK_EVENT_TYPES = {
    "INITIAL_SYNC", "ITEM_PAID", "NEW_DEAL", "NEW_MESSAGE", "ITEM_SENT",
    "DEAL_CONFIRMED", "DEAL_CONFIRMED_AUTOMATICALLY", "DEAL_ROLLED_BACK",
    "DEAL_HAS_PROBLEM", "DEAL_PROBLEM_RESOLVED", "DEAL_STATUS_CHANGED",
}
_URL_RE = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
_ID_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_SECRET_RE = re.compile(
    r"\b(?:token|токен|access_token|session|сессия|cookie|куки|jwt)\s*[=:]\s*[^\s&<>]+",
    re.IGNORECASE,
)
_LOCK = RLock()


class PlayerokHistoryCapacityError(ValueError):
    """A durable Playerok history is full; callers must retain the event for review."""

    def __init__(self, history_name: str, *, limit: int) -> None:
        label = _HISTORY_NAMES_RU.get(history_name)
        if label is None or not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("Invalid Playerok history capacity")
        super().__init__(
            f"Достигнут лимит истории {label} Playerok ({limit}); "
            "событие сохранено в очереди и требует ручного разбора."
        )


def _safe_text(value: Any, limit: int = 180) -> str | None:
    if value is None:
        return None
    text = str(value)
    # Item titles and status text are untrusted. Never persist URLs or token-like
    # fragments that may have been pasted into a marketplace listing name.
    text = _URL_RE.sub("[URL скрыта]", text)
    text = _SECRET_RE.sub("[секрет скрыт]", text)
    text = " ".join(text.split()).strip()
    if not text:
        return None
    return text[:limit]


def _safe_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value
    # Identifiers should never contain URLs, cookie strings or credential fields.
    if (
        raw != raw.strip()
        or len(raw) > 128
        or _URL_RE.search(raw)
        or _SECRET_RE.search(raw)
        or _ID_CONTROL_RE.search(raw)
    ):
        return None
    return raw if raw and raw.lower() not in {"none", "null"} else None


def normalize_platform_status(status: Any) -> str:
    """Normalize SDK enums/event names without depending on SDK imports."""
    if status is None:
        return "unknown"
    raw = getattr(status, "name", status)
    value = str(raw).strip().upper().split(".")[-1]
    value = value.replace(" ", "_")
    if value in {"PAID", "ITEM_PAID", "NEW_DEAL"}:
        return "paid"
    if value in {"PENDING", "AWAITING_SEND"}:
        return "pending"
    if value in {"SENT", "ITEM_SENT"}:
        return "sent"
    if value in {"CONFIRMED", "CONFIRMED_AUTOMATICALLY", "DEAL_CONFIRMED", "DEAL_CONFIRMED_AUTOMATICALLY"}:
        return "confirmed"
    if value in {"ROLLED_BACK", "DEAL_ROLLED_BACK"}:
        return "rolled_back"
    if value in {"HAS_PROBLEM", "DEAL_HAS_PROBLEM", "PROBLEM"}:
        return "problem"
    if value in {"PROBLEM_RESOLVED", "DEAL_PROBLEM_RESOLVED"}:
        return "problem_resolved"
    return "unknown"


def map_item_to_sets(item_id: Any, one_set_item_id: Any, five_set_item_id: Any) -> int | None:
    """Map a listing only by exact, unique IDs; never infer from a title."""
    listing_id = _safe_id(item_id)
    one_id = _safe_id(one_set_item_id)
    five_id = _safe_id(five_set_item_id)
    if not listing_id or (one_id and five_id and one_id == five_id):
        return None
    if one_id and listing_id == one_id:
        return 1
    if five_id and listing_id == five_id:
        return 5
    return None


def _initial_fulfillment(status: str, sets: int | None) -> str:
    # Platform terminal/problem states remain visible even if the listing ID
    # was not mapped; unknown quantity still requires review, but not re-delivery.
    if status == "confirmed":
        return "confirmed"
    if status == "rolled_back":
        return "rolled_back"
    if status == "problem":
        return "problem"
    if sets not in {1, 5}:
        return "needs_review"
    if status == "problem_resolved":
        return "manual_review"
    if status in {"paid", "pending"}:
        return "awaiting_trade_url"
    if status == "sent":
        return "sent"
    return "awaiting_payment"


def upsert_deal(
    orders: dict,
    *,
    deal_id: Any,
    status: Any,
    item_id: Any = None,
    item_name: Any = None,
    chat_id: Any = None,
    sets: int | None = None,
    event_type: str = "",
) -> tuple[dict, bool, bool]:
    """Upsert one marketplace deal and report (record, created, changed).

    Repeated events are idempotent. A stale PAID event cannot regress SENT or
    CONFIRMED. Conflicting listing IDs on the same deal force manual review.
    """
    safe_deal_id = _safe_id(deal_id)
    if not safe_deal_id:
        raise ValueError("Playerok deal ID is required")

    normalized_status = normalize_platform_status(status or event_type)
    safe_item_id = _safe_id(item_id)
    safe_item_name = _safe_text(item_name)
    safe_chat_id = _safe_id(chat_id)
    valid_sets = sets if isinstance(sets, int) and not isinstance(sets, bool) and sets in (1, 5) else None
    now = int(time.time())
    existing = orders.get(safe_deal_id)

    if not isinstance(existing, dict):
        record = {
            "deal_id": safe_deal_id,
            "platform_status": normalized_status,
            "fulfillment_status": _initial_fulfillment(normalized_status, valid_sets),
            "item_id": safe_item_id,
            "item_name": safe_item_name,
            "chat_id": safe_chat_id,
            "sets": valid_sets,
            "trade_url_received": False,
            "created_at": now,
            "updated_at": now,
        }
        orders[safe_deal_id] = record
        return record, True, True

    record = existing
    changed = False

    previous_item_id = _safe_id(record.get("item_id"))
    if previous_item_id and safe_item_id and previous_item_id != safe_item_id:
        if record.get("fulfillment_status") != "needs_review":
            record["fulfillment_status"] = "needs_review"
            changed = True
        if record.get("mapping_conflict") is not True:
            record["mapping_conflict"] = True
            changed = True
    elif not previous_item_id and safe_item_id:
        record["item_id"] = safe_item_id
        changed = True

    if safe_item_name and not record.get("item_name"):
        record["item_name"] = safe_item_name
        changed = True
    previous_chat_id = _safe_id(record.get("chat_id"))
    if safe_chat_id and not previous_chat_id:
        record["chat_id"] = safe_chat_id
        changed = True
    elif safe_chat_id and previous_chat_id != safe_chat_id:
        conflicting_chats = record.setdefault("conflicting_chat_ids", [])
        if not isinstance(conflicting_chats, list):
            raise ValueError("Invalid Playerok chat conflict history")
        if safe_chat_id not in conflicting_chats:
            if len(conflicting_chats) >= MAX_CONFLICTING_CHAT_IDS_PER_DEAL:
                raise PlayerokHistoryCapacityError(
                    "conflicting_chat_ids", limit=MAX_CONFLICTING_CHAT_IDS_PER_DEAL,
                )
            conflicting_chats.append(safe_chat_id)
            changed = True
        if record.get("mapping_conflict") is not True:
            record["mapping_conflict"] = True
            changed = True
        if record.get("fulfillment_status") != "needs_review":
            record["fulfillment_status"] = "needs_review"
            changed = True

    previous_sets = record.get("sets")
    if previous_sets not in {1, 5} and valid_sets in {1, 5} and not record.get("mapping_conflict"):
        record["sets"] = valid_sets
        changed = True
    elif previous_sets in {1, 5} and valid_sets in {1, 5} and previous_sets != valid_sets:
        if record.get("fulfillment_status") != "needs_review":
            record["fulfillment_status"] = "needs_review"
            changed = True
        if record.get("mapping_conflict") is not True:
            record["mapping_conflict"] = True
            changed = True

    current_status = normalize_platform_status(record.get("platform_status"))
    terminal = current_status in FINAL_PLATFORM_STATUSES
    if (
        terminal
        and normalized_status == "problem"
        and record.get("fulfillment_status") not in {"needs_review", "manual_review"}
    ):
        # Не откатываем подтверждённый платформой статус, но конфликт требует ручной проверки.
        record["fulfillment_status"] = "manual_review"
        changed = True
    if normalized_status != "unknown" and normalized_status != current_status:
        # Do not let late/replayed events move a completed deal backward.
        should_update = (
            not terminal
            and (
                normalized_status in {"confirmed", "rolled_back", "problem", "problem_resolved"}
                or (current_status == "unknown" and normalized_status in {"paid", "pending"})
                or (current_status in {"unknown", "pending", "paid"} and normalized_status in {"sent", "confirmed"})
                or (current_status == "pending" and normalized_status == "paid")
            )
        )
        if should_update:
            record["platform_status"] = normalized_status
            if record.get("mapping_conflict"):
                # Keep conflicting listing/quantity mappings in manual review.
                record["fulfillment_status"] = "needs_review"
            elif normalized_status in {"confirmed", "rolled_back", "problem"}:
                record["fulfillment_status"] = normalized_status
            elif normalized_status == "problem_resolved":
                record["fulfillment_status"] = "manual_review"
            elif normalized_status == "sent":
                record["fulfillment_status"] = "sent"
            elif normalized_status in {"paid", "pending"} and record.get("fulfillment_status") == "awaiting_payment":
                record["fulfillment_status"] = "awaiting_trade_url"
            changed = True

    if record.get("sets") not in {1, 5} and record.get("fulfillment_status") not in {"confirmed", "rolled_back", "problem"}:
        if record.get("fulfillment_status") != "needs_review":
            record["fulfillment_status"] = "needs_review"
            changed = True
    elif record.get("fulfillment_status") == "needs_review" and not record.get("mapping_conflict") and record.get("sets") in {1, 5}:
        # Resolve the mapping without reopening a sent or problem-resolved deal.
        platform_status = record.get("platform_status")
        if platform_status == "sent":
            new_fulfillment = "sent"
        elif platform_status == "problem_resolved":
            new_fulfillment = "manual_review"
        else:
            new_fulfillment = "manual_review" if record.get("trade_url_received") else (
                "awaiting_trade_url" if platform_status in {"paid", "pending"} else record.get("fulfillment_status")
            )
        if new_fulfillment != record.get("fulfillment_status"):
            record["fulfillment_status"] = new_fulfillment
            changed = True

    if changed:
        record["updated_at"] = now
    return record, False, changed


def _input_candidates_for_chat(orders: dict, chat_id: Any) -> list[dict]:
    safe_chat_id = _safe_id(chat_id)
    if not safe_chat_id:
        return []
    return [
        record for record in orders.values()
        if isinstance(record, dict)
        and (record.get("chat_id") == safe_chat_id or safe_chat_id in record.get("conflicting_chat_ids", []))
        and normalize_platform_status(record.get("platform_status")) not in CLOSED_FOR_INPUT_STATUSES
    ]


def active_orders_for_chat(orders: dict, chat_id: Any) -> list[dict]:
    return [
        record for record in _input_candidates_for_chat(orders, chat_id)
        if not record.get("mapping_conflict")
        and record.get("fulfillment_status") in ACTIVE_INPUT_STATUSES
        and normalize_platform_status(record.get("platform_status")) in {"paid", "pending"}
    ]


def mark_trade_url_received(
    orders: dict, *, chat_id: Any, deal_id: Any = None, message_id: Any = None,
    unmatched_messages: list | None = None,
) -> tuple[dict | None, str]:
    """Record only the fact a trade link arrived, never the link itself."""
    safe_message_id = _safe_id(message_id)
    if message_id is not None and not safe_message_id:
        raise ValueError("Invalid Playerok message ID")
    if safe_message_id:
        safe_chat_id = _safe_id(chat_id)
        if any(
            entry["chat_id"] == safe_chat_id and entry["message_id"] == safe_message_id
            for entry in unmatched_messages or []
        ):
            return None, "duplicate"
        if any(
            isinstance(record, dict)
            and record.get("chat_id") == safe_chat_id
            and safe_message_id in record.get("trade_message_ids", [])
            for record in orders.values()
        ):
            return None, "duplicate"
    candidates = _input_candidates_for_chat(orders, chat_id)
    if len(candidates) > 1:
        return None, "ambiguous"
    matches = active_orders_for_chat(orders, chat_id)
    if not matches:
        return None, "unmatched"
    record = matches[0]
    if deal_id is not None and _safe_id(deal_id) != record.get("deal_id"):
        return None, "unmatched"
    message_ids = record.get("trade_message_ids", [])
    if not isinstance(message_ids, list):
        raise ValueError("Invalid Playerok trade message history")
    if safe_message_id and len(message_ids) >= MAX_TRADE_MESSAGE_IDS_PER_DEAL:
        raise PlayerokHistoryCapacityError(
            "trade_message_ids", limit=MAX_TRADE_MESSAGE_IDS_PER_DEAL,
        )
    now = int(time.time())
    changed = not bool(record.get("trade_url_received"))
    if safe_message_id:
        record.setdefault("trade_message_ids", []).append(safe_message_id)
    record["trade_url_received"] = True
    if record.get("mapping_conflict"):
        # A buyer message must never clear a listing/quantity conflict.
        record["fulfillment_status"] = "needs_review"
    elif record.get("fulfillment_status") not in {"confirmed", "rolled_back", "problem", "sent"}:
        record["fulfillment_status"] = "needs_review" if record.get("sets") not in {1, 5} else "manual_review"
    if changed or safe_message_id:
        record["updated_at"] = now
    return record, "recorded" if changed else ("recorded_repeat" if safe_message_id else "duplicate")


def remember_unmatched_trade_message(ledger: dict, *, chat_id: Any, message_id: Any) -> None:
    safe_chat_id = _safe_id(chat_id)
    safe_message_id = _safe_id(message_id)
    if not safe_chat_id or not safe_message_id:
        raise ValueError("Invalid Playerok unmatched message identity")
    unmatched = ledger.setdefault("unmatched_trade_messages", [])
    if not isinstance(unmatched, list):
        raise ValueError("Invalid Playerok unmatched message history")
    if any(entry.get("chat_id") == safe_chat_id and entry.get("message_id") == safe_message_id
           for entry in unmatched if isinstance(entry, dict)):
        return
    if len(unmatched) >= MAX_UNMATCHED_TRADE_MESSAGES:
        raise PlayerokHistoryCapacityError(
            "unmatched_trade_messages", limit=MAX_UNMATCHED_TRADE_MESSAGES,
        )
    unmatched.append({
        "chat_id": safe_chat_id,
        "message_id": safe_message_id,
    })


def summarize_orders(orders: dict) -> dict[str, int]:
    records = [record for record in orders.values() if isinstance(record, dict)]
    fulfillment = [str(record.get("fulfillment_status") or "unknown") for record in records]
    platform_status = [normalize_platform_status(record.get("platform_status")) for record in records]
    return {
        "total": len(records),
        "paid": sum(
            1 for record, status in zip(records, platform_status)
            if status in {"paid", "pending"}
            and record.get("fulfillment_status") != "needs_review"
        ),
        "sent": sum(1 for status in platform_status if status == "sent"),
        "confirmed": sum(1 for status in platform_status if status == "confirmed"),
        "rolled_back": sum(1 for status in platform_status if status == "rolled_back"),
        "problem": sum(1 for status in platform_status if status == "problem"),
        "needs_review": sum(1 for status in fulfillment if status == "needs_review"),
        "awaiting_trade_url": sum(1 for status in fulfillment if status == "awaiting_trade_url"),
        "trade_url_received": sum(1 for record in records if record.get("trade_url_received")),
    }


def _safe_timestamp(value: Any) -> int | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if numeric <= 0 or numeric != numeric or numeric == float("inf"):
        return None
    return int(numeric)


_ALLOWED_PENDING_EVENT_FIELDS = {
    "event_type", "deal_id", "status", "item_id", "item_name", "chat_id",
    "message_id", "sets", "has_trade_url", "is_initial_sync", "seen_at",
}


def _normalize_pending_event(event: Any) -> dict:
    if not isinstance(event, dict) or set(event) - _ALLOWED_PENDING_EVENT_FIELDS:
        raise ValueError("Invalid Playerok pending event fields")
    event_type = event.get("event_type")
    if not isinstance(event_type, str) or event_type not in _PLAYEROK_EVENT_TYPES:
        raise ValueError("Invalid Playerok pending event type")
    deal_id = _safe_id(event.get("deal_id"))
    if event.get("deal_id") is not None and not deal_id:
        raise ValueError("Invalid Playerok pending deal ID")
    if event_type != "NEW_MESSAGE" and not deal_id:
        raise ValueError("Playerok pending event has no deal ID")
    item_id = _safe_id(event.get("item_id"))
    chat_id = _safe_id(event.get("chat_id"))
    message_id = _safe_id(event.get("message_id"))
    for field, safe_value in (("item_id", item_id), ("chat_id", chat_id), ("message_id", message_id)):
        if event.get(field) is not None and not safe_value:
            raise ValueError(f"Invalid Playerok pending {field}")
    raw_status = event.get("status") or event_type
    status = normalize_platform_status(raw_status)
    if status == "unknown" and event_type != "NEW_MESSAGE" and (
        not isinstance(raw_status, str) or raw_status.strip().lower() != "unknown"
    ):
        raise ValueError("Invalid Playerok pending status")
    sets = event.get("sets")
    if sets is not None and not (isinstance(sets, int) and not isinstance(sets, bool) and sets in (1, 5)):
        raise ValueError("Invalid Playerok pending quantity")
    has_trade_url = event.get("has_trade_url", False)
    is_initial_sync = event.get("is_initial_sync", False)
    if not isinstance(has_trade_url, bool) or not isinstance(is_initial_sync, bool):
        raise ValueError("Invalid Playerok pending event flags")
    if has_trade_url and (not chat_id or not message_id):
        raise ValueError("Playerok trade URL event has no message identity")
    normalized = {
        "event_type": event_type,
        "deal_id": deal_id,
        "status": status,
        "item_id": item_id,
        "item_name": _safe_text(event.get("item_name")),
        "chat_id": chat_id,
        "message_id": message_id,
        "sets": sets,
        "has_trade_url": has_trade_url,
        "is_initial_sync": is_initial_sync,
    }
    if event.get("seen_at") is not None:
        seen_at = _safe_timestamp(event["seen_at"])
        if seen_at is None:
            raise ValueError("Invalid Playerok pending event timestamp")
        normalized["seen_at"] = seen_at
    return normalized


def _pending_event_id(event: dict) -> str:
    identity = {key: value for key, value in event.items() if key != "seen_at"}
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def playerok_notification_id(event: dict, kind: str) -> str:
    """Return a stable notification identity for one normalized marketplace event."""
    if not isinstance(kind, str) or not re.fullmatch(r"[a-z0-9_-]{1,64}", kind):
        raise ValueError("Invalid Playerok notification kind")
    normalized_event = _normalize_pending_event(event)
    identity = {"event_id": _pending_event_id(normalized_event), "kind": kind}
    payload = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sanitize_pending_notification(entry: Any) -> dict:
    legacy_fields = {"notification_id", "chat_id", "text", "attempts", "retry_after"}
    if (
        not isinstance(entry, dict)
        or frozenset(entry) not in {frozenset(legacy_fields), frozenset(legacy_fields | {"delivery_state"})}
    ):
        raise ValueError("Invalid Playerok pending notification record")
    notification_id = entry.get("notification_id")
    chat_id = entry.get("chat_id")
    text = entry.get("text")
    attempts = entry.get("attempts")
    retry_after = entry.get("retry_after")
    delivery_state = entry.get("delivery_state", "pending")
    if not isinstance(notification_id, str) or not re.fullmatch(r"[0-9a-f]{64}", notification_id):
        raise ValueError("Invalid Playerok notification ID")
    if not isinstance(chat_id, str) or _safe_id(chat_id) != chat_id:
        raise ValueError("Invalid Playerok notification recipient")
    if (
        not isinstance(attempts, int)
        or isinstance(attempts, bool)
        or attempts < 0
        or attempts > 2**31 - 1
        or not isinstance(retry_after, int)
        or isinstance(retry_after, bool)
        or retry_after < 0
        or not isinstance(delivery_state, str)
        or delivery_state not in {"pending", "sending", "manual_review"}
    ):
        raise ValueError("Invalid Playerok notification retry state")
    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text.encode("utf-16-le")) // 2 > MAX_PENDING_NOTIFICATION_TEXT
        or _URL_RE.search(text)
        or _SECRET_RE.search(text)
        or any(ord(char) < 32 and char not in "\n\r\t" for char in text)
    ):
        raise ValueError("Invalid or unsafe Playerok notification text")
    return {
        "notification_id": notification_id,
        "chat_id": chat_id,
        "text": text,
        "attempts": attempts,
        "retry_after": retry_after,
        "delivery_state": delivery_state,
    }


def enqueue_pending_notification(
    ledger: dict,
    *,
    notification_id: str,
    chat_id: str,
    text: str,
    max_pending: int = MAX_PENDING_NOTIFICATIONS,
) -> bool:
    """Append one redacted, idempotent administrator notification to the ledger."""
    if not isinstance(text, str):
        raise ValueError("Invalid Playerok notification text")
    safe_text = _URL_RE.sub("[URL скрыта]", text)
    safe_text = _SECRET_RE.sub("[секрет скрыт]", safe_text)
    entry = _sanitize_pending_notification({
        "notification_id": notification_id,
        "chat_id": chat_id,
        "text": safe_text,
        "attempts": 0,
        "retry_after": 0,
        "delivery_state": "pending",
    })
    pending = ledger.setdefault("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    if any(item["notification_id"] == entry["notification_id"] for item in safe_pending):
        return False
    if max_pending <= 0 or len(safe_pending) >= max_pending:
        raise ValueError("Playerok notification queue is full")
    pending.append(entry)
    return True


def peek_pending_notification(ledger: dict) -> dict | None:
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    if not pending:
        return None
    return _sanitize_pending_notification(pending[0])


def peek_due_pending_notification(ledger: dict, *, now: int) -> dict | None:
    """Return the first notification whose persisted retry time has arrived."""
    if not isinstance(now, int) or isinstance(now, bool) or now < 0:
        raise ValueError("Invalid Playerok notification clock")
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    for entry in pending:
        safe_entry = _sanitize_pending_notification(entry)
        if safe_entry["delivery_state"] == "pending" and safe_entry["retry_after"] <= now:
            return safe_entry
    return None


def peek_uncertain_pending_notification(ledger: dict) -> dict | None:
    """Return a notification interrupted after dispatch began and not safe to resend."""
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    for entry in pending:
        safe_entry = _sanitize_pending_notification(entry)
        if safe_entry["delivery_state"] == "sending":
            return safe_entry
    return None


def get_pending_notification(ledger: dict, notification_id: Any) -> dict | None:
    """Return one queued notification by stable ID, regardless of FIFO position."""
    if not isinstance(notification_id, str) or not re.fullmatch(r"[0-9a-f]{64}", notification_id):
        raise ValueError("Invalid Playerok notification ID")
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    for entry in pending:
        safe_entry = _sanitize_pending_notification(entry)
        if safe_entry["notification_id"] == notification_id:
            return safe_entry
    return None


def acknowledge_pending_notification(ledger: dict, notification_id: Any) -> bool:
    if not isinstance(notification_id, str) or not re.fullmatch(r"[0-9a-f]{64}", notification_id):
        raise ValueError("Invalid Playerok notification ID")
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    for index, item in enumerate(safe_pending):
        if item["notification_id"] == notification_id:
            del pending[index]
            if not pending:
                ledger.pop("pending_notifications", None)
            return True
    return False


def mark_pending_notification_sending(ledger: dict, notification_id: Any) -> bool:
    """Persist the external-send boundary before invoking Telegram."""
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    for index, item in enumerate(safe_pending):
        if item["notification_id"] == notification_id and item["delivery_state"] == "pending":
            item["delivery_state"] = "sending"
            pending[index] = item
            return True
    return False


def mark_pending_notification_manual_review(ledger: dict, notification_id: Any) -> bool:
    """Quarantine an ambiguous send result instead of risking a duplicate message."""
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    for index, item in enumerate(safe_pending):
        if item["notification_id"] == notification_id and item["delivery_state"] == "sending":
            item["delivery_state"] = "manual_review"
            pending[index] = item
            return True
    return False


def defer_pending_notification(
    ledger: dict,
    notification_id: Any,
    *,
    retry_after: int,
) -> int | None:
    """Record one failed delivery and its durable retry time; return attempt count."""
    if (
        not isinstance(notification_id, str)
        or not re.fullmatch(r"[0-9a-f]{64}", notification_id)
        or not isinstance(retry_after, int)
        or isinstance(retry_after, bool)
        or retry_after <= 0
    ):
        raise ValueError("Invalid Playerok notification retry state")
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    for index, item in enumerate(safe_pending):
        if item["notification_id"] == notification_id:
            item["attempts"] += 1
            item["retry_after"] = retry_after
            item["delivery_state"] = "pending"
            pending[index] = item
            return item["attempts"]
    return None


def _sanitize_pending_event(entry: Any) -> dict:
    if not isinstance(entry, dict) or set(entry) != {"event_id", "event"}:
        raise ValueError("Invalid Playerok pending event record")
    event_id = entry.get("event_id")
    if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{64}", event_id):
        raise ValueError("Invalid Playerok pending event ID")
    event = _normalize_pending_event(entry.get("event"))
    if event != entry["event"] or _pending_event_id(event) != event_id:
        raise ValueError("Playerok pending event checksum mismatch")
    return {"event_id": event_id, "event": event}


def enqueue_pending_event(
    ledger: dict,
    event: dict,
    *,
    max_pending: int = MAX_PENDING_EVENTS,
) -> tuple[str, bool]:
    """Append one redacted, idempotent event to the ledger's durable inbox."""
    normalized = _normalize_pending_event(event)
    event_id = _pending_event_id(normalized)
    pending = ledger.setdefault("pending_events", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok pending event queue")
    safe_pending = [_sanitize_pending_event(entry) for entry in pending]
    if any(entry["event_id"] == event_id for entry in safe_pending):
        return event_id, False
    if max_pending <= 0 or len(safe_pending) >= max_pending:
        raise ValueError("Playerok pending event queue is full")
    pending.append({"event_id": event_id, "event": normalized})
    return event_id, True


def peek_pending_event(ledger: dict) -> dict | None:
    pending = ledger.get("pending_events", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok pending event queue")
    if not pending:
        return None
    return _sanitize_pending_event(pending[0])


def acknowledge_pending_event(ledger: dict, event_id: Any) -> bool:
    if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{64}", event_id):
        raise ValueError("Invalid Playerok pending event ID")
    pending = ledger.get("pending_events", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok pending event queue")
    safe_pending = [_sanitize_pending_event(entry) for entry in pending]
    for index, entry in enumerate(safe_pending):
        if entry["event_id"] == event_id:
            del pending[index]
            if not pending:
                ledger.pop("pending_events", None)
            return True
    return False


_ALLOWED_FULFILLMENT = {
    "awaiting_trade_url", "manual_review", "needs_review", "awaiting_payment",
    "sent", "confirmed", "rolled_back", "problem", "problem_resolved", "unknown",
}
_ALLOWED_RECORD_FIELDS = {
    "deal_id", "platform_status", "fulfillment_status", "item_id", "item_name",
    "chat_id", "sets", "trade_url_received", "created_at", "updated_at",
    "mapping_conflict", "trade_message_ids", "conflicting_chat_ids",
}


def _sanitize_record(record: Any, fallback_id: Any = None) -> dict | None:
    if not isinstance(record, dict):
        return None
    deal_id = _safe_id(record["deal_id"] if "deal_id" in record else fallback_id)
    if not deal_id:
        return None

    raw_platform_status = record.get("platform_status")
    platform_status = normalize_platform_status(raw_platform_status)
    if (
        raw_platform_status is not None
        and platform_status == "unknown"
        and (not isinstance(raw_platform_status, str) or raw_platform_status.strip().lower() != "unknown")
    ):
        raise ValueError("Invalid Playerok platform status")
    fulfillment_status = _safe_text(record.get("fulfillment_status"), 40)
    if fulfillment_status not in _ALLOWED_FULFILLMENT:
        if record.get("fulfillment_status") is not None:
            raise ValueError("Invalid Playerok fulfillment status")
        fulfillment_status = "unknown"

    sets = record.get("sets")
    if sets is not None and not (isinstance(sets, int) and not isinstance(sets, bool) and sets in (1, 5)):
        raise ValueError("Invalid Playerok set quantity")

    if "mapping_conflict" in record and not isinstance(record["mapping_conflict"], bool):
        raise ValueError("Invalid Playerok mapping conflict flag")
    if "trade_url_received" in record and not isinstance(record["trade_url_received"], bool):
        raise ValueError("Invalid Playerok trade URL flag")
    for field in ("item_id", "chat_id"):
        if record.get(field) is not None and not _safe_id(record[field]):
            raise ValueError("Invalid Playerok mapping ID")
    safe_record = {
        "deal_id": deal_id,
        "platform_status": platform_status,
        "fulfillment_status": fulfillment_status,
        "item_id": _safe_id(record.get("item_id")),
        "item_name": _safe_text(record.get("item_name")),
        "chat_id": _safe_id(record.get("chat_id")),
        "sets": sets,
        "trade_url_received": record.get("trade_url_received") is True,
        "created_at": _safe_timestamp(record.get("created_at")),
        "updated_at": _safe_timestamp(record.get("updated_at")),
    }
    if record.get("mapping_conflict") is True:
        safe_record["mapping_conflict"] = True
    if "trade_message_ids" in record:
        message_ids = record["trade_message_ids"]
        if isinstance(message_ids, list) and len(message_ids) > MAX_TRADE_MESSAGE_IDS_PER_DEAL:
            raise PlayerokHistoryCapacityError(
                "trade_message_ids", limit=MAX_TRADE_MESSAGE_IDS_PER_DEAL,
            )
        if (
            not isinstance(message_ids, list)
            or not message_ids
            or not safe_record["chat_id"]
            or not safe_record["trade_url_received"]
            or any(not isinstance(message_id, str) or _safe_id(message_id) != message_id for message_id in message_ids)
            or len(set(message_ids)) != len(message_ids)
        ):
            raise ValueError("Invalid Playerok trade message IDs")
        safe_record["trade_message_ids"] = message_ids[:]
    if "conflicting_chat_ids" in record:
        conflicting_chats = record["conflicting_chat_ids"]
        if isinstance(conflicting_chats, list) and len(conflicting_chats) > MAX_CONFLICTING_CHAT_IDS_PER_DEAL:
            raise PlayerokHistoryCapacityError(
                "conflicting_chat_ids", limit=MAX_CONFLICTING_CHAT_IDS_PER_DEAL,
            )
        if (
            not isinstance(conflicting_chats, list)
            or not conflicting_chats
            or record.get("mapping_conflict") is not True
            or any(not isinstance(chat_id, str) or _safe_id(chat_id) != chat_id for chat_id in conflicting_chats)
            or len(set(conflicting_chats)) != len(conflicting_chats)
        ):
            raise ValueError("Invalid Playerok chat conflict")
        safe_record["conflicting_chat_ids"] = conflicting_chats[:]
    return safe_record


def _sanitize_ledger(data: Any) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("orders"), dict):
        raise ValueError("Invalid Playerok order ledger structure")
    safe_orders = {}
    seen_messages = set()
    for key, value in data["orders"].items():
        safe_record = _sanitize_record(value, key)
        if not safe_record or _safe_id(key) != safe_record["deal_id"] or safe_record["deal_id"] in safe_orders:
            raise ValueError("Invalid or duplicate Playerok order record")
        for message_id in safe_record.get("trade_message_ids", []):
            message_key = (safe_record["chat_id"], message_id)
            if message_key in seen_messages:
                raise ValueError("Duplicate Playerok trade message ID")
            seen_messages.add(message_key)
        safe_orders[safe_record["deal_id"]] = safe_record
    safe_data = {"orders": safe_orders}
    if "unmatched_trade_messages" in data:
        unmatched = data["unmatched_trade_messages"]
        if isinstance(unmatched, list) and len(unmatched) > MAX_UNMATCHED_TRADE_MESSAGES:
            raise PlayerokHistoryCapacityError(
                "unmatched_trade_messages", limit=MAX_UNMATCHED_TRADE_MESSAGES,
            )
        if not isinstance(unmatched, list):
            raise ValueError("Invalid Playerok unmatched messages")
        for entry in unmatched:
            if (
                not isinstance(entry, dict)
                or set(entry) != {"chat_id", "message_id"}
                or not isinstance(entry["chat_id"], str)
                or _safe_id(entry["chat_id"]) != entry["chat_id"]
                or not isinstance(entry["message_id"], str)
                or _safe_id(entry["message_id"]) != entry["message_id"]
            ):
                raise ValueError("Invalid Playerok unmatched message")
            message_key = (entry["chat_id"], entry["message_id"])
            if message_key in seen_messages:
                raise ValueError("Duplicate Playerok trade message ID")
            seen_messages.add(message_key)
        safe_data["unmatched_trade_messages"] = [dict(entry) for entry in unmatched]
    if "pending_events" in data:
        pending = data["pending_events"]
        if not isinstance(pending, list) or len(pending) > MAX_PENDING_EVENTS:
            raise ValueError("Invalid or oversized Playerok pending event queue")
        safe_pending = [_sanitize_pending_event(entry) for entry in pending]
        event_ids = [entry["event_id"] for entry in safe_pending]
        if len(set(event_ids)) != len(event_ids):
            raise ValueError("Duplicate Playerok pending event ID")
        safe_data["pending_events"] = safe_pending
    if "pending_notifications" in data:
        pending = data["pending_notifications"]
        if not isinstance(pending, list) or len(pending) > MAX_PENDING_NOTIFICATIONS:
            raise ValueError("Invalid or oversized Playerok notification queue")
        safe_pending = [_sanitize_pending_notification(entry) for entry in pending]
        notification_ids = [entry["notification_id"] for entry in safe_pending]
        if len(set(notification_ids)) != len(notification_ids):
            raise ValueError("Duplicate Playerok notification ID")
        safe_data["pending_notifications"] = safe_pending
    return safe_data


def load_orders(path: str | os.PathLike[str] = "playerok_orders.json") -> dict:
    """Load a local ledger without discarding unknown stored fields."""
    target = Path(path)
    if not target.exists():
        return {"orders": {}}
    with _LOCK:
        with target.open("r", encoding="utf-8") as handle:
            data = json.load(handle, object_pairs_hook=_unique_json_object)
        if isinstance(data, dict):
            if set(data) - {"orders", "unmatched_trade_messages", "pending_events", "pending_notifications"}:
                raise ValueError("Unknown Playerok ledger fields")
            orders = data.get("orders")
            if isinstance(orders, dict):
                for record in orders.values():
                    if isinstance(record, dict) and set(record) - _ALLOWED_RECORD_FIELDS:
                        raise ValueError("Unknown Playerok order fields")
                    if not isinstance(record, dict):
                        continue
                    name = record.get("item_name")
                    if name is not None and (
                        not isinstance(name, str) or _URL_RE.search(name) or _SECRET_RE.search(name)
                    ):
                        raise ValueError("Invalid Playerok stored item name")
                    for field in ("created_at", "updated_at"):
                        if record.get(field) is not None and _safe_timestamp(record[field]) is None:
                            raise ValueError("Invalid Playerok stored timestamp")
        safe_data = _sanitize_ledger(data)
        if safe_data != data:
            # Normalize supported legacy fields and fill missing optional fields.
            save_orders(safe_data, target)
        return safe_data


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in Playerok ledger")
        result[key] = value
    return result


def save_orders(data: dict, path: str | os.PathLike[str] = "playerok_orders.json") -> None:
    """Atomically persist a strict allow-list of metadata; drop URLs/tokens."""
    safe_data = _sanitize_ledger(data)
    target = Path(path)
    parent = target.parent if str(target.parent) else Path(".")
    parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(safe_data, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            for attempt in range(5):
                try:
                    os.replace(temp_name, target)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.01 * (2 ** attempt))
        finally:
            if os.path.exists(temp_name):
                os.remove(temp_name)
