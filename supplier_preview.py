"""Read-only comparison of explicitly saved supplier candidates."""
from __future__ import annotations

import html
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from profit_model import РасходыТовара
from supplier_model import КандидатПоставщика, сравнить_поставщиков


def load_supplier_candidates(path: str | Path) -> tuple[dict[str, Any], ...]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("supplier candidate file is unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError("supplier candidates must be a list of objects")
    return tuple(raw)


def build_supplier_comparison(raw: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    if not raw:
        return "📦 <b>Сравнение поставщиков</b>\nНет явно сохранённых кандидатов.\nℹ️ Read-only: закупка и импорт не выполнялись."
    try:
        sale_price = Decimal(str(raw[0]["sale_price"]))
        required = int(raw[0].get("required_quantity", 1))
        parsed = [
            КандидатПоставщика(
                str(item["supplier"]),
                item["price"],
                int(item["available"]),
                item.get("lead_hours", 0),
                item.get("success", 0),
                item.get("returns", 0),
                item.get("risk", 0),
            )
            for item in raw
        ]
        evaluations = сравнить_поставщиков(parsed, РасходыТовара(0), sale_price, required)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise ValueError("supplier comparison settings are invalid") from exc
    lines = ["📦 <b>Сравнение поставщиков</b>", f"Товаров нужно: <b>{required}</b>; цена продажи: <b>{sale_price}</b>"]
    if not evaluations:
        lines.append("Нет доступных кандидатов с нужным количеством.")
    for evaluation in evaluations:
        candidate = evaluation.кандидат
        mark = "отклонён доминируемым" if evaluation.доминируется else "не доминируется"
        lines.append(
            f"• <b>{html.escape(candidate.имя)}</b>: цена {candidate.цена_единицы}, "
            f"себестоимость {evaluation.себестоимость}, прибыль {evaluation.прибыль}, "
            f"срок {candidate.срок_часов} ч., {mark}"
        )
    lines.append("ℹ️ Read-only: выбор оставлен оператору; закупка, оплата и передача на склад не выполнялись.")
    return "\n".join(lines)


def build_supplier_catalog_preview(name: str, items: tuple[object, ...] | list[object], limit: int = 20) -> str:
    """Render normalized supplier items without importing or buying anything."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    supplier_name = str(name).strip()
    if not supplier_name:
        raise ValueError("supplier name must not be empty")
    lines = [f"📦 <b>{html.escape(supplier_name)}</b> — read-only каталог"]
    values = tuple(items)
    for item in values[:limit]:
        identifier = str(getattr(item, "идентификатор_товара", "")).strip()
        title = str(getattr(item, "название", "")).strip()
        currency = str(getattr(item, "валюта", "")).strip().upper()
        price = getattr(item, "цена_единицы", None)
        available = getattr(item, "доступно", None)
        if not identifier or not title or not currency or price is None or not isinstance(available, int) or isinstance(available, bool):
            raise ValueError("supplier item is incomplete")
        lines.append(f"• <b>{html.escape(title)}</b> <code>{html.escape(identifier)}</code> — {price} {html.escape(currency)}, доступно {available}")
    if not values:
        lines.append("Каталог пуст.")
    elif len(values) > limit:
        lines.append(f"… и ещё {len(values) - limit}.")
    lines.append("ℹ️ Данные не импортированы; закупка не выполнялась.")
    return "\n".join(lines)
