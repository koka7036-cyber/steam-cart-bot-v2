"""Чистое представление FunPay-заказа для админской панели."""
from __future__ import annotations

import html

from log_redaction import redact_text

_ORDER_CARD_MAX_CHARS = 3500


def _display(value: object, limit: int, fallback: str) -> str:
    text = str(value) if value is not None and value != "" else fallback
    return html.escape(text[:limit])


def карточка_заказа(order: object) -> str:
    if not isinstance(order, dict):
        return "❌ Заказ не найден."
    reservation = order.get("reservation") if isinstance(order.get("reservation"), dict) else {}
    asset_ids = reservation.get("asset_ids") if isinstance(reservation.get("asset_ids"), list) else []
    notes = order.get("notes") if isinstance(order.get("notes"), list) else []
    number = _display(order.get("funpay_order_number") or order.get("key"), 80, "—")
    status = _display(order.get("status"), 64, "unknown")
    buyer = _display(order.get("buyer"), 120, "—")
    offer = _display(order.get("steam_trade_offer_id"), 80, "не создан")
    partner = _display(order.get("steam_trade_partner_id"), 80, "не зафиксирован")
    expected_partner = _display(order.get("expected_steam_partner_id"), 80, "не задан")
    review_reason = _display(order.get("manual_review_reason"), 100, "нет")
    last_note = _display(notes[-1], 300, "нет") if notes else "нет"
    sets_total = order.get("sets_total", 0)
    sets_display = str(sets_total) if isinstance(sets_total, int) and not isinstance(sets_total, bool) and 0 <= sets_total <= 999999999 else "?"
    text = (
        "🧾 <b>КАРТОЧКА ЗАКАЗА</b>\n"
        f"Номер: <b>{number}</b>\n"
        f"Покупатель: <b>{buyer}</b>\n"
        f"Наборов: <b>{sets_display}</b>\n"
        f"Статус журнала: <b>{status}</b>\n"
        f"Резерв: <b>{len(asset_ids)} карточек</b>\n"
        f"Steam offer: <b>{offer}</b>\n"
        f"Steam partner из Trade URL: <b>{partner}</b>\n"
        f"Независимо подтверждённый Steam ID: <b>{expected_partner}</b>\n"
        f"Причина ручной проверки: <b>{review_reason}</b>\n"
        f"Последняя запись: <i>{last_note}</i>"
    )
    return text if len(text) <= _ORDER_CARD_MAX_CHARS else "⚠️ Карточка заказа слишком велика для одного сообщения."


def панель_funpay(summary: object) -> str:
    """Render a read-only FunPay dashboard snapshot without loading runtime state."""
    if not isinstance(summary, dict):
        return "⚠️ Сводка FunPay недоступна."

    def count(key: str) -> str:
        value = summary.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            or value > 999_999_999
        ):
            return "неизвестно"
        return str(value)

    def display(key: str, limit: int, fallback: str) -> str:
        value = summary.get(key)
        text = str(value) if value is not None and value != "" else fallback
        return html.escape(text[:limit])

    available_sets = summary.get("available_sets")
    if (
        isinstance(available_sets, bool)
        or not isinstance(available_sets, int)
        or available_sets < 0
    ):
        available_display = "неизвестно"
    else:
        available_display = str(available_sets)

    freshness_error = summary.get("freshness_error")
    freshness_line = (
        f"⚠️ Свежесть кэша не подтверждена: {html.escape(str(freshness_error)[:300])}\n"
        if freshness_error
        else "✅ Свежесть кэша подтверждена.\n"
    )
    mode = summary.get("input_mode", "both")
    mode_label = {
        "file": "📎 Текстовый файл",
        "chat": "💬 Чат",
        "both": "💬 Чат + 📎 текстовый файл",
        "chat_only": "💬 Чат + 📎 текстовый файл",
    }.get(mode, str(mode))
    last_error = summary.get("last_error")
    safe_error = redact_text(last_error)[:250] if last_error else ""
    error_line = f"⚠️ Последняя ошибка: <code>{html.escape(safe_error)}</code>\n" if safe_error else ""

    return (
        "📊 <b>ПАНЕЛЬ FUNPAY</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📡 Подключение: <b>{'🟢 онлайн' if summary.get('online') else '🔴 не подтверждён'}</b>\n"
        f"🕒 Последний пинг: <code>{display('last_ping', 120, 'Никогда')}</code>\n"
        f"📦 Доступно полных сетов в кэше: <b>{available_display}</b>\n"
        f"{freshness_line}"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🧾 Всего заказов в журнале: <b>{count('orders')}</b>\n"
        f"⏳ Ожидают данные: <b>{count('pending')}</b>\n"
        f"📌 Зарезервировано заказов: <b>{count('reserved')}</b>\n"
        f"🛡 Требуют проверки: <b>{count('review')}</b>\n"
        f"📤 Steam-предложений создано: <b>{count('offers_sent')}</b>\n"
        f"🕒 Ожидают подтверждения ASF: <b>{count('offers_pending_confirmation')}</b>\n"
        f"✅ Сделки вручную подтверждены: <b>{count('completed')}</b>\n"
        f"🚫 Отменены: <b>{count('cancelled')}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📨 Приём ссылки: <b>{html.escape(mode_label[:120])}</b>\n"
        f"🚦 Автовыдача по чату/текстовому файлу: <b>{'ВКЛЮЧЕНА' if summary.get('auto_delivery') is True else 'ВЫКЛЮЧЕНА'}</b>\n"
        "🔒 Проверка домена, формата файла, уникальности заказа и дублей: <b>АКТИВНА</b>\n"
        + error_line
        + "\n<i>Это информационная панель. Открытие не запускает выдачу и не меняет настройки.</i>"
    )
