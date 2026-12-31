"""Безопасная проекция официального потока FunPay в локальную торговую очередь.

При первом подключении и после истечения курсора старые заказы не догоняются.
Для каждой задачи при обработке требуется повторное чтение заказа тем же продавцом.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
import time

from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.funpay_inbox_consumer import событие_оплаты_funpay, событие_возврата_funpay
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.funpay_verified_refund import (
    ПодтверждённыйВозвратFunPay, РезультатПроверкиВозвратаFunPay,
)

_UID = re.compile(r"[A-Z0-9]{4,24}\Z", re.ASCII)
_ACCOUNT = re.compile(r"(?:primary|[0-9a-f]{32})\Z", re.ASCII)
_CURSOR = re.compile(r"[\x21-\x7e]{1,2048}\Z", re.ASCII)
_EVENTS = frozenset(("order.paid", "order.closed", "order.refunded",
                     "order.partially_refunded", "order.reopened"))


def _owner(value):
    return type(value) is int and 0 < value < 2**63


def _cursor(value):
    if not isinstance(value, str) or not _CURSOR.fullmatch(value):
        raise ValueError("Некорректный курсор FunPay.")
    return value


def _quantity(value):
    if not isinstance(value, str) or len(value) > 32 or not re.fullmatch(r"[0-9]+(?:\.0+)?", value, re.ASCII):
        return None
    try:
        n = Decimal(value)
        return int(n) if 1 <= n <= 10_000 and n == n.to_integral_value() else None
    except InvalidOperation:
        return None


def _order_identity(row, uid, owner):
    return (isinstance(row, dict) and row.get("order_uid") == uid
            and row.get("role") == "seller" and isinstance(row.get("seller"), dict)
            and type(row["seller"].get("user_id")) is int
            and row["seller"]["user_id"] == owner)


def verify_order(row, uid, owner, *, refund=False):
    """Проверить документированный LotTypeData без описания, чата и секретов."""
    result = РезультатПроверкиВозвратаFunPay if refund else РезультатПроверкиFunPay
    if not isinstance(uid, str) or not _UID.fullmatch(uid) or not _owner(owner):
        return result(None, "order_invalid")
    if not _order_identity(row, uid, owner):
        return result(None, "seller_mismatch")
    if row.get("status") != ("refunded" if refund else "paid"):
        return result(None, "refund_unconfirmed" if refund else "payment_unconfirmed")
    details = row.get("type_data")
    if not isinstance(details, dict):
        return result(None, "link_missing")
    lot = details.get("offer_id")
    quantity = _quantity(details.get("amount"))
    if type(lot) is not int or not 1 <= lot < 10**32:
        return result(None, "link_invalid")
    if quantity is None:
        return result(None, "quantity_invalid")
    if refund:
        return result(ПодтверждённыйВозвратFunPay(uid, str(lot), quantity), None)
    return result(ПодтверждённаяПокупка("FunPay", uid, str(lot), quantity, True), None)


class OfficialFunPayInbox:
    """Читает официальный поток; курсор и принадлежность сохраняются в ObservationStore."""

    def __init__(self, observations, accept, *, wait=time.sleep, cancelled=lambda: False):
        self.observations = observations
        self.accept = accept
        self.wait = wait
        self.cancelled = cancelled

    def poll(self, client, account, owner, *, max_pages=10):
        if self.cancelled():
            return
        if not isinstance(account, str) or not _ACCOUNT.fullmatch(account) or not _owner(owner):
            raise ValueError("Владелец FunPay не подтверждён.")
        if type(max_pages) is not int or not 1 <= max_pages <= 100:
            raise ValueError("Некорректный предел страниц.")
        self.observations.bind_official_account(account, owner)
        if self.observations.gap_pending(account):
            raise ValueError("Курсор FunPay истёк. Проверьте пропущенные заказы вручную и подтвердите сброс.")
        cursor_key = "FunPayOfficial:" + account
        tag_key = "FunPayRunner:" + account
        pending_key = "FunPayPending:" + account
        cursor = self.observations.cursor(cursor_key)
        pending = self.observations.cursor(pending_key)
        if cursor is None:
            # Новый аккаунт начинает с текущего конца потока без старых заказов.
            page = client.events(after=None)
            if (not isinstance(page, dict) or page.get("events") != []
                    or page.get("has_more") is not False or type(page.get("cursor_expired")) is not bool):
                raise ValueError("Неполная начальная страница FunPay.")
            if page["cursor_expired"]:
                raise ValueError("Начальный курсор FunPay не подтверждён. Проверьте сессию.")
            self.observations.cursor(cursor_key, _cursor(page.get("next_cursor")))
            return
        if pending is None:
            tag = self.observations.cursor(tag_key) or ""
            update = client.runner_events(owner, tag=tag)
            if update is None:
                return
            if isinstance(update, dict) and update.get("reset_required") is True:
                raise ValueError("Runner FunPay остановил события. Проверьте сессию и доступ аккаунта.")
            if (not isinstance(update, dict) or type(update.get("changed")) is not bool
                    or not isinstance(update.get("tag"), str)):
                raise ValueError("Неполный ответ Runner FunPay.")
            new_tag = _cursor(update["tag"])
            if not update["changed"]:
                self.observations.cursor(tag_key, new_tag)
                return
            pending = new_tag
            self.observations.cursor(pending_key, pending)
        for _ in range(max_pages):
            if self.cancelled():
                return
            page = client.events(after=cursor)
            if self.cancelled():
                return
            if (not isinstance(page, dict) or not isinstance(page.get("events"), list)
                    or type(page.get("has_more")) is not bool
                    or type(page.get("cursor_expired")) is not bool):
                raise ValueError("Неполная страница событий FunPay.")
            next_cursor = _cursor(page.get("next_cursor"))
            if page["cursor_expired"]:
                # Без документированного списка продаж пропуск нельзя исправить автоматически.
                self.observations.mark_official_gap(account, owner, cursor)
                raise ValueError("Курсор FunPay истёк. Проверьте пропущенные заказы вручную перед новым подключением.")
            if page["has_more"] and next_cursor == cursor:
                raise ValueError("Курсор FunPay не продвигается.")
            relevant = []
            for event in page["events"]:
                if not isinstance(event, dict):
                    raise ValueError("Некорректное событие FunPay.")
                if event.get("type") not in _EVENTS:
                    continue
                order = event.get("order")
                if not isinstance(order, dict) or order.get("role") not in ("buyer", "seller"):
                    raise ValueError("Роль события FunPay не подтверждена.")
                if order["role"] == "buyer":
                    continue
                uid = order.get("order_uid")
                if not isinstance(uid, str) or not _UID.fullmatch(uid):
                    raise ValueError("Некорректный заказ FunPay.")
                relevant.append((uid, event["type"]))
            # Полный ответ проверяется до продвижения курсора. Отсутствующие заказы
            # оставляют страницу для повторного чтения.
            ids = list(dict.fromkeys(uid for uid, _ in relevant))
            orders = {}
            for start in range(0, len(ids), 100):
                if self.cancelled():
                    return
                part = ids[start:start + 100]
                rows = client.orders(part, include=("details",))
                if self.cancelled():
                    return
                if not isinstance(rows, dict):
                    raise ValueError("Неполный ответ заказов FunPay.")
                for uid in part:
                    row = rows.get(uid)
                    if not _order_identity(row, uid, owner):
                        raise ValueError("Заказ или продавец FunPay не подтверждён.")
                    orders[uid] = row
            for uid, kind in relevant:
                row = orders[uid]
                status = row.get("status")
                if status not in ("unpaid", "paid", "closed", "refunded", "partially_refunded"):
                    status = "unknown"
                details = row.get("type_data")
                lot = details.get("offer_id") if isinstance(details, dict) else None
                item = str(lot) if type(lot) is int and 1 <= lot < 10**32 else None
                self.observations.bind_official(uid, owner, account)
                event = None
                # reopened обозначает ту же покупку, повторную выдачу не запускаем.
                if kind == "order.paid" and status == "paid":
                    event = событие_оплаты_funpay(uid)
                elif kind == "order.refunded" and status == "refunded":
                    event = событие_возврата_funpay(uid)
                observed = {"closed": "confirmed", "unpaid": "pending",
                            "partially_refunded": "problem"}.get(status, status)
                self.accept("FunPay", uid, item, observed, event)
            self.observations.cursor(cursor_key, next_cursor)
            cursor = next_cursor
            if not page["has_more"]:
                self.observations.cursor(tag_key, pending)
                self.observations.cursor(pending_key, None)
                return
            if self.wait(1.05):
                return


def read_verified(client, uid, owner, *, refund=False):
    """Повторно проверить конкретный заказ через аккаунт, которому он принадлежит."""
    rows = client.orders([uid], include=("details",))
    return verify_order(rows.get(uid) if isinstance(rows, dict) else None, uid, owner, refund=refund)
