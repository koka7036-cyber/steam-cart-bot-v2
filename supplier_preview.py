"""Read-only comparison of explicitly saved supplier candidates."""
from __future__ import annotations

import html
import json
from decimal import Decimal
from pathlib import Path
from typing import Any
import unicodedata

from log_redaction import redact_text
from decimal_limits import is_within_monetary_range
from profit_model import РасходыТовара
from product_model import Product
from supplier_model import (
    КандидатПоставщика,
    СтупеньОптовойЦены,
    рекомендовать_поставщиков,
    сравнить_поставщиков,
)

_SUPPLIER_PREVIEW_MAX_CHARS = 3500
_SUPPLIER_CANDIDATES_MAX_BYTES = 1024 * 1024
_SUPPLIER_CANDIDATES_MAX_COUNT = 100
_BIDI_FORMAT_CONTROLS = frozenset((*range(0x202A, 0x202F), *range(0x2066, 0x206A)))


def _preview_field(value: object, limit: int) -> str:
    text = "".join(
        " " if unicodedata.category(char) == "Cc" else ""
        if ord(char) in _BIDI_FORMAT_CONTROLS
        or unicodedata.category(char) == "Cf" and char != "\u200d"
        else char
        for char in redact_text(value)
    ).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def load_supplier_candidates(path: str | Path) -> tuple[dict[str, Any], ...]:
    try:
        with Path(path).open("rb") as stream:
            contents = stream.read(_SUPPLIER_CANDIDATES_MAX_BYTES + 1)
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise ValueError("supplier candidate file is unavailable or corrupted") from exc
    if len(contents) > _SUPPLIER_CANDIDATES_MAX_BYTES:
        raise ValueError("supplier candidate file exceeds the supported size")

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        raw = json.loads(
            contents.decode("utf-8"), object_pairs_hook=reject_duplicate_json_keys
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("supplier candidate file is unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise ValueError("supplier candidates must be a list of objects")
    if len(raw) > _SUPPLIER_CANDIDATES_MAX_COUNT:
        raise ValueError("supplier candidate count exceeds the supported limit")
    return tuple(raw)


def _рассчитать_сравнение(raw):
    if len(raw) > _SUPPLIER_CANDIDATES_MAX_COUNT:
        raise ValueError("supplier candidate count exceeds the supported limit")
    try:
        def parse_count(value: object, field: str, *, allow_zero: bool = False) -> int:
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

        def parse_availability(value: object) -> int | None:
            if value is None:
                return None
            return parse_count(value, "available", allow_zero=True)

        def parse_availability_confirmation(value: object) -> bool | None:
            if value is None:
                return None
            if not isinstance(value, bool):
                raise ValueError("availability_confirmed must be a boolean")
            return value

        def parse_wholesale_tiers(value: object) -> tuple[СтупеньОптовойЦены, ...]:
            if not isinstance(value, list):
                raise ValueError("wholesale_tiers must be a list")
            tiers = []
            for tier in value:
                if not isinstance(tier, dict):
                    raise ValueError("wholesale tier must be an object")
                if not isinstance(tier.get("currency"), str):
                    raise ValueError("wholesale currency must be a string")
                tiers.append(СтупеньОптовойЦены(
                    минимальное_количество=parse_count(tier.get("min_quantity"), "min_quantity"),
                    цена_единицы=tier.get("unit_price"),
                    валюта=tier["currency"],
                    цена_в_копейках=parse_count(tier.get("unit_price_kopeks"), "unit_price_kopeks", allow_zero=True),
                ))
            return tuple(tiers)

        sale_price = Decimal(str(raw[0]["sale_price"]))
        sale_currency = str(raw[0].get("sale_currency", "")).strip().upper()
        if not sale_currency or not is_within_monetary_range(sale_price) or sale_price < 0:
            raise ValueError("sale currency is required")
        required = parse_count(raw[0].get("required_quantity", 1), "required_quantity")
        expenses = РасходыТовара(0, комиссия_продажи=raw[0].get("sale_fee_rate", 0))
        parsed = []
        for item in raw:
            row_sale_price = Decimal(str(item["sale_price"]))
            row_sale_currency = str(item.get("sale_currency", "")).strip().upper()
            row_required = parse_count(item.get("required_quantity", 1), "required_quantity")
            row_fee = РасходыТовара(0, комиссия_продажи=item.get("sale_fee_rate", 0)).комиссия_продажи
            if (
                row_sale_price != sale_price or row_sale_currency != sale_currency
                or row_required != required or row_fee != expenses.комиссия_продажи
            ):
                raise ValueError("comparison settings must be consistent across candidate rows")
            parsed.append(КандидатПоставщика(
                str(item["supplier"]),
                item["price"],
                parse_availability(item["available"]),
                item.get("lead_hours", 0),
                item.get("success", 0),
                item.get("returns", 0),
                item.get("risk", 0),
                str(item["currency"]),
                parse_wholesale_tiers(item.get("wholesale_tiers", [])),
                parse_availability_confirmation(item.get("availability_confirmed")),
                курс_к_валюте_продажи=item.get("exchange_rate_to_sale"),
                ставка_комиссии_поставщика=item.get("supplier_fee_rate", 0),
            ))
        sufficient_stock = []
        insufficient_stock = []
        unknown_stock = []
        for item in parsed:
            if not item.доступность_подтверждена:
                unknown_stock.append(item)
            elif item.доступно is not None and item.доступно < required:
                insufficient_stock.append(item)
            else:
                sufficient_stock.append(item)
        evaluations = сравнить_поставщиков(
            sufficient_stock, expenses, sale_price, required, sale_currency,
        )
        recommendations = рекомендовать_поставщиков(
            sufficient_stock, expenses, sale_price, required, sale_currency,
        )
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise ValueError("supplier comparison settings are invalid") from exc
    return sale_price, sale_currency, required, expenses, parsed, evaluations, recommendations, insufficient_stock, unknown_stock


def build_supplier_comparison(raw: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    if not raw:
        return "📦 <b>Сравнение поставщиков</b>\nНет явно сохранённых кандидатов.\nℹ️ Только для просмотра: закупка и импорт не выполнялись."
    (sale_price, sale_currency, required, expenses, parsed, evaluations, recommendations,
     insufficient_stock, unknown_stock) = _рассчитать_сравнение(raw)
    lines = ["📦 <b>Сравнение поставщиков</b>", f"Товаров нужно: <b>{required}</b>; цена продажи: <b>{sale_price} {html.escape(redact_text(sale_currency))}</b>"]
    lines.append(f"В расчёте комиссия продажи: {expenses.комиссия_продажи:.2%}.")
    if not evaluations:
        lines.append("Нет доступных кандидатов с подтверждённым остатком на нужное количество.")
    elif not recommendations:
        lines.append("Нет вариантов с положительной расчётной прибылью.")
    for evaluation in evaluations:
        candidate = evaluation.кандидат
        if evaluation.прибыль < 0:
            mark = "убыточно после комиссий"
        elif evaluation.прибыль == 0:
            mark = "без прибыли после комиссий"
        else:
            mark = "пробный расчёт" if evaluation in recommendations else "доминируется"
        price_text = f"цена {evaluation.применённая_цена} {html.escape(redact_text(candidate.валюта))}"
        if candidate.валюта != sale_currency:
            price_text += (
                f" (курс {evaluation.курс_к_валюте_продажи} "
                f"{html.escape(redact_text(sale_currency))}/{html.escape(redact_text(candidate.валюта))})"
            )
        if evaluation.порог_опта is not None:
            price_text += f" (опт от {evaluation.порог_опта} шт.)"
        if candidate.ставка_комиссии_поставщика:
            price_text += f", комиссия поставщика {candidate.ставка_комиссии_поставщика:.2%}"
        lines.append(
            f"• <b>{html.escape(redact_text(candidate.имя))}</b>: {price_text}, "
            f"себестоимость {evaluation.себестоимость}, прибыль {evaluation.прибыль}, "
            f"срок {candidate.срок_часов} ч., {mark}"
        )
    for candidate in insufficient_stock:
        lines.append(
            f"• <b>{html.escape(redact_text(candidate.имя))}</b>: "
            f"недостаточный остаток: {candidate.доступно} из {required} шт."
        )
    for candidate in unknown_stock:
        lines.append(
            f"• <b>{html.escape(redact_text(candidate.имя))}</b>: "
            "остаток не подтверждён; в рекомендации не участвует."
        )
    lines.append(
        "ℹ️ Только для просмотра · пробный расчёт: курсы заданы вручную; выбор оставлен оператору, "
        "закупка, оплата и передача на склад не выполнялись."
    )
    result = "\n".join(lines)
    if len(result) > _SUPPLIER_PREVIEW_MAX_CHARS:
        return "⚠️ Сравнение поставщиков слишком велико; уменьшите число или длину записей."
    return result


def supplier_comparison_report(raw, quantity=None):
    """Структурированный пробный расчёт по сохранённым кандидатам без закупки."""
    if quantity is not None and (type(quantity) is not int or not 1 <= quantity <= 10_000):
        raise ValueError("Некорректное количество")
    if not raw:
        return {"строки": [], "количество": quantity, "валюта": None}
    if len(raw) > _SUPPLIER_CANDIDATES_MAX_COUNT:
        raise ValueError("Слишком много кандидатов")
    if quantity is None:
        for item in raw:
            value = item.get("required_quantity", 1)
            if not ((type(value) is int and 1 <= value <= 10_000) or
                    (type(value) is str and value.isascii() and value.isdigit()
                     and len(value) <= 5 and 1 <= int(value) <= 10_000)):
                raise ValueError("Некорректное количество")
    rows = [dict(item, required_quantity=quantity) for item in raw] if quantity is not None else raw
    price, currency, required, expenses, candidates, evaluations, _, _, _ = _рассчитать_сравнение(rows)
    if required > 10_000:
        raise ValueError("Количество превышает допустимый предел")
    complete = [
        candidate for candidate, item in zip(candidates, rows)
        if all(key in item for key in ("lead_hours", "success", "returns", "risk"))
    ]
    recommended = {id(item.кандидат) for item in рекомендовать_поставщиков(
        complete, expenses, price, required, currency,
    )}
    by_id = {id(item.кандидат): item for item in evaluations}
    result = []
    for candidate, item in zip(candidates, rows):
        evaluation = by_id.get(id(candidate))
        metrics = all(key in item for key in ("lead_hours", "success", "returns", "risk"))
        status = (
            "Остаток не подтверждён" if not candidate.доступность_подтверждена
            else "Недостаточно товара" if candidate.доступно is not None and candidate.доступно < required
            else "Недостаточно показателей" if not metrics
            else "Рекомендация DRY RUN" if id(candidate) in recommended
            else "Нет положительной прибыли" if evaluation and evaluation.прибыль <= 0
            else "Доминируется по показателям"
        )
        result.append({
            "поставщик": _preview_field(candidate.имя, 100),
            "остаток": candidate.доступно,
            "остаток_подтверждён": candidate.доступность_подтверждена is True,
            "себестоимость": format(evaluation.себестоимость, "f") if evaluation else None,
            "прибыль": format(evaluation.прибыль, "f") if evaluation else None,
            "срок_часов": str(candidate.срок_часов) if "lead_hours" in item else None,
            "успешность": str(candidate.успешность) if "success" in item else None,
            "возвраты": str(candidate.возвраты) if "returns" in item else None,
            "риск": str(candidate.риск) if "risk" in item else None,
            "рекомендован": id(candidate) in recommended,
            "состояние": status,
        })
    result.sort(key=lambda row: (
        not row["рекомендован"], row["себестоимость"] is None,
        Decimal(row["себестоимость"] or "0"), row["поставщик"],
    ))
    return {
        "строки": result, "количество": required, "валюта": _preview_field(currency, 12),
        "цена_продажи": format(price, "f"), "комиссия_продажи": str(expenses.комиссия_продажи),
    }


def build_supplier_catalog_preview(name: str, items: tuple[object, ...] | list[object], limit: int = 20) -> str:
    """Render normalized supplier items without importing or buying anything."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    supplier_name = _preview_field(name, 128)
    if not supplier_name:
        raise ValueError("supplier name must not be empty")
    lines = [f"📦 <b>{html.escape(supplier_name)}</b> — каталог только для просмотра"]
    footer = "ℹ️ Данные не импортированы; закупка не выполнялась."
    values = tuple(items)
    message_truncated = False
    for item in values[:limit]:
        identifier = _preview_field(getattr(item, "идентификатор_товара", ""), 128)
        title = _preview_field(getattr(item, "название", ""), 200)
        currency = _preview_field(
            _preview_field(getattr(item, "валюта", ""), 12).upper(), 12
        )
        price = getattr(item, "цена_единицы", None)
        available = getattr(item, "доступно", None)
        if (
            not identifier or not title or not currency or price is None
            or available is not None and (
                not isinstance(available, int) or isinstance(available, bool) or available < 0
            )
        ):
            raise ValueError("supplier item is incomplete")
        try:
            numeric_price = Decimal(str(price))
        except (ArithmeticError, TypeError, ValueError):
            raise ValueError("supplier item price is invalid") from None
        if (
            not numeric_price.is_finite()
            or numeric_price < 0
            or len(numeric_price.as_tuple().digits) > 64
            or abs(numeric_price.as_tuple().exponent) > 64
        ):
            raise ValueError("supplier item price is invalid")
        safe_price = html.escape(format(numeric_price, "f"))
        stock_text = "без ограничений" if available is None else str(available)
        line = f"• <b>{html.escape(title)}</b> <code>{html.escape(identifier)}</code> — {safe_price} {html.escape(currency)}, доступно {stock_text}"
        raw_tiers = getattr(item, "оптовые_цены", ())
        try:
            tiers = tuple(raw_tiers)
        except TypeError:
            raise ValueError("supplier wholesale tiers are invalid") from None
        if len(tiers) > 3:
            shown_tiers = tiers[:3]
            remaining_tiers = len(tiers) - 3
        else:
            shown_tiers = tiers
            remaining_tiers = 0
        tier_labels = []
        for tier in shown_tiers:
            threshold = getattr(tier, "минимальное_количество", None)
            tier_price = getattr(tier, "цена_единицы", None)
            tier_currency = getattr(tier, "валюта", None)
            if (
                not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 1
                or not isinstance(tier_currency, str) or tier_currency.strip().upper() != currency
                or tier_price is None
            ):
                raise ValueError("supplier wholesale tier is incomplete")
            try:
                numeric_tier_price = Decimal(str(tier_price))
            except (ArithmeticError, TypeError, ValueError):
                raise ValueError("supplier wholesale price is invalid") from None
            if (
                not numeric_tier_price.is_finite() or numeric_tier_price < 0
                or len(numeric_tier_price.as_tuple().digits) > 64
                or abs(numeric_tier_price.as_tuple().exponent) > 64
            ):
                raise ValueError("supplier wholesale price is invalid")
            tier_labels.append(
                f"от {threshold} шт.: {format(numeric_tier_price, 'f')} {html.escape(currency)}"
            )
        if tier_labels:
            line += "; опт. " + ", ".join(tier_labels)
            if remaining_tiers:
                line += f" и ещё {remaining_tiers} ступ."
        if len("\n".join((*lines, line, footer))) > _SUPPLIER_PREVIEW_MAX_CHARS:
            marker = "… каталог обрезан по ограничению размера сообщения."
            while len(lines) > 1 and len("\n".join((*lines, marker, footer))) > _SUPPLIER_PREVIEW_MAX_CHARS:
                lines.pop()
            lines.append(marker)
            message_truncated = True
            break
        lines.append(line)
    if not values:
        lines.append("Каталог пуст.")
    elif not message_truncated and len(values) > limit:
        more_line = f"… и ещё {len(values) - limit}."
        if len("\n".join((*lines, more_line, footer))) <= _SUPPLIER_PREVIEW_MAX_CHARS:
            lines.append(more_line)
        else:
            marker = "… каталог обрезан по ограничению размера сообщения."
            while len(lines) > 1 and len("\n".join((*lines, marker, footer))) > _SUPPLIER_PREVIEW_MAX_CHARS:
                lines.pop()
            lines.append(marker)
    lines.append(footer)
    return "\n".join(lines)


def build_supplier_import_preview(
    item: object,
    *,
    product_id: str,
    category: str,
    sale_price: object,
    sale_currency: str,
    delivery_method: str,
    risk_level: str,
) -> str:
    """Preview one explicit local mapping; never imports or mutates the catalog."""
    supplier = getattr(item, "поставщик", None)
    source_product_id = getattr(item, "идентификатор_товара", None)
    name = getattr(item, "название", None)
    purchase_price = getattr(item, "цена_единицы", None)
    supplier_currency = getattr(item, "валюта", None)
    supplier_available = getattr(item, "доступно", None)
    if any(not isinstance(value, str) or not value.strip() for value in (supplier, source_product_id, name, supplier_currency)):
        raise ValueError("supplier item is incomplete")
    if purchase_price is None:
        raise ValueError("supplier item is incomplete")
    supplier = supplier.strip()
    source_product_id = source_product_id.strip()
    name = name.strip()
    supplier_currency = supplier_currency.strip().upper()
    if supplier_available is not None and (
        not isinstance(supplier_available, int)
        or isinstance(supplier_available, bool)
        or supplier_available < 0
    ):
        raise ValueError("supplier availability is invalid")
    if not isinstance(sale_currency, str) or not sale_currency.strip() or sale_currency.strip().upper() != supplier_currency:
        raise ValueError("sale currency must match supplier currency; convert prices explicitly first")
    if any(
        not isinstance(value, str) or not value.strip()
        for value in (product_id, category, delivery_method, risk_level)
    ):
        raise ValueError("local product mapping fields are required")
    product = Product(
        product_id=product_id.strip(),
        category=category.strip(),
        name=name,
        source=supplier,
        source_product_id=source_product_id,
        purchase_price=purchase_price,
        sale_price=sale_price,
        currency=supplier_currency,
        quantity=0,
        delivery_method=delivery_method.strip(),
        risk_level=risk_level.strip(),
    )
    lines = [
        "🧾 <b>Предпросмотр сопоставления поставщика</b>",
        f"Товар: <b>{html.escape(_preview_field(product.name, 180))}</b>",
        f"Локальный ID: <code>{html.escape(_preview_field(product.product_id, 100))}</code>; категория: {html.escape(_preview_field(product.category, 80))}",
        f"Источник: {html.escape(_preview_field(product.source, 80))}; ID источника: <code>{html.escape(_preview_field(product.source_product_id, 100))}</code>",
        f"Закупочная цена: {product.purchase_price} {html.escape(redact_text(product.currency))}; цена продажи: {product.sale_price} {html.escape(redact_text(product.currency))}",
        f"Доступно у поставщика: {'без ограничений' if supplier_available is None else supplier_available}; локальный остаток: 0; выдача: {html.escape(_preview_field(product.delivery_method, 80))}; риск: {html.escape(_preview_field(product.risk_level, 40))}",
        "ℹ️ Только dry-run: каталог, склад, цены и лоты не изменены; закупка не выполнялась.",
    ]
    result = "\n".join(lines)
    if len(result) > _SUPPLIER_PREVIEW_MAX_CHARS:
        raise ValueError("supplier import preview exceeds message limit")
    return result
