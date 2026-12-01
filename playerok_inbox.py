"""Durable, at-least-once dispatch for normalized Playerok events."""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Callable

from playerok_orders import (
    acknowledge_pending_notification,
    acknowledge_pending_event,
    enqueue_pending_event,
    defer_pending_notification,
    get_pending_notification,
    load_orders,
    peek_due_pending_notification,
    peek_pending_event,
    save_orders,
)


MAX_NOTIFICATIONS_PER_PASS = 10
NOTIFICATION_RETRY_BASE_SECONDS = 5
NOTIFICATION_RETRY_MAX_SECONDS = 300


def _notification_retry_delay(attempts: int) -> int:
    exponent = min(max(0, attempts - 1), 6)
    return min(NOTIFICATION_RETRY_MAX_SECONDS, NOTIFICATION_RETRY_BASE_SECONDS * (2 ** exponent))


def _drain_locked(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    handler: Callable[[dict], Any],
    notification_handler: Callable[[dict], Any] | None = None,
) -> bool:
    """Drain while inbox_lock is held; keep the order lock around file access only."""
    while True:
        with order_lock:
            ledger = load_orders(path)
            pending = peek_pending_event(ledger)
        if pending is None:
            break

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

    notifications_processed = 0
    while True:
        with order_lock:
            ledger = load_orders(path)
            pending = peek_due_pending_notification(ledger, now=int(time.time()))
        if pending is None:
            return True
        if notification_handler is None:
            return False
        if notifications_processed >= MAX_NOTIFICATIONS_PER_PASS:
            logging.info(
                "Очередь уведомлений Playerok превышает лимит обработки за проход; остаток сохранён"
            )
            return True

        try:
            result = notification_handler(dict(pending))
        except Exception as exc:
            result = False
            delivery_error = type(exc).__name__
        else:
            delivery_error = "NotDelivered"
        if result is False:
            attempts = pending["attempts"] + 1
            delay = _notification_retry_delay(attempts)
            with order_lock:
                ledger = load_orders(path)
                current = get_pending_notification(ledger, pending["notification_id"])
                if current is None or current["notification_id"] != pending["notification_id"]:
                    return False
                if defer_pending_notification(
                    ledger,
                    pending["notification_id"],
                    retry_after=int(time.time()) + delay,
                ) is None:
                    return False
                save_orders(ledger, path)
            logging.warning(
                "Не удалось отправить уведомление Playerok (%s); повтор через %d сек.",
                delivery_error,
                delay,
            )
            notifications_processed += 1
            continue

        with order_lock:
            ledger = load_orders(path)
            current = get_pending_notification(ledger, pending["notification_id"])
            if current is None or current["notification_id"] != pending["notification_id"]:
                return False
            if not acknowledge_pending_notification(ledger, pending["notification_id"]):
                return False
            save_orders(ledger, path)
        notifications_processed += 1


def drain_pending(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    inbox_lock: Any,
    handler: Callable[[dict], Any],
    notification_handler: Callable[[dict], Any] | None = None,
) -> bool:
    """Replay all durably queued events, returning False when recovery must retry."""
    try:
        with inbox_lock:
            return _drain_locked(
                path,
                order_lock=order_lock,
                handler=handler,
                notification_handler=notification_handler,
            )
    except Exception:
        return False


def enqueue_and_drain(
    event: dict,
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    inbox_lock: Any,
    handler: Callable[[dict], Any],
    notification_handler: Callable[[dict], Any] | None = None,
) -> bool:
    """Persist an event before dispatch; failed dispatch leaves it for replay."""
    try:
        with inbox_lock:
            with order_lock:
                ledger = load_orders(path)
                enqueue_pending_event(ledger, event)
                save_orders(ledger, path)
            return _drain_locked(
                path,
                order_lock=order_lock,
                handler=handler,
                notification_handler=notification_handler,
            )
    except Exception:
        return False
