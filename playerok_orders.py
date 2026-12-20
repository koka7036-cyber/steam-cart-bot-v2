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
REVIEW_FULFILLMENT_STATUSES = {"manual_review", "needs_review"}
_URL_RE = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
_SECRET_RE = re.compile(r"\b(?:token|access_token|session|cookie|jwt)\s*[=:]\s*[^\s&<>]+", re.IGNORECASE)
_LOCK = RLock()
_MAX_PENDING_EVENTS = 500
_MAX_PENDING_NOTIFICATIONS = 1000
_MAX_PENDING_NOTIFICATION_TEXT = 3500
_ACKNOWLEDGED_NOTIFICATION_IDS_FIELD = "acknowledged_notification_ids"
_ALLOWED_EVENT_TYPES = {
    "ITEM_PAID", "NEW_DEAL", "NEW_MESSAGE", "ITEM_SENT", "DEAL_CONFIRMED",
    "DEAL_CONFIRMED_AUTOMATICALLY", "DEAL_ROLLED_BACK", "DEAL_HAS_PROBLEM",
    "DEAL_PROBLEM_RESOLVED", "DEAL_STATUS_CHANGED", "INITIAL_SYNC",
}
_ALLOWED_EVENT_STATUSES = {
    "unknown", "paid", "pending", "sent", "confirmed", "rolled_back",
    "problem", "problem_resolved",
}


def event_spool_path_for_ledger(ledger_path: str | os.PathLike[str]) -> Path:
    """Keep the event spool beside the ledger but in a downgrade-safe sidecar."""
    ledger = Path(ledger_path)
    return ledger.with_name(f"{ledger.stem}.pending-events.json")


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
    if value is None:
        return None
    raw = str(value).strip()
    # Identifiers should never contain URLs, cookie strings or credential fields.
    if len(raw) > 128 or _URL_RE.search(raw) or _SECRET_RE.search(raw):
        return None
    text = _safe_text(raw, 128)
    return text if text and text.lower() not in {"none", "null"} else None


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
    if safe_chat_id and not record.get("chat_id"):
        record["chat_id"] = safe_chat_id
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
    if normalized_status != "unknown" and normalized_status != current_status:
        # Do not let late/replayed events move a completed deal backward.
        should_update = (
            not terminal
            and (
                normalized_status in {"confirmed", "rolled_back", "problem", "problem_resolved"}
                or (current_status == "unknown" and normalized_status in {"paid", "pending"})
                or (current_status == "pending" and normalized_status == "paid")
                or (current_status in {"unknown", "pending", "paid"} and normalized_status in {"sent", "confirmed"})
                or (current_status == "paid" and normalized_status == "pending")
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
        # The mapping is now resolved; continue with manual review if the link
        # has already arrived, otherwise wait for the required buyer input.
        new_fulfillment = "manual_review" if record.get("trade_url_received") else (
            "awaiting_trade_url" if record.get("platform_status") in {"paid", "pending"} else record.get("fulfillment_status")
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
        and _safe_id(record.get("chat_id")) == safe_chat_id
        and record.get("fulfillment_status") in ACTIVE_INPUT_STATUSES
        and normalize_platform_status(record.get("platform_status")) not in CLOSED_FOR_INPUT_STATUSES
    ]


def active_orders_for_chat(orders: dict, chat_id: Any) -> list[dict]:
    return [
        record for record in _input_candidates_for_chat(orders, chat_id)
        if not record.get("mapping_conflict")
        and normalize_platform_status(record.get("platform_status")) in {"paid", "pending"}
    ]


def mark_trade_url_received(orders: dict, *, chat_id: Any) -> tuple[dict | None, str]:
    """Record only the fact a trade link arrived, never the link itself."""
    candidates = _input_candidates_for_chat(orders, chat_id)
    if len(candidates) > 1:
        return None, "ambiguous"
    matches = active_orders_for_chat(orders, chat_id)
    if not matches:
        return None, "unmatched"
    record = matches[0]
    now = int(time.time())
    changed = not bool(record.get("trade_url_received"))
    record["trade_url_received"] = True
    if record.get("mapping_conflict"):
        # A buyer message must never clear a listing/quantity conflict.
        record["fulfillment_status"] = "needs_review"
    elif record.get("fulfillment_status") not in {"confirmed", "rolled_back", "problem", "sent"}:
        record["fulfillment_status"] = "needs_review" if record.get("sets") not in {1, 5} else "manual_review"
    if changed:
        record["updated_at"] = now
    return record, "recorded" if changed else "duplicate"


def summarize_orders(orders: dict) -> dict[str, int]:
    records = [record for record in orders.values() if isinstance(record, dict)]
    fulfillment = [str(record.get("fulfillment_status") or "unknown") for record in records]
    platform_status = [normalize_platform_status(record.get("platform_status")) for record in records]
    return {
        "total": len(records),
        "paid": sum(
            1 for record, status in zip(records, platform_status)
            if status in {"paid", "pending"}
            and record.get("fulfillment_status") not in REVIEW_FULFILLMENT_STATUSES
        ),
        "sent": sum(1 for status in platform_status if status == "sent"),
        "confirmed": sum(1 for status in platform_status if status == "confirmed"),
        "rolled_back": sum(1 for status in platform_status if status == "rolled_back"),
        "problem": sum(1 for status in platform_status if status == "problem"),
        "needs_review": sum(1 for status in fulfillment if status in REVIEW_FULFILLMENT_STATUSES),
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


_ALLOWED_FULFILLMENT = {
    "awaiting_trade_url", "manual_review", "needs_review", "awaiting_payment",
    "sent", "confirmed", "rolled_back", "problem", "problem_resolved",
}


def _sanitize_record(record: Any, fallback_id: Any = None) -> dict | None:
    if not isinstance(record, dict):
        return None
    deal_id = _safe_id(record.get("deal_id") or fallback_id)
    if not deal_id:
        return None

    platform_status = normalize_platform_status(record.get("platform_status"))
    fulfillment_status = _safe_text(record.get("fulfillment_status"), 40)
    if fulfillment_status not in _ALLOWED_FULFILLMENT:
        fulfillment_status = "unknown"

    sets = record.get("sets")
    if not (isinstance(sets, int) and not isinstance(sets, bool) and sets in (1, 5)):
        sets = None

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
        "core_snapshot_sync_pending": record.get("core_snapshot_sync_pending") is True,
    }
    if record.get("mapping_conflict") is True:
        safe_record["mapping_conflict"] = True
    return safe_record


def _sanitize_pending_event(event: Any) -> dict | None:
    if not isinstance(event, dict) or event.get("event_type") not in _ALLOWED_EVENT_TYPES:
        return None
    deal_id = _safe_id(event.get("deal_id"))
    if not deal_id and event.get("event_type") != "NEW_MESSAGE":
        return None
    status = normalize_platform_status(event.get("status"))
    if status not in _ALLOWED_EVENT_STATUSES:
        return None
    sets = event.get("sets")
    if sets is not None and not (isinstance(sets, int) and not isinstance(sets, bool) and sets in (1, 5)):
        return None
    has_trade_url = event.get("has_trade_url")
    seen_at = event.get("seen_at")
    if not isinstance(has_trade_url, bool) or not isinstance(seen_at, int) or isinstance(seen_at, bool) or seen_at <= 0:
        return None
    message_id_digest = event.get("message_id_digest")
    if message_id_digest is not None and (
        not isinstance(message_id_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", message_id_digest)
    ):
        return None

    safe_event = {
        "event_type": event["event_type"],
        "deal_id": deal_id,
        "status": status,
        "item_id": _safe_id(event.get("item_id")),
        "item_name": _safe_text(event.get("item_name")),
        "chat_id": _safe_id(event.get("chat_id")),
        "sets": sets,
        "has_trade_url": has_trade_url,
        "seen_at": seen_at,
    }
    if message_id_digest is not None:
        safe_event["message_id_digest"] = message_id_digest
    for flag in ("is_initial_sync", "is_recovery_sync"):
        if flag in event:
            if not isinstance(event[flag], bool):
                return None
            safe_event[flag] = event[flag]
    return safe_event


def _pending_event_key(event: dict) -> str:
    identity = {key: value for key, value in event.items() if key != "seen_at"}
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def queue_pending_event(event: dict, path: str | os.PathLike[str] = "playerok_orders.json") -> str:
    """Durably queue a redacted Playerok event before applying it to the ledger."""
    safe_event = _sanitize_pending_event(event)
    if safe_event is None:
        raise ValueError("Invalid pending Playerok event")
    event_id = _pending_event_key(safe_event)
    with _LOCK:
        ledger = load_orders(path, migrate=False)
        pending = ledger.setdefault("pending_events", {})
        if event_id not in pending and len(pending) >= _MAX_PENDING_EVENTS:
            raise ValueError("Playerok event spool is full")
        if event_id not in pending:
            pending[event_id] = {"queued_at_ns": time.time_ns(), "event": safe_event}
            save_orders(ledger, path)
    return event_id


def list_pending_events(
    path: str | os.PathLike[str] = "playerok_orders.json",
) -> list[tuple[str, dict]]:
    """Return pending normalized events in durable arrival order."""
    with _LOCK:
        pending = load_orders(path, migrate=False).get("pending_events", {})
    return [
        (event_id, dict(entry["event"]))
        for event_id, entry in sorted(pending.items(), key=lambda item: (item[1]["queued_at_ns"], item[0]))
    ]


def acknowledge_pending_event(
    event_id: str, path: str | os.PathLike[str] = "playerok_orders.json",
) -> bool:
    """Remove a queued event only after the normal handler confirms persistence."""
    if not isinstance(event_id, str) or len(event_id) != 64 or any(char not in "0123456789abcdef" for char in event_id):
        return False
    with _LOCK:
        ledger = load_orders(path, migrate=False)
        pending = ledger.get("pending_events", {})
        if event_id not in pending:
            return False
        del pending[event_id]
        if not pending:
            ledger.pop("pending_events", None)
        save_orders(ledger, path)
    return True


def playerok_notification_id(event: Any, kind: str) -> str:
    """Build a stable idempotency key without message text, URLs, or credentials."""
    if not isinstance(event, dict) or not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", str(kind)):
        raise ValueError("Invalid Playerok notification identity")
    sets = event.get("sets")
    if isinstance(sets, bool) or sets not in (None, 1, 5):
        sets = None
    identity = {
        "kind": kind,
        "event_type": str(event.get("event_type") or "UNKNOWN").upper()[:64],
        "deal_id": _safe_id(event.get("deal_id")),
        "status": normalize_platform_status(event.get("status")),
        "item_id": _safe_id(event.get("item_id")),
        "chat_id": _safe_id(event.get("chat_id")),
        "sets": sets,
    }
    # Prefer the source message digest for stable replay identity. Older SDK
    # events without an ID retain the timestamp fallback for separate messages.
    if kind.startswith("trade_url_"):
        message_id_digest = event.get("message_id_digest")
        if isinstance(message_id_digest, str) and re.fullmatch(r"[0-9a-f]{64}", message_id_digest):
            identity["message_id_digest"] = message_id_digest
        else:
            seen_at = event.get("seen_at")
            if isinstance(seen_at, int) and not isinstance(seen_at, bool) and seen_at > 0:
                identity["seen_at"] = seen_at
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sanitize_pending_notification(entry: Any) -> dict:
    required = {"notification_id", "chat_id", "text", "delivery_state"}
    if not isinstance(entry, dict) or set(entry) != required:
        raise ValueError("Invalid Playerok pending notification record")
    notification_id = entry.get("notification_id")
    chat_id = entry.get("chat_id")
    text = entry.get("text")
    state = entry.get("delivery_state")
    if not isinstance(notification_id, str) or not re.fullmatch(r"[0-9a-f]{64}", notification_id):
        raise ValueError("Invalid Playerok notification ID")
    if not isinstance(chat_id, str) or _safe_id(chat_id) != chat_id:
        raise ValueError("Invalid Playerok notification recipient")
    if not isinstance(state, str) or state not in {"pending", "sending", "manual_review"}:
        raise ValueError("Invalid Playerok notification state")
    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text.encode("utf-16-le")) // 2 > _MAX_PENDING_NOTIFICATION_TEXT
        or _URL_RE.search(text)
        or _SECRET_RE.search(text)
        or any(ord(char) < 32 and char not in "\n\r\t" for char in text)
    ):
        raise ValueError("Invalid or unsafe Playerok notification text")
    return {
        "notification_id": notification_id,
        "chat_id": chat_id,
        "text": text,
        "delivery_state": state,
    }


def enqueue_pending_notification(
    ledger: dict,
    *,
    notification_id: str,
    chat_id: str,
    text: str,
) -> bool:
    """Persist one redacted, idempotent administrator notification in the ledger."""
    if not isinstance(text, str):
        raise ValueError("Invalid Playerok notification text")
    safe_text = _URL_RE.sub("[URL скрыта]", text)
    safe_text = _SECRET_RE.sub("[секрет скрыт]", safe_text)
    entry = _sanitize_pending_notification({
        "notification_id": notification_id,
        "chat_id": chat_id,
        "text": safe_text,
        "delivery_state": "pending",
    })
    acknowledged_ids = _sanitize_acknowledged_notification_ids(
        ledger.get(_ACKNOWLEDGED_NOTIFICATION_IDS_FIELD, [])
    )
    if entry["notification_id"] in acknowledged_ids:
        return False
    pending = ledger.setdefault("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    if any(item["notification_id"] == entry["notification_id"] for item in safe_pending):
        return False
    if len(safe_pending) >= _MAX_PENDING_NOTIFICATIONS:
        raise ValueError("Playerok notification queue is full")
    pending.append(entry)
    return True


def get_pending_notification(ledger: dict, notification_id: str) -> dict | None:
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


def list_pending_notifications(ledger: dict, *, delivery_state: str | None = None) -> list[dict]:
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    safe_pending = [_sanitize_pending_notification(item) for item in pending]
    if delivery_state is not None:
        if delivery_state not in {"pending", "sending", "manual_review"}:
            raise ValueError("Invalid Playerok notification state")
        safe_pending = [item for item in safe_pending if item["delivery_state"] == delivery_state]
    return safe_pending


def set_pending_notification_state(ledger: dict, notification_id: str, state: str) -> bool:
    if state not in {"sending", "manual_review"}:
        raise ValueError("Invalid Playerok notification state transition")
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    for index, entry in enumerate(pending):
        safe_entry = _sanitize_pending_notification(entry)
        if safe_entry["notification_id"] == notification_id and safe_entry["delivery_state"] == "pending":
            safe_entry["delivery_state"] = state
            pending[index] = safe_entry
            return True
        if safe_entry["notification_id"] == notification_id and state == "manual_review" and safe_entry["delivery_state"] == "sending":
            safe_entry["delivery_state"] = state
            pending[index] = safe_entry
            return True
    return False


def acknowledge_pending_notification(ledger: dict, notification_id: str) -> bool:
    pending = ledger.get("pending_notifications", [])
    if not isinstance(pending, list):
        raise ValueError("Invalid Playerok notification queue")
    for index, entry in enumerate(pending):
        safe_entry = _sanitize_pending_notification(entry)
        if safe_entry["notification_id"] == notification_id:
            if safe_entry["delivery_state"] != "sending":
                return False
            acknowledged_ids = _sanitize_acknowledged_notification_ids(
                ledger.get(_ACKNOWLEDGED_NOTIFICATION_IDS_FIELD, [])
            )
            # Retain only the hashed identity so a replay after ACK cannot
            # recreate the delivered notification or its private text.
            if notification_id not in acknowledged_ids:
                acknowledged_ids.append(notification_id)
            ledger[_ACKNOWLEDGED_NOTIFICATION_IDS_FIELD] = acknowledged_ids
            del pending[index]
            if not pending:
                ledger.pop("pending_notifications", None)
            return True
    return False


def _sanitize_acknowledged_notification_ids(data: Any) -> list[str]:
    if not isinstance(data, list):
        raise ValueError("Invalid Playerok acknowledged notification history")
    safe_ids = []
    seen = set()
    for notification_id in data:
        if (
            not isinstance(notification_id, str)
            or not re.fullmatch(r"[0-9a-f]{64}", notification_id)
            or notification_id in seen
        ):
            raise ValueError("Invalid Playerok acknowledged notification ID")
        seen.add(notification_id)
        safe_ids.append(notification_id)
    return safe_ids


def _sanitize_ledger(data: Any) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("orders"), dict):
        raise ValueError("Invalid Playerok order ledger structure")
    safe_orders = {}
    for key, value in data["orders"].items():
        safe_record = _sanitize_record(value, key)
        if not safe_record or _safe_id(key) != safe_record["deal_id"] or safe_record["deal_id"] in safe_orders:
            raise ValueError("Invalid or duplicate Playerok order record")
        safe_orders[safe_record["deal_id"]] = safe_record
    result = {"orders": safe_orders}
    acknowledged_ids = []
    pending_notification_ids = set()
    if "pending_events" in data:
        pending = data["pending_events"]
        if not isinstance(pending, dict) or len(pending) > _MAX_PENDING_EVENTS:
            raise ValueError("Invalid Playerok event spool")
        safe_pending = {}
        for event_id, entry in pending.items():
            if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{64}", event_id):
                raise ValueError("Invalid Playerok event ID")
            if not isinstance(entry, dict):
                raise ValueError("Invalid Playerok event entry")
            queued_at_ns = entry.get("queued_at_ns")
            event = _sanitize_pending_event(entry.get("event"))
            if (
                not isinstance(queued_at_ns, int)
                or isinstance(queued_at_ns, bool)
                or queued_at_ns <= 0
                or event is None
                or _pending_event_key(event) != event_id
            ):
                raise ValueError("Invalid Playerok event entry")
            safe_pending[event_id] = {"queued_at_ns": queued_at_ns, "event": event}
        result["pending_events"] = safe_pending
    if "pending_notifications" in data:
        pending_notifications = data["pending_notifications"]
        if not isinstance(pending_notifications, list) or len(pending_notifications) > _MAX_PENDING_NOTIFICATIONS:
            raise ValueError("Invalid Playerok notification queue")
        safe_notifications = [_sanitize_pending_notification(item) for item in pending_notifications]
        notification_ids = [item["notification_id"] for item in safe_notifications]
        if len(set(notification_ids)) != len(notification_ids):
            raise ValueError("Duplicate Playerok notification ID")
        pending_notification_ids = set(notification_ids)
        result["pending_notifications"] = safe_notifications
    if _ACKNOWLEDGED_NOTIFICATION_IDS_FIELD in data:
        acknowledged_ids = _sanitize_acknowledged_notification_ids(
            data[_ACKNOWLEDGED_NOTIFICATION_IDS_FIELD]
        )
        if pending_notification_ids & set(acknowledged_ids):
            raise ValueError("Duplicate Playerok notification ID")
        result[_ACKNOWLEDGED_NOTIFICATION_IDS_FIELD] = acknowledged_ids
    return result


def normalize_orders_for_reading(data: Any) -> dict:
    """Return the validated allow-listed order metadata without writing it."""
    return _sanitize_ledger(data)


def load_orders(path: str | os.PathLike[str] = "playerok_orders.json", *, migrate: bool = True) -> dict:
    """Load a local ledger and discard unknown/sensitive fields from old records."""
    target = Path(path)
    if not target.exists():
        return {"orders": {}}
    with _LOCK:
        with target.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        safe_data = _sanitize_ledger(data)
        if migrate and safe_data != data:
            # Migrate existing local records once, removing any unapproved keys
            # rather than merely hiding them from the in-memory representation.
            save_orders(safe_data, target)
        return safe_data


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
            os.replace(temp_name, target)
        finally:
            if os.path.exists(temp_name):
                os.remove(temp_name)
