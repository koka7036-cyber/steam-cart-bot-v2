"""Fail-closed state transitions for one Steam delivery attempt."""
from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterable
from typing import Any


_BLOCKED_STATES = {
    "sending",
    "delivery_uncertain",
    "delivery_failed_review",
    "delivery_failed_assets_released",
    "uncertain",
    "offer_sent",
    "offer_pending_confirmation",
    "created_unconfirmed",
    "sent",
    "completed",
    "confirmed",
    "refund_review",
    "identity_review",
}


def _read_record_field(record: dict, field: str) -> Any:
    value: Any = record
    for part in field.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _remove_record_field(record: dict, field: str) -> None:
    parts = field.split(".")
    parent: Any = record
    for part in parts[:-1]:
        if not isinstance(parent, dict):
            return
        parent = parent.get(part)
    if isinstance(parent, dict):
        parent.pop(parts[-1], None)


def begin_delivery_attempt(
    record: dict,
    *,
    state_field: str,
    allowed_states: Iterable[str],
    recipient_field: str,
    recipient_id: str,
    asset_ids_field: str,
    attempt_id_field: str = "delivery_attempt_id",
    buyer_field: str | None = None,
    buyer_id: str | None = None,
    attempt_count_field: str = "delivery_attempts",
) -> str | None:
    """Claim a pre-send record once, binding it to one buyer, recipient and asset set."""
    if not isinstance(record, dict):
        return None
    recipient = str(recipient_id or "").strip()
    assets = _read_record_field(record, asset_ids_field)
    if (
        not recipient
        or not isinstance(assets, list)
        or not assets
        or any(not str(asset).isdigit() for asset in assets)
        or len({str(asset) for asset in assets}) != len(assets)
    ):
        return None

    state = record.get(state_field)
    if state in _BLOCKED_STATES or state not in set(allowed_states):
        return None
    existing_recipient = record.get(recipient_field)
    if existing_recipient is not None and str(existing_recipient) != recipient:
        return None
    if buyer_field is not None:
        buyer = str(buyer_id or "").strip()
        if not buyer:
            return None
        existing_buyer = record.get(buyer_field)
        if existing_buyer is not None and str(existing_buyer) != buyer:
            return None
        record[buyer_field] = buyer

    now = int(time.time())
    attempt_id = uuid.uuid4().hex
    record[recipient_field] = recipient
    record[state_field] = "sending"
    record[attempt_id_field] = attempt_id
    record["delivery_attempt_started_at"] = now
    record[attempt_count_field] = int(record.get(attempt_count_field, 0) or 0) + 1
    record["updated_at"] = now
    return attempt_id


def complete_delivery_attempt(
    record: dict,
    *,
    state_field: str,
    attempt_id: str,
    outcome: str,
    offer_id: Any,
    sent_state: str,
    uncertain_state: str,
    failed_state: str,
    created_unconfirmed_state: str,
    attempt_id_field: str = "delivery_attempt_id",
    offer_id_field: str = "steam_trade_offer_id",
    asset_ids_field: str,
    release_assets_on_failure: bool = False,
    preserve_state_if: Callable[[dict], bool] | None = None,
) -> str:
    """Persist a confirmed, definite-failure, or uncertain result without retrying."""
    if (
        not isinstance(record, dict)
        or record.get(attempt_id_field) != attempt_id
    ):
        return "stale"

    previous_state = record.get(state_field)
    preserve_previous_state = (
        preserve_state_if is not None and preserve_state_if(record)
    )
    # Only an attempt still in flight may write its result. A manual reconciliation
    # or another operation that already moved the record must not be overwritten.
    # Records kept by preserve_state_if (refund/identity review) still receive the
    # offer id so a real Steam offer is never detached from its order.
    if previous_state != "sending" and not preserve_previous_state:
        return "stale"
    now = int(time.time())
    if outcome in {"sent", "created_unconfirmed"} and (
        offer_id is None or not str(offer_id).isdigit()
    ):
        outcome = "unknown"
    if outcome == "failed" and offer_id is not None:
        outcome = "unknown"

    record["delivery_outcome"] = outcome
    if outcome == "sent":
        next_state = sent_state
    elif outcome == "created_unconfirmed":
        next_state = created_unconfirmed_state
    elif outcome == "failed":
        next_state = failed_state
        if release_assets_on_failure:
            _remove_record_field(record, asset_ids_field)
    else:
        next_state = uncertain_state

    record[state_field] = next_state
    record["updated_at"] = now
    record["delivery_attempt_finished_at"] = now
    if offer_id is not None and str(offer_id).isdigit():
        record[offer_id_field] = str(offer_id)
    if preserve_previous_state:
        record[state_field] = str(previous_state or next_state)
    return next_state


def recover_interrupted_delivery(
    record: dict,
    *,
    state_field: str,
    uncertain_state: str,
) -> bool:
    """Turn a process-interrupted send into a blocked state while retaining assets."""
    if not isinstance(record, dict) or record.get(state_field) != "sending":
        return False
    record[state_field] = uncertain_state
    record["updated_at"] = int(time.time())
    record["delivery_recovered_at"] = int(time.time())
    record.setdefault("notes", []).append(
        "Процесс перезапустился во время отправки; автоматический повтор запрещён до ручной сверки."
    )
    return True
