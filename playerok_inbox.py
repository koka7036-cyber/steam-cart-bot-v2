"""Durable, at-least-once dispatch for normalized Playerok events."""
from __future__ import annotations

import os
from typing import Any, Callable

from playerok_orders import (
    acknowledge_pending_event,
    enqueue_pending_event,
    load_orders,
    peek_pending_event,
    save_orders,
)


def _drain_locked(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    handler: Callable[[dict], Any],
) -> bool:
    """Drain while inbox_lock is held; keep the order lock around file access only."""
    while True:
        with order_lock:
            ledger = load_orders(path)
            pending = peek_pending_event(ledger)
        if pending is None:
            return True

        try:
            result = handler(dict(pending["event"]))
        except Exception:
            return False
        if result is False:
            return False

        with order_lock:
            ledger = load_orders(path)
            # Acknowledging only the head prevents a concurrent or stale worker
            # from deleting another event after a restart.
            current = peek_pending_event(ledger)
            if current is None or current["event_id"] != pending["event_id"]:
                return False
            if not acknowledge_pending_event(ledger, pending["event_id"]):
                return False
            save_orders(ledger, path)


def drain_pending(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    inbox_lock: Any,
    handler: Callable[[dict], Any],
) -> bool:
    """Replay all durably queued events, returning False when recovery must retry."""
    try:
        with inbox_lock:
            return _drain_locked(path, order_lock=order_lock, handler=handler)
    except Exception:
        return False


def enqueue_and_drain(
    event: dict,
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    inbox_lock: Any,
    handler: Callable[[dict], Any],
) -> bool:
    """Persist an event before dispatch; failed dispatch leaves it for replay."""
    try:
        with inbox_lock:
            with order_lock:
                ledger = load_orders(path)
                enqueue_pending_event(ledger, event)
                save_orders(ledger, path)
            return _drain_locked(path, order_lock=order_lock, handler=handler)
    except Exception:
        return False
