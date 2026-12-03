"""Read-only presentation and loading of explicit financial records."""
from __future__ import annotations

import html
import json
from decimal import Decimal
from pathlib import Path

from financial_analytics import построить_финансовый_отчёт

MAX_FINANCIAL_PREVIEW_CHARS = 3900
MAX_FINANCIAL_RECORDS_BYTES = 2 * 1024 * 1024
MAX_FINANCIAL_RECORDS = 10_000
MAX_FINANCIAL_GROUP_ROWS = 3
MAX_FINANCIAL_GROUP_LABEL_CHARS = 48


def load_financial_records(path: str | Path) -> tuple[dict, ...]:
    """Load explicit records; absence is empty, corruption is an error."""
    try:
        with Path(path).open("rb") as records_file:
            contents = records_file.read(MAX_FINANCIAL_RECORDS_BYTES + 1)
    except FileNotFoundError:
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
        )
    if len(ordered) > MAX_FINANCIAL_GROUP_ROWS:
        lines.append(f"Показаны {MAX_FINANCIAL_GROUP_ROWS} из {len(ordered)} групп.")
    return lines


def build_financial_preview(records: tuple[dict, ...] | list[dict]) -> str:
    """Render a report without estimating missing financial values."""
    if not isinstance(records, (tuple, list)) or len(records) > MAX_FINANCIAL_RECORDS:
        return "⚠️ Финансовый отчёт заблокирован: объём записей превышает безопасный лимит."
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
        lines.extend(_render_group_lines("Прибыль по товарам", report.по_товарам))
        lines.extend(_render_group_lines("Прибыль по площадкам", report.по_площадкам))
        lines.extend(_render_group_lines("Прибыль по поставщикам", report.по_поставщикам))
    lines.append("ℹ️ Только чтение: цены, комиссии, заказы и финансовые записи не изменялись.")
    text = "\n".join(lines)
    if len(text) > MAX_FINANCIAL_PREVIEW_CHARS:
        return "⚠️ Финансовый отчёт заблокирован: форматированный результат превышает безопасный размер Telegram-сообщения."
    return text
