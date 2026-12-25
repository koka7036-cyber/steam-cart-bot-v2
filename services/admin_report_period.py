"""Выбор финансовых данных для отчёта администратора без изменения источников."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from financial_expenses import build_store_expense_summary
from financial_preview import MAX_FINANCIAL_RECORDS, _FINANCIAL_PERIOD_DAYS


@dataclass(frozen=True)
class AdminFinancialPeriod:
    period: str
    records: tuple[dict, ...] | None
    ledger: dict | None
    records_status: str
    ledger_status: str


def _utc_stamp(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) > 128:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            return None
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def select_admin_financial_period(
    records, ledger, period: str, *, now: datetime | None = None,
) -> AdminFinancialPeriod:
    """Выбрать подтверждённые записи и полный журнал расходов для периода.

    Границы совпадают с финансовой панелью. Для ограниченного периода
    неизвестная или будущая дата любого подтверждённого заказа блокирует
    выбор всех заказов. Для всех дат старые заказы без даты допустимы.
    Журнал расходов проверяется целиком до фильтрации, даже для периода all.
    Состояния заказов и расходов независимы. Источники не изменяются.
    """
    if not isinstance(period, str) or period not in {"all", *_FINANCIAL_PERIOD_DAYS}:
        raise ValueError("Неподдерживаемый период")
    reference = datetime.now(timezone.utc) if now is None else now
    if not isinstance(reference, datetime) or reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("Нужна дата с часовым поясом")
    reference = reference.astimezone(timezone.utc)
    days = _FINANCIAL_PERIOD_DAYS.get(period)
    lower = reference - timedelta(days=days) if days is not None else None

    selected = None
    records_status = "недоступно" if records is None else "нужна_проверка"
    if (isinstance(records, (tuple, list)) and len(records) <= MAX_FINANCIAL_RECORDS
            and all(isinstance(row, dict) for row in records)):
        candidates = [row for row in records if row.get("confirmed") is True]
        filtered = []
        for row in candidates:
            if lower is not None:
                stamp = _utc_stamp(row.get("occurred_at"))
                if stamp is None or stamp > reference:
                    break
                if stamp < lower:
                    continue
            filtered.append(dict(row))
        else:
            selected = tuple(filtered)
            records_status = "готово"

    expense_summary = build_store_expense_summary(ledger, period, now=reference)
    ledger_status = expense_summary["статус"]
    selected_ledger = None
    if ledger_status == "готово":
        # Весь журнал уже проверен, включая даты вне выбранного периода.
        entries = [dict(row) for row in ledger["entries"]
                   if lower is None or _utc_stamp(row["occurred_at"]) >= lower]
        selected_ledger = {**ledger, "entries": entries}

    return AdminFinancialPeriod(period, selected, selected_ledger, records_status, ledger_status)
