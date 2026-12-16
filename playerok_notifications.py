"""Безопасная доставка долговечных уведомлений администратора Playerok."""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from threading import RLock
from typing import Any

from playerok_orders import (
    acknowledge_pending_notification,
    get_pending_notification,
    list_pending_notifications,
    load_orders,
    save_orders,
    set_pending_notification_state,
)


def drain_pending_notifications(
    path: str | Path,
    *,
    order_lock: RLock,
    current_chat_id: str | None,
    send: Callable[[str, str], Any],
    limit: int = 10,
    logger: logging.Logger | None = None,
) -> dict[str, int]:
    """Send pending notifications once; ambiguous attempts require manual review.

    The ``sending`` marker is persisted before calling Telegram. An interrupted
    or uncertain request is never resent automatically, because Telegram may
    have accepted it before the local process lost the response.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Лимит уведомлений Playerok должен быть от 1 до 100")
    log = logger or logging.getLogger(__name__)
    sent = manual_review = 0
    recipient = str(current_chat_id) if current_chat_id is not None else None

    for _ in range(limit):
        with order_lock:
            ledger = load_orders(path)
            due = next(
                (
                    item for item in list_pending_notifications(ledger)
                    if item["delivery_state"] == "pending"
                ),
                None,
            )
            if due is None:
                break
            notification_id = due["notification_id"]
            if not recipient or due["chat_id"] != recipient:
                if set_pending_notification_state(ledger, notification_id, "manual_review"):
                    save_orders(ledger, path)
                    manual_review += 1
                continue
            if not set_pending_notification_state(ledger, notification_id, "sending"):
                continue
            try:
                save_orders(ledger, path)
            except Exception as exc:
                log.error("Не удалось подготовить уведомление Playerok к отправке (%s)", type(exc).__name__)
                break

        try:
            result = send(due["chat_id"], due["text"])
            send_succeeded = result is True
        except Exception as exc:
            send_succeeded = False
            log.warning("Не удалось отправить уведомление Playerok (%s)", type(exc).__name__)

        with order_lock:
            try:
                ledger = load_orders(path)
                current = get_pending_notification(ledger, notification_id)
                if current is None or current["delivery_state"] != "sending":
                    log.error("Состояние уведомления Playerok изменилось во время отправки")
                    break
                if send_succeeded:
                    if not acknowledge_pending_notification(ledger, notification_id):
                        break
                    save_orders(ledger, path)
                    sent += 1
                else:
                    if set_pending_notification_state(ledger, notification_id, "manual_review"):
                        save_orders(ledger, path)
                        manual_review += 1
            except Exception as exc:
                # If Telegram accepted the message but this write fails, the
                # durable ``sending`` state blocks automatic duplicate sends.
                log.error("Не удалось сохранить итог уведомления Playerok (%s)", type(exc).__name__)
                break

    return {"отправлено": sent, "ручная_проверка": manual_review}
