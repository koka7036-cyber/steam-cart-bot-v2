"""Durable, at-least-once dispatch for normalized Playerok events."""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Callable

from shared_storage_lock import SharedDataLockError
from playerok_orders import (
    acknowledge_pending_notification,
    acknowledge_pending_event,
    enqueue_pending_event,
    defer_pending_notification,
    get_pending_notification,
    load_orders,
    mark_pending_notification_manual_review,
    mark_pending_notification_sending,
    peek_due_pending_notification,
    peek_pending_event,
    peek_uncertain_pending_notification,
    save_orders,
)


MAX_NOTIFICATIONS_PER_PASS = 10
NOTIFICATION_RETRY_BASE_SECONDS = 5
NOTIFICATION_RETRY_MAX_SECONDS = 300


def _notification_retry_delay(attempts: int) -> int:
    exponent = min(max(0, attempts - 1), 6)
    return min(NOTIFICATION_RETRY_MAX_SECONDS, NOTIFICATION_RETRY_BASE_SECONDS * (2 ** exponent))


def _drain_events_locked(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    handler: Callable[[dict], Any],
) -> bool:
    """Drain the event inbox while inbox_lock is held."""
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
        if result is not None and result is not True:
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

    return True


def _drain_notifications_locked(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    notification_handler: Callable[[dict], Any] | None,
) -> bool:
    """Drain notifications while the independent notification lock is held."""
    notifications_processed = 0
    while True:
        with order_lock:
            ledger = load_orders(path)
            uncertain = peek_uncertain_pending_notification(ledger)
            if uncertain is not None:
                mark_pending_notification_manual_review(
                    ledger, uncertain["notification_id"],
                )
                save_orders(ledger, path)
                pending = None
            else:
                pending = peek_due_pending_notification(ledger, now=int(time.time()))
        if uncertain is not None:
            logging.error(
                "Исход отправки уведомления Playerok не подтверждён; повтор запрещён, требуется ручная сверка (%s)",
                uncertain["notification_id"][:12],
            )
            notifications_processed += 1
            continue
        if pending is None:
            return True
        if notification_handler is None:
            return False
        if notifications_processed >= MAX_NOTIFICATIONS_PER_PASS:
            logging.info(
                "Очередь уведомлений Playerok превышает лимит обработки за проход; остаток сохранён"
            )
            return True

        with order_lock:
            ledger = load_orders(path)
            current = get_pending_notification(ledger, pending["notification_id"])
            if current is None or current["delivery_state"] != "pending":
                return False
            if not mark_pending_notification_sending(ledger, pending["notification_id"]):
                return False
            save_orders(ledger, path)

        try:
            result = notification_handler(dict(pending))
        except Exception as exc:
            with order_lock:
                ledger = load_orders(path)
                current = get_pending_notification(ledger, pending["notification_id"])
                if current is None or current["delivery_state"] != "sending":
                    return False
                if not mark_pending_notification_manual_review(
                    ledger, pending["notification_id"],
                ):
                    return False
                save_orders(ledger, path)
            logging.error(
                "Исход отправки уведомления Playerok не подтверждён (%s); повтор запрещён, требуется ручная сверка (%s)",
                type(exc).__name__, pending["notification_id"][:12],
            )
            notifications_processed += 1
            continue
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

        if result is not None and result is not True:
            with order_lock:
                ledger = load_orders(path)
                current = get_pending_notification(ledger, pending["notification_id"])
                if current is None or current["delivery_state"] != "sending":
                    return False
                if not mark_pending_notification_manual_review(
                    ledger, pending["notification_id"],
                ):
                    return False
                save_orders(ledger, path)
            logging.error(
                "Результат отправки уведомления Playerok не подтверждён; повтор запрещён, требуется ручная сверка (%s)",
                pending["notification_id"][:12],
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


def _drain_notifications(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    notification_lock: Any,
    notification_handler: Callable[[dict], Any] | None,
) -> bool:
    with order_lock:
        ledger = load_orders(path)
        pending = peek_due_pending_notification(ledger, now=int(time.time()))
        uncertain = peek_uncertain_pending_notification(ledger)
    if pending is None and uncertain is None:
        return True
    if pending is not None and notification_handler is None:
        return False
    try:
        with notification_lock:
            return _drain_notifications_locked(
                path,
                order_lock=order_lock,
                notification_handler=notification_handler,
            )
    except SharedDataLockError:
        # Another sender may own the lock or the lock may be unavailable. The
        # durable outbox remains intact; event ingestion must not wait for it.
        logging.info(
            "Не удалось занять блокировку отправки уведомлений Playerok; очередь сохранена для повторного прохода"
        )
        return True


def drain_pending(
    path: str | os.PathLike[str],
    *,
    order_lock: Any,
    inbox_lock: Any,
    notification_lock: Any | None = None,
    handler: Callable[[dict], Any],
    notification_handler: Callable[[dict], Any] | None = None,
) -> bool:
    """Replay all durably queued events, returning False when recovery must retry."""
    if notification_lock is None:
        notification_lock = inbox_lock
    try:
        with inbox_lock:
            events_recovered = _drain_events_locked(
                path,
                order_lock=order_lock,
                handler=handler,
            )
        if not events_recovered:
            return False
        return _drain_notifications(
            path,
            order_lock=order_lock,
            notification_lock=notification_lock,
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
    notification_lock: Any | None = None,
    handler: Callable[[dict], Any],
    notification_handler: Callable[[dict], Any] | None = None,
) -> bool:
    """Persist an event before dispatch; failed dispatch leaves it for replay."""
    if notification_lock is None:
        notification_lock = inbox_lock
    try:
        with inbox_lock:
            with order_lock:
                ledger = load_orders(path)
                enqueue_pending_event(ledger, event)
                save_orders(ledger, path)
            events_recovered = _drain_events_locked(
                path,
                order_lock=order_lock,
                handler=handler,
            )
        if not events_recovered:
            return False
        return _drain_notifications(
            path,
            order_lock=order_lock,
            notification_lock=notification_lock,
            notification_handler=notification_handler,
        )
    except Exception:
        return False
