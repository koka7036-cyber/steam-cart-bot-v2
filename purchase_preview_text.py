"""Telegram-safe rendering for explicit purchase dry-run candidates."""
from __future__ import annotations

import html
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from log_redaction import redact_text
from market_model import РыночноеПредложение
from profit_model import РасходыТовара
from purchase_preview import ОграниченияЗакупки, построить_dry_run_закупки

MAX_PURCHASE_CANDIDATE_BYTES = 2 * 1024 * 1024
MAX_PURCHASE_CANDIDATES = 10_000


def _parse_count(value: object, field: str, *, allow_zero: bool = False) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        result = int(value)
    else:
        raise ValueError(f"{field} must be an integer")
    if result < (0 if allow_zero else 1):
        raise ValueError(f"{field} is outside the allowed range")
    return result


def load_purchase_candidates(path: str | Path) -> tuple[dict[str, Any], ...]:
    try:
        with Path(path).open("rb") as candidates_file:
            contents = candidates_file.read(MAX_PURCHASE_CANDIDATE_BYTES + 1)
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise ValueError("purchase candidate file is unavailable or corrupted") from exc
    if len(contents) > MAX_PURCHASE_CANDIDATE_BYTES:
        raise ValueError("purchase candidate file exceeds the supported size")

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate purchase candidate JSON key")
            result[key] = value
        return result

    try:
        raw = json.loads(
            contents.decode("utf-8"), object_pairs_hook=reject_duplicate_json_keys
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("purchase candidate file is unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError("purchase candidates must be a list of objects")
    if len(raw) > MAX_PURCHASE_CANDIDATES:
        raise ValueError("purchase candidate count exceeds the supported limit")
    return tuple(raw)


def build_purchase_preview(raw: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    if not isinstance(raw, (tuple, list)) or len(raw) > MAX_PURCHASE_CANDIDATES:
        return "⚠️ Предпросмотр закупки заблокирован: превышен безопасный лимит записей."
    if not raw:
        return ("🛒 <b>Предпросмотр закупки</b>\n"
                "Нет явно сохранённых предложений.\n"
                "ℹ️ Read-only: запросы к FunPay/Steam не выполнялись.")
    try:
        first = raw[0]
        raw_product_id = first["product_id"]
        product_id = raw_product_id.strip() if isinstance(raw_product_id, str) else ""
        if not product_id:
            raise ValueError("product_id is required")
        required = _parse_count(first["quantity"], "quantity")
        raw_sale_currency = first["sale_currency"]
        sale_currency = raw_sale_currency.strip().upper() if isinstance(raw_sale_currency, str) else ""
        if not sale_currency:
            raise ValueError("sale_currency is required")
        shared_settings = (
            "product_id", "quantity", "max_price", "sale_price", "sale_currency",
            "max_per_seller", "min_rating", "max_budget", "min_profit",
            "daily_budget", "spent_today", "extra_costs",
        )
        defaults = {"max_per_seller": 0, "min_rating": None, "max_budget": None,
                    "min_profit": 0, "daily_budget": None, "spent_today": 0, "extra_costs": 0}
        for item in raw[1:]:
            for key in shared_settings:
                value = item.get(key, defaults.get(key))
                first_value = first.get(key, defaults.get(key))
                if key == "product_id":
                    matches = isinstance(value, str) and value.strip() == product_id
                elif key == "sale_currency":
                    matches = isinstance(value, str) and value.strip().upper() == sale_currency
                else:
                    matches = value == first_value
                if not matches:
                    raise ValueError("purchase settings must be consistent across candidate rows")
        offer_keys: set[tuple[str, str]] = set()
        for item in raw:
            source = item.get("source")
            offer_id = item.get("offer_id")
            if not isinstance(source, str) or not source.strip():
                raise ValueError("source is required")
            if not isinstance(offer_id, str) or not offer_id.strip():
                raise ValueError("offer_id is required")
            key = (source.strip().casefold(), offer_id.strip())
            if key in offer_keys:
                raise ValueError("duplicate offer")
            offer_keys.add(key)

        offers = [РыночноеПредложение(
            item["source"].strip(), item["offer_id"].strip(), str(item["product_id"]).strip(), item["price"],
            str(item["currency"]), _parse_count(item.get("available", 1), "available", allow_zero=True),
            str(item.get("seller", "")), item.get("rating"),
        ) for item in raw]
        limits = ОграниченияЗакупки(
            first["max_price"], required,
            максимум_у_продавца=_parse_count(first.get("max_per_seller", 0), "max_per_seller", allow_zero=True),
            минимальный_рейтинг=first.get("min_rating"),
            валюта=sale_currency,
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
        f"Товар: <code>{html.escape(redact_text(product_id))}</code>",
        f"Статус: <b>{html.escape(preview.статус)}</b>",
        f"Причина: <code>{html.escape(preview.причина)}</code>",
        f"Валюта: <b>{html.escape(redact_text(sale_currency))}</b>",
        f"Выбрано: {len(preview.выбранные_предложения)} из {required}",
        f"Стоимость: {preview.общая_стоимость}",
        f"Прибыль по плану: {preview.общая_прибыль}",
        "🚫 План не исполняется: покупка, оплата и импорт на склад не выполнялись.",
        "ℹ️ Для реальной операции требуется отдельное ручное разрешение.",
    ]
    return "\n".join(lines)
