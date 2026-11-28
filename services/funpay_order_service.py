"""Чистое представление FunPay-заказа для админской панели."""
from __future__ import annotations

import html


def карточка_заказа(order: object) -> str:
    if not isinstance(order, dict):
        return "❌ Заказ не найден."
    reservation = order.get("reservation") if isinstance(order.get("reservation"), dict) else {}
    asset_ids = reservation.get("asset_ids") if isinstance(reservation.get("asset_ids"), list) else []
    notes = order.get("notes") if isinstance(order.get("notes"), list) else []
    number = html.escape(str(order.get("funpay_order_number") or order.get("key") or "—"))
    status = html.escape(str(order.get("status") or "unknown"))
    buyer = html.escape(str(order.get("buyer") or "—"))
    offer = html.escape(str(order.get("steam_trade_offer_id") or "не создан"))
    partner = html.escape(str(order.get("steam_trade_partner_id") or "не зафиксирован"))
    review_reason = html.escape(str(order.get("manual_review_reason") or "нет"))
    last_note = html.escape(str(notes[-1])[:300]) if notes else "нет"
    return (
        "🧾 <b>КАРТОЧКА ЗАКАЗА</b>\n"
        f"Номер: <b>{number}</b>\n"
        f"Покупатель: <b>{buyer}</b>\n"
        f"Наборов: <b>{int(order.get('sets_total', 0) or 0)}</b>\n"
        f"Статус журнала: <b>{status}</b>\n"
        f"Резерв: <b>{len(asset_ids)} карточек</b>\n"
        f"Steam offer: <b>{offer}</b>\n"
        f"ID покупателя Steam: <b>{partner}</b>\n"
        f"Причина ручной проверки: <b>{review_reason}</b>\n"
        f"Последняя запись: <i>{last_note}</i>"
    )
