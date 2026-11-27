"""Read-only presentation and loading of explicit financial records."""
from __future__ import annotations

import html
import json
from decimal import Decimal
from pathlib import Path

from financial_analytics import построить_финансовый_отчёт


def load_financial_records(path: str | Path) -> tuple[dict, ...]:
    """Load explicit records; absence is empty, corruption is an error."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("financial records are unavailable or corrupted") from exc
    if not isinstance(raw, list) or any(not isinstance(row, dict) for row in raw):
        raise ValueError("financial records must be a list of objects")
    return tuple(raw)


def _money(value: Decimal | None) -> str:
    return "—" if value is None else format(value, "f")


def build_financial_preview(records: tuple[dict, ...] | list[dict]) -> str:
    """Render a report without estimating missing financial values."""
    report = построить_финансовый_отчёт(records)
    lines = ["💼 <b>Финансовый отчёт</b>", f"Подтверждённых записей: <b>{report.заказы}</b>"]
    if report.заказы == 0:
        lines.append("⚠️ Явных подтверждённых финансовых записей нет; расчёт не выполнен.")
    elif report.причина_неполноты:
        lines.append(f"⚠️ Расчёт заблокирован: <code>{html.escape(report.причина_неполноты)}</code>.")
    else:
        lines.extend([
            f"Выручка: <b>{_money(report.выручка)}</b>",
            f"Себестоимость: <b>{_money(report.себестоимость)}</b>",
            f"Комиссии: <b>{_money(report.комиссии)}</b>",
            f"Прибыль: <b>{_money(report.прибыль)}</b>",
            f"Маржа: <b>{'—' if report.маржа is None else f'{report.маржа * 100:.2f}%'} </b>",
            f"Средний чек: <b>{_money(report.средний_чек)}</b>",
        ])
    lines.append("ℹ️ Read-only: цены, комиссии, заказы и финансовые записи не изменялись.")
    return "\n".join(lines)