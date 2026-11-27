"""Read-only demand preview from confirmed FunPay order transitions."""
from __future__ import annotations

from decimal import Decimal
import math
import time

from demand_model import проанализировать_спрос


def confirmed_demand_events(orders: object) -> tuple[list[dict], int]:
    """Return confirmed sale events and count completed orders lacking a timestamp.

    Only ``status=completed`` orders are sales. An explicit refund flag always
    wins. The event time is the buyer-confirmation time (or the administrator's
    manual resolution time); no timestamp is inferred from a later update.
    """
    if isinstance(orders, dict) and isinstance(orders.get("orders"), dict):
        records = orders["orders"].values()
    elif isinstance(orders, dict):
        records = orders.values()
    else:
        records = ()
    events: list[dict] = []
    skipped = 0
    for record in records:
        if not isinstance(record, dict) or record.get("status") != "completed":
            continue
        if record.get("funpay_refunded") is True:
            continue
        quantity = record.get("sets_total")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            continue
        timestamp = record.get("completion_notification_at") or record.get("resolved_at")
        try:
            timestamp_value = float(timestamp)
        except (TypeError, ValueError, OverflowError):
            skipped += 1
            continue
        if not math.isfinite(timestamp_value) or timestamp_value <= 0:
            skipped += 1
            continue
        events.append({
            "timestamp": timestamp_value,
            "quantity": quantity,
            "confirmed": True,
            "source": "funpay",
        })
    return events, skipped


def build_demand_preview(
    orders: object,
    *,
    now: float | None = None,
    period_days: int | Decimal = 7,
    horizon_days: int | Decimal = 7,
) -> str:
    """Render a dry-run demand report without trusting unconfirmed records."""
    current = time.time() if now is None else now
    events, skipped = confirmed_demand_events(orders)
    result = проанализировать_спрос(events, current, period_days, horizon_days)
    change = "—" if result.изменение_скорости_процентов is None else f"{result.изменение_скорости_процентов:.2f}%"
    forecast = "—" if result.прогноз_на_период is None else str(result.прогноз_на_период)
    lines = [
        "📈 <b>Анализ спроса</b>",
        f"Период: <b>{period_days}</b> дн.; горизонт: <b>{horizon_days}</b> дн.",
        f"Подтверждённые продажи: <b>{result.текущий.подтверждённые_продажи}</b>",
        f"Продано наборов: <b>{result.текущий.проданное_количество}</b>",
        f"Скорость: <b>{result.текущий.скорость_в_день:.2f}</b> наборов/день",
        f"Изменение к прошлому периоду: <b>{change}</b>",
        f"Прогноз на горизонт: <b>{forecast}</b>",
        f"Статус: <code>{result.статус}</code>",
    ]
    if result.текущий.подтверждённые_продажи == 0:
        lines.append("⚠️ Подтверждённых завершённых продаж за период нет; прогноз не строится.")
    if skipped:
        lines.append(f"⚠️ Завершённых заказов без явного времени завершения: {skipped}; они исключены.")
    lines.append("ℹ️ Read-only: учитываются только завершённые заказы FunPay; цены, закупки и выдача не выполнялись.")
    return "\n".join(lines)