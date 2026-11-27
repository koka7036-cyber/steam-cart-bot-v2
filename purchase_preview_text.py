"""Telegram-safe rendering for explicit purchase dry-run candidates."""
from __future__ import annotations

import html
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from market_model import РыночноеПредложение
from profit_model import РасходыТовара
from purchase_preview import ОграниченияЗакупки, построить_dry_run_закупки


def load_purchase_candidates(path: str | Path) -> tuple[dict[str, Any], ...]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("purchase candidate file is unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError("purchase candidates must be a list of objects")
    return tuple(raw)


def build_purchase_preview(raw: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    if not raw:
        return ("🛒 <b>Предпросмотр закупки</b>\n"
                "Нет явно сохранённых предложений.\n"
                "ℹ️ Read-only: запросы к FunPay/Steam не выполнялись.")
    try:
        first = raw[0]
        product_id = str(first["product_id"]).strip()
        required = int(first["quantity"])
        offers = [РыночноеПредложение(
            str(item["source"]), str(item["offer_id"]), product_id, item["price"],
            str(item["currency"]), int(item.get("available", 1)),
            str(item.get("seller", "")), item.get("rating"),
        ) for item in raw]
        limits = ОграниченияЗакупки(
            first["max_price"], required,
            максимум_у_продавца=int(first.get("max_per_seller", 0)),
            минимальный_рейтинг=first.get("min_rating"),
            валюта=first.get("currency"),
            максимальный_бюджет=first.get("max_budget"),
            минимальная_прибыль=first.get("min_profit", 0),
            дневной_бюджет=first.get("daily_budget"),
            потрачено_сегодня=first.get("spent_today", 0),
        )
        preview = построить_dry_run_закупки(
            product_id, offers, limits,
            РасходыТовара(0, дополнительные_расходы=Decimal(str(first.get("extra_costs", 0)))),
            Decimal(str(first["sale_price"])),
        )
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise ValueError("purchase preview settings are invalid") from exc
    lines = [
        "🛒 <b>Предпросмотр закупки</b>",
        f"Товар: <code>{html.escape(product_id)}</code>",
        f"Статус: <b>{html.escape(preview.статус)}</b>",
        f"Причина: <code>{html.escape(preview.причина)}</code>",
        f"Выбрано: {len(preview.выбранные_предложения)} из {required}",
        f"Стоимость: {preview.общая_стоимость}",
        f"Прибыль по плану: {preview.общая_прибыль}",
        "🚫 План не исполняется: покупка, оплата и импорт на склад не выполнялись.",
        "ℹ️ Для реальной операции требуется отдельное ручное разрешение.",
    ]
    return "\n".join(lines)
