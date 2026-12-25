"""Read-only presentation and loading of explicit financial records."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from financial_analytics import построить_финансовый_отчёт

MAX_FINANCIAL_PREVIEW_CHARS = 3900
MAX_FINANCIAL_RECORDS_BYTES = 2 * 1024 * 1024
MAX_FINANCIAL_RECORDS = 10_000
MAX_FINANCIAL_GROUP_ROWS = 3
MAX_FINANCIAL_GROUP_LABEL_CHARS = 48
MAX_FINANCIAL_DASHBOARD_GROUP_ROWS = 100
_CURRENCY_CODE_RE = re.compile(r"^[A-Z]{3}$", re.ASCII)
_FINANCIAL_PERIOD_DAYS = {"7d": 7, "30d": 30, "90d": 90}


def load_financial_records(path: str | Path, *, missing_is_error: bool = False) -> tuple[dict, ...]:
    """Load explicit records; absence is empty, corruption is an error."""
    try:
        with Path(path).open("rb") as records_file:
            contents = records_file.read(MAX_FINANCIAL_RECORDS_BYTES + 1)
    except FileNotFoundError as exc:
        if missing_is_error:
            raise ValueError("Журнал финансовых записей отсутствует") from exc
        return ()
    except OSError as exc:
        raise ValueError("financial records are unavailable or corrupted") from exc
    if len(contents) > MAX_FINANCIAL_RECORDS_BYTES:
        raise ValueError("financial records exceed the safe size limit")

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate financial record JSON key")
            result[key] = value
        return result

    try:
        raw = json.loads(
            contents.decode("utf-8"), object_pairs_hook=reject_duplicate_json_keys
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("financial records are unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(row, dict) for row in raw):
        raise ValueError("financial records must be a list of objects")
    if len(raw) > MAX_FINANCIAL_RECORDS:
        raise ValueError("financial records exceed the safe record count")
    return tuple(raw)


def _money(value: Decimal | None) -> str:
    return "—" if value is None else format(value, "f")


def _render_group_lines(title: str, groups: dict[str, dict[str, Decimal | int]] | None) -> list[str]:
    lines = [f"{title}:"]
    if not groups:
        return [*lines, "• Нет явных данных для группировки."]
    ordered = sorted(
        groups.items(),
        key=lambda item: (-item[1]["profit"], item[0]),
    )
    for label, totals in ordered[:MAX_FINANCIAL_GROUP_ROWS]:
        display_label = label[:MAX_FINANCIAL_GROUP_LABEL_CHARS]
        if len(label) > MAX_FINANCIAL_GROUP_LABEL_CHARS:
            display_label += "…"
        lines.append(
            f"• {html.escape(display_label)}: прибыль {_money(totals['profit'])}; "
            f"выручка {_money(totals['revenue'])}; заказов {totals['orders']}"
            + (f"; чистая прибыль {_money(totals['net_profit'])}" if "net_profit" in totals else "")
        )
    if len(ordered) > MAX_FINANCIAL_GROUP_ROWS:
        lines.append(f"Показаны {MAX_FINANCIAL_GROUP_ROWS} из {len(ordered)} групп.")
    return lines


def build_financial_preview(records: tuple[dict, ...] | list[dict]) -> str:
    """Render a report without estimating missing financial values."""
    if not isinstance(records, (tuple, list)) or len(records) > MAX_FINANCIAL_RECORDS:
        return "⚠️ Финансовый отчёт заблокирован: объём записей превышает безопасный лимит."
    confirmed = [row for row in records if isinstance(row, dict) and row.get("confirmed") is True]
    if any("currency" in row or "refunds" in row or "expenses" in row for row in confirmed):
        currencies = [row.get("currency") for row in confirmed]
        if (any(not isinstance(code, str) or not _CURRENCY_CODE_RE.fullmatch(code) for code in currencies)
                or len(set(currencies)) != 1):
            return "⚠️ Финансовый отчёт заблокирован: требуется одна подтверждённая валюта во всех записях."
    report = построить_финансовый_отчёт(records)
    lines = ["💼 <b>Финансовый отчёт</b>", f"Подтверждённых записей: <b>{report.заказы}</b>"]
    if report.заказы == 0:
        lines.append("⚠️ Явных подтверждённых финансовых записей нет; расчёт не выполнен.")
    elif report.причина_неполноты:
        lines.append(f"⚠️ Расчёт заблокирован: <code>{html.escape(report.причина_неполноты)}</code>.")
    else:
        if report.прибыль < 0:
            result_label = "убыток"
        elif report.прибыль == 0:
            result_label = "безубыточно"
        else:
            result_label = "прибыль"
        lines.extend([
            f"Выручка: <b>{_money(report.выручка)}</b>",
            f"Себестоимость: <b>{_money(report.себестоимость)}</b>",
            f"Комиссии: <b>{_money(report.комиссии)}</b>",
            f"Результат: <b>{result_label} {_money(report.прибыль)}</b>",
            f"Маржа: <b>{'—' if report.маржа is None else f'{report.маржа * 100:.2f}%'} </b>",
            f"Средний чек: <b>{_money(report.средний_чек)}</b>",
        ])
        if report.чистая_прибыль is not None:
            lines.extend([
                f"Возвраты: <b>{_money(report.возвраты)}</b>",
                f"Прочие расходы: <b>{_money(report.расходы)}</b>",
                f"Чистая прибыль: <b>{_money(report.чистая_прибыль)}</b>",
            ])
        else:
            lines.append("Чистая прибыль не подтверждена. Нужны возвраты и расходы по каждой записи.")
        lines.extend(_render_group_lines("Прибыль по товарам", report.по_товарам))
        lines.extend(_render_group_lines("Прибыль по категориям", report.по_категориям))
        lines.extend(_render_group_lines("Прибыль по площадкам", report.по_площадкам))
        lines.extend(_render_group_lines("Прибыль по поставщикам", report.по_поставщикам))
    lines.append("ℹ️ Только чтение: цены, комиссии, заказы и финансовые записи не изменялись.")
    text = "\n".join(lines)
    if len(text) > MAX_FINANCIAL_PREVIEW_CHARS:
        return "⚠️ Финансовый отчёт заблокирован: форматированный результат превышает безопасный размер Telegram-сообщения."
    return text


def build_financial_dashboard_snapshot(
    records: tuple[dict, ...] | list[dict], *, group_limit: int | None = MAX_FINANCIAL_DASHBOARD_GROUP_ROWS,
) -> dict:
    """Return a bounded aggregate view, blocking totals without one explicit currency."""
    if group_limit is not None and (type(group_limit) is not int or not 1 <= group_limit <= MAX_FINANCIAL_RECORDS):
        raise ValueError("Недопустимый лимит финансовых групп")
    if (
        not isinstance(records, (tuple, list))
        or len(records) > MAX_FINANCIAL_RECORDS
        or any(not isinstance(row, dict) for row in records)
    ):
        raise ValueError("financial records are unavailable or invalid")

    report = построить_финансовый_отчёт(records, include_group_details=group_limit is None)
    empty_groups = {"товары": [], "категории": [], "площадки": [], "поставщики": []}
    confirmed = [row for row in records if row.get("confirmed") is True]
    if not confirmed:
        return {
            "статус": "пусто",
            "заказов": 0,
            "валюта": None,
            "выручка": "0",
            "себестоимость": "0",
            "комиссии": "0",
            "прибыль": "0",
            "маржа_процентов": None,
            "средний_чек": None,
            "группы": empty_groups,
            "группы_обрезаны": False,
            "причина": None,
        }

    currencies = []
    for row in confirmed:
        value = row.get("currency")
        if not isinstance(value, str):
            currencies.append(None)
            continue
        currency = value.strip().upper()
        currencies.append(currency if _CURRENCY_CODE_RE.fullmatch(currency) else None)
    unique_currencies = set(currencies)
    if (
        report.причина_неполноты is not None
        or None in unique_currencies
        or len(unique_currencies) != 1
    ):
        return {
            "статус": "нужна_проверка",
            "заказов": report.заказы,
            "валюта": None,
            "выручка": None,
            "себестоимость": None,
            "комиссии": None,
            "прибыль": None,
            "маржа_процентов": None,
            "средний_чек": None,
            "группы": empty_groups,
            "группы_обрезаны": False,
            "причина": "Нужны полные подтверждённые суммы и один трёхбуквенный код валюты во всех записях.",
        }

    def render_groups(groups: dict | None) -> tuple[list[dict], bool]:
        if not groups:
            return [], False
        ordered = sorted(groups.items(), key=lambda item: (-item[1]["profit"], item[0]))
        rows = [
            {
                "название": label if group_limit is None else label[:MAX_FINANCIAL_GROUP_LABEL_CHARS],
                "заказов": int(totals["orders"]),
                "выручка": format(totals["revenue"], "f"),
                "прибыль": format(totals["profit"], "f"),
                **({
                    "себестоимость": format(totals["cost"], "f"),
                    "комиссии": format(totals["commission"], "f"),
                    "возвраты": format(totals["refunds"], "f") if "refunds" in totals else None,
                    "расходы": format(totals["expenses"], "f") if "expenses" in totals else None,
                } if group_limit is None else {}),
                **({"чистая_прибыль": format(totals["net_profit"], "f")} if "net_profit" in totals else {}),
            }
            for label, totals in ordered[:group_limit]
        ]
        return rows, group_limit is not None and len(ordered) > group_limit

    product_groups, product_truncated = render_groups(report.по_товарам)
    category_groups, category_truncated = render_groups(report.по_категориям)
    platform_groups, platform_truncated = render_groups(report.по_площадкам)
    supplier_groups, supplier_truncated = render_groups(report.по_поставщикам)
    margin = None if report.маржа is None else format(report.маржа * 100, ".2f")
    return {
        "статус": "готово",
        "заказов": report.заказы,
        "валюта": next(iter(unique_currencies)),
        "выручка": format(report.выручка, "f"),
        "себестоимость": format(report.себестоимость, "f"),
        "комиссии": format(report.комиссии, "f"),
        "прибыль": format(report.прибыль, "f"),
        "возвраты": None if report.возвраты is None else format(report.возвраты, "f"),
        "расходы": None if report.расходы is None else format(report.расходы, "f"),
        "чистая_прибыль": None if report.чистая_прибыль is None else format(report.чистая_прибыль, "f"),
        "статус_корректировок": report.статус_корректировок,
        "маржа_процентов": margin,
        "средний_чек": None if report.средний_чек is None else format(report.средний_чек, "f"),
        "группы": {
            "товары": product_groups,
            "категории": category_groups,
            "площадки": platform_groups,
            "поставщики": supplier_groups,
        },
        "группы_обрезаны": product_truncated or category_truncated or platform_truncated or supplier_truncated,
        "причина": None,
    }


def build_financial_dashboard_period_snapshot(
    records: tuple[dict, ...] | list[dict],
    period: str,
    *,
    now: datetime | None = None,
    group_limit: int | None = MAX_FINANCIAL_DASHBOARD_GROUP_ROWS,
    include_trend: bool = True,
    currency: str | None = None,
) -> dict:
    """Aggregate a confirmed period only when every confirmed record has a valid event time.

    ``occurred_at`` must be an ISO-8601 timestamp with an explicit UTC offset.
    Legacy all-time summaries remain available without timestamps. A selected
    currency filters confirmed rows without conversion. All confirmed rows must
    have a valid currency, even when they belong to another currency. An invalid
    or unknown selected currency raises ValueError. A currency with no records
    in the selected period produces an empty report. Available currencies refer
    to the period before the currency filter is applied.
    """
    if not isinstance(period, str) or period not in {"all", *_FINANCIAL_PERIOD_DAYS}:
        raise ValueError("unsupported financial period")
    if (
        not isinstance(records, (tuple, list))
        or len(records) > MAX_FINANCIAL_RECORDS
        or any(not isinstance(row, dict) for row in records)
    ):
        raise ValueError("financial records are unavailable or invalid")
    if currency is not None and (not isinstance(currency, str) or not _CURRENCY_CODE_RE.fullmatch(currency)):
        raise ValueError("Недопустимый код валюты отчёта.")

    confirmed = [row for row in records if row.get("confirmed") is True]
    def row_currency(row):
        value = row.get("currency")
        if not isinstance(value, str):
            return None
        value = value.strip().upper()
        return value if _CURRENCY_CODE_RE.fullmatch(value) else None

    currencies = {row_currency(row) for row in confirmed}
    available = sorted(currencies) if None not in currencies else []
    # Нельзя скрывать запись с неизвестной валютой выбором другой валюты.
    if None in currencies:
        result = build_financial_dashboard_snapshot(records, group_limit=group_limit)
        result.update({"период": period, "динамика": [], "доступные_валюты": []})
        return result
    if currency is not None and currency not in currencies:
        raise ValueError("Выбранная валюта отсутствует в подтверждённых записях.")

    if period == "all":
        filtered = records if currency is None else [row for row in confirmed if row_currency(row) == currency]
        result = build_financial_dashboard_snapshot(filtered, group_limit=group_limit)
        result.update({"период": period, "динамика": [], "доступные_валюты": available})
        return result

    if now is None:
        now = datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("financial period reference time must be timezone-aware")
    reference = now.astimezone(timezone.utc)

    selected: list[dict] = []
    period_rows: list[dict] = []
    daily_records: dict[str, list[dict]] = {}
    lower_bound = reference - timedelta(days=_FINANCIAL_PERIOD_DAYS[period])
    for row in confirmed:
        value = row.get("occurred_at")
        if not isinstance(value, str):
            return _financial_period_needs_review(period, len(confirmed))
        try:
            occurred_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return _financial_period_needs_review(period, len(confirmed))
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            return _financial_period_needs_review(period, len(confirmed))
        try:
            occurred_at = occurred_at.astimezone(timezone.utc)
        except (OverflowError, OSError, ValueError):
            return _financial_period_needs_review(period, len(confirmed))
        if occurred_at > reference:
            return _financial_period_needs_review(period, len(confirmed))
        if occurred_at >= lower_bound:
            period_rows.append(row)
            if currency is None or row_currency(row) == currency:
                selected.append(row)
                day = occurred_at.date().isoformat()
                daily_records.setdefault(day, []).append(row)

    available = sorted({row_currency(row) for row in period_rows})
    result = build_financial_dashboard_snapshot(selected, group_limit=group_limit)
    result["период"] = period
    result["динамика"] = []
    result["доступные_валюты"] = available
    if include_trend and result["статус"] == "готово":
        for day in sorted(daily_records):
            daily = build_financial_dashboard_snapshot(daily_records[day])
            if daily["статус"] != "готово":
                result["динамика"] = []
                break
            result["динамика"].append({
                "дата": day,
                "заказов": daily["заказов"],
                "выручка": daily["выручка"],
                "прибыль": daily["прибыль"],
            })
    return result


def _financial_period_needs_review(period: str, confirmed_count: int, available=()) -> dict:
    result = build_financial_dashboard_snapshot([])
    result.update({
        "статус": "нужна_проверка",
        "заказов": confirmed_count,
        "выручка": None,
        "себестоимость": None,
        "комиссии": None,
        "прибыль": None,
        "маржа_процентов": None,
        "средний_чек": None,
        "группы": {"товары": [], "категории": [], "площадки": [], "поставщики": []},
        "причина": "Не удалось подтвердить даты всех финансовых записей для выбранного периода.",
        "период": period,
        "динамика": [],
        "доступные_валюты": list(available),
    })
    return result
