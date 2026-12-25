"""Read-only учёт явно подтверждённых нераспределённых расходов магазина."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
import json
import os
from pathlib import Path
import re
import stat

from decimal_limits import MAX_ABS_ADJUSTED_EXPONENT, MAX_SIGNIFICANT_DIGITS, is_within_monetary_range

MAX_EXPENSE_BYTES = 2 * 1024 * 1024
MAX_EXPENSES = 10_000
_PERIODS = {"all": None, "7d": 7, "30d": 30, "90d": 90}
_CURRENCY = re.compile(r"[A-Z]{3}", re.ASCII)


def load_financial_document(path: str | Path) -> dict | None:
    """Прочитать ограниченный локальный финансовый документ без записи."""
    path = Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError("Финансовый документ недоступен") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Финансовый документ должен быть обычным файлом")
    try:
        with path.open("rb") as source:
            opened = os.fstat(source.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                raise ValueError("Финансовый документ изменился при открытии")
            data = source.read(MAX_EXPENSE_BYTES + 1)
    except OSError as exc:
        raise ValueError("Финансовый документ недоступен") from exc
    if len(data) > MAX_EXPENSE_BYTES:
        raise ValueError("Финансовый документ превышает лимит")

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Повторяющийся ключ финансового документа")
            result[key] = value
        return result

    try:
        ledger = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("Финансовый документ повреждён") from exc
    if not isinstance(ledger, dict):
        raise ValueError("Некорректный финансовый документ")
    return ledger


def load_financial_expenses(path: str | Path) -> dict | None:
    """Отсутствующий журнал означает неизвестные расходы."""
    return load_financial_document(path)


def build_store_expense_summary(ledger: dict | None, period: str = "all", *, now: datetime | None = None) -> dict:
    """Суммировать только полный журнал расходов, ещё не включённых в заказы."""
    if not isinstance(period, str) or period not in _PERIODS:
        raise ValueError("Неподдерживаемый период")
    empty = {"статус": "недоступно", "сумма": None, "валюта": None, "записей": None}
    if ledger is None:
        return empty
    review = {**empty, "статус": "нужна_проверка"}
    if (not isinstance(ledger, dict) or type(ledger.get("version")) is not int or ledger["version"] != 1
            or ledger.get("scope") != "unallocated" or ledger.get("complete") is not True
            or not isinstance(ledger.get("currency"), str)
            or not _CURRENCY.fullmatch(ledger["currency"]) or not isinstance(ledger.get("entries"), list)
            or len(ledger["entries"]) > MAX_EXPENSES):
        return review
    reference = now if now is not None else datetime.now(timezone.utc)
    if not isinstance(reference, datetime) or reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("Нужна дата с часовым поясом")
    reference = reference.astimezone(timezone.utc)
    days = _PERIODS[period]
    lower = reference - timedelta(days=days) if days else None
    seen = set()
    amounts = []
    for row in ledger["entries"]:
        if not isinstance(row, dict) or row.get("confirmed") is not True:
            return review
        identity, date, value = row.get("id"), row.get("occurred_at"), row.get("amount")
        if (not isinstance(identity, str) or not 1 <= len(identity) <= 128 or not identity.isprintable()
                or identity != identity.strip()
                or identity in seen or not isinstance(date, str) or len(date) > 40
                or isinstance(value, bool) or not isinstance(value, (str, int, float))
                or (isinstance(value, str) and len(value) > 128)):
            return review
        seen.add(identity)
        try:
            stamp = datetime.fromisoformat(date.replace("Z", "+00:00"))
            amount = Decimal(str(value))
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                return review
            stamp = stamp.astimezone(timezone.utc)
        except (ValueError, InvalidOperation, OverflowError, OSError):
            return review
        if stamp > reference or not is_within_monetary_range(amount) or amount < 0:
            return review
        if lower is None or stamp >= lower:
            amounts.append(amount)
    with localcontext() as context:
        context.prec = 2 * MAX_ABS_ADJUSTED_EXPONENT + MAX_SIGNIFICANT_DIGITS + len(str(len(amounts))) + 4
        total = sum(amounts, Decimal("0")).normalize()
    if not is_within_monetary_range(total):
        return review
    return {"статус": "готово", "сумма": format(total, "f"), "валюта": ledger["currency"], "записей": len(amounts)}


def attach_store_expenses(snapshot: dict, ledger: dict | None, period: str, *, now: datetime | None = None) -> dict:
    """Общие расходы вычитаются один раз и только при совпадении валют."""
    summary = build_store_expense_summary(ledger, period, now=now)
    summary["чистая_прибыль_магазина"] = None
    # Выбор одной валюты не подтверждает общий итог многовалютного магазина.
    if (summary["статус"] == "готово" and snapshot.get("статус") == "готово"
            and len(snapshot.get("доступные_валюты", ())) <= 1
            and snapshot.get("валюта") == summary["валюта"] and snapshot.get("чистая_прибыль") is not None):
        try:
            net = Decimal(snapshot["чистая_прибыль"])
            expense = Decimal(summary["сумма"])
            with localcontext() as context:
                context.prec = 2 * MAX_ABS_ADJUSTED_EXPONENT + MAX_SIGNIFICANT_DIGITS + 8
                result = (net - expense).normalize()
            if is_within_monetary_range(result):
                summary["чистая_прибыль_магазина"] = format(result, "f")
        except (InvalidOperation, TypeError, ValueError):
            pass
    return {**snapshot, "расходы_магазина": summary}


def format_store_expense_preview(records, ledger: dict | None) -> str:
    """Краткая сводка для администратора без идентификаторов записей."""
    from financial_preview import build_financial_dashboard_snapshot

    snapshot = attach_store_expenses(build_financial_dashboard_snapshot(records), ledger, "all")
    summary = snapshot["расходы_магазина"]
    if summary["статус"] != "готово":
        return "Общие расходы магазина не подтверждены."
    if len(summary["сумма"]) > 40 or (summary["чистая_прибыль_магазина"] is not None
                                       and len(summary["чистая_прибыль_магазина"]) > 40):
        return "Общие расходы магазина требуют проверки."
    text = f"Общие расходы магазина — {summary['сумма']} {summary['валюта']}."
    net = summary["чистая_прибыль_магазина"]
    return text + (f" Чистая прибыль магазина — {net} {summary['валюта']}." if net is not None
                   else " Чистая прибыль магазина не подтверждена.")
