"""Полный CSV финансового отчёта без изменения исходных журналов."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO

from financial_expenses import attach_store_expenses
from financial_preview import MAX_FINANCIAL_RECORDS, build_financial_dashboard_period_snapshot

_COLUMNS = (
    "Раздел", "Группа", "Статус", "Валюта", "Заказы", "Выручка", "Себестоимость",
    "Комиссии", "Прибыль после комиссий", "Возвраты", "Прочие расходы",
    "Чистая прибыль", "Общие расходы магазина", "Чистая прибыль магазина",
)


def _text(value: object) -> str:
    """Не давать табличному редактору интерпретировать текст как формулу."""
    text = "" if value is None else str(value)
    stripped = text.lstrip()
    if (stripped and stripped[0] in "=+-@") or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


def _check_records(records) -> None:
    if (not isinstance(records, (list, tuple)) or len(records) > MAX_FINANCIAL_RECORDS
            or any(not isinstance(row, dict) for row in records)):
        raise ValueError("Финансовые записи недоступны или превышают лимит.")
    for row in records:
        if row.get("confirmed") is not True:
            continue
        for key in ("revenue", "cost", "commission", "refunds", "expenses"):
            value = row.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal))
                                      or len(str(value)) > 128):
                raise ValueError("Некорректная сумма финансовой записи.")
        for key in ("product", "category", "platform", "supplier"):
            value = row.get(key)
            if isinstance(value, str) and len(value) > 128:
                raise ValueError("Название финансовой группы превышает лимит.")
            if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > 400:
                raise ValueError("Идентификатор финансовой группы превышает лимит.")


def build_financial_csv(records, ledger, period, *, now=None, currency=None) -> str:
    """Вернуть CSV в UTF-8 без BOM, разделитель — точка с запятой.

    Сводка и группы используют те же расчёты и границы периода, что и панель.
    Неизвестные суммы остаются пустыми. Расходы магазина выводятся отдельно
    в своей валюте и не распределяются по группам.
    """
    _check_records(records)
    reference = datetime.now(timezone.utc) if now is None else now
    if not isinstance(reference, datetime) or reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("Для отчёта нужна дата с часовым поясом.")
    snapshot = build_financial_dashboard_period_snapshot(
        records, period, now=reference, group_limit=None, include_trend=False, currency=currency,
    )
    if snapshot["статус"] not in ("готово", "пусто") or snapshot["группы_обрезаны"]:
        raise ValueError("Финансовый отчёт требует проверки.")
    snapshot = attach_store_expenses(snapshot, ledger, period, now=reference)
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
    writer.writerow(_COLUMNS)

    def write(section, label, status, currency, orders=None, revenue=None, cost=None,
              commission=None, profit=None, refunds=None, expenses=None, net=None,
              store_expenses=None, store_net=None):
        # Денежные значения получены из проверенных Decimal, включая отрицательную прибыль.
        writer.writerow((_text(section), _text(label), _text(status), _text(currency),
                         orders, revenue, cost, commission, profit, refunds, expenses, net,
                         store_expenses, store_net))

    ready = snapshot["статус"] == "готово"
    write("Сводка", period, "Готово" if ready else "Нет подтверждённых заказов",
          snapshot["валюта"], snapshot["заказов"],
          snapshot["выручка"] if ready else None,
          snapshot["себестоимость"] if ready else None,
          snapshot["комиссии"] if ready else None,
          snapshot["прибыль"] if ready else None,
          snapshot.get("возвраты") if ready else None,
          snapshot.get("расходы") if ready else None,
          snapshot.get("чистая_прибыль") if ready else None)
    if ready:
        for dimension in ("товары", "категории", "площадки", "поставщики"):
            for group in snapshot["группы"][dimension]:
                write(dimension.capitalize(), group["название"], "Готово", snapshot["валюта"],
                      group["заказов"], group["выручка"], group.get("себестоимость"),
                      group.get("комиссии"), group["прибыль"], group.get("возвраты"),
                      group.get("расходы"), group.get("чистая_прибыль"))
    store = snapshot["расходы_магазина"]
    status = {"готово": "Готово", "недоступно": "Не подтверждено",
              "нужна_проверка": "Нужна проверка"}[store["статус"]]
    if ready and len(snapshot.get("доступные_валюты", ())) > 1:
        status = "Общий итог магазина для нескольких валют не рассчитан"
    elif ready and store["статус"] == "готово" and store["валюта"] != snapshot["валюта"]:
        status = "Валюта расходов отличается от валюты заказов"
    write("Расходы магазина", "", status, store["валюта"],
          store_expenses=store["сумма"], store_net=store["чистая_прибыль_магазина"])
    return output.getvalue()
