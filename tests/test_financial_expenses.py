from datetime import datetime, timezone
import json

import pytest

from financial_expenses import (
    attach_store_expenses, build_store_expense_summary, format_store_expense_preview, load_financial_expenses,
)

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


def ledger(entries=None, **changes):
    return {"version": 1, "scope": "unallocated", "complete": True, "currency": "RUB", "entries": entries if entries is not None else [
        {"id": "a", "confirmed": True, "amount": "7.5", "occurred_at": "2026-12-15T12:00:00Z"},
        {"id": "b", "confirmed": True, "amount": "2.5", "occurred_at": "2026-10-01T12:00:00Z"},
    ], **changes}


def test_period_and_store_profit_are_explicit_and_do_not_expose_ids():
    summary = build_store_expense_summary(ledger(), "7d", now=NOW)
    assert summary == {"статус": "готово", "сумма": "7.5", "валюта": "RUB", "записей": 1}
    sales = {"статус": "готово", "валюта": "RUB", "чистая_прибыль": "20"}
    result = attach_store_expenses(sales, ledger(), "7d", now=NOW)
    assert result["расходы_магазина"]["чистая_прибыль_магазина"] == "12.5"
    assert "occurred_at" not in repr(result) and "расходы_магазина" not in sales
    assert attach_store_expenses({**sales, "валюта": "USD"}, ledger(), "all", now=NOW)[
        "расходы_магазина"]["чистая_прибыль_магазина"] is None
    assert attach_store_expenses({**sales, "чистая_прибыль": None}, ledger(), "all", now=NOW)[
        "расходы_магазина"]["чистая_прибыль_магазина"] is None


@pytest.mark.parametrize("source", [
    ledger(complete=False), ledger(version=True), ledger(currency="rub"), ledger(scope="allocated"),
    ledger([{"id": "a", "confirmed": False, "amount": "1", "occurred_at": "2026-12-15T00:00:00Z"}]),
    ledger([{"id": "a", "confirmed": True, "amount": "-1", "occurred_at": "2026-12-15T00:00:00Z"}]),
    ledger([{"id": "a", "confirmed": True, "amount": "NaN", "occurred_at": "2026-12-15T00:00:00Z"}]),
    ledger([{"id": "a", "confirmed": True, "amount": "1", "occurred_at": "2026-12-15"}]),
    ledger([{"id": "a", "confirmed": True, "amount": "1", "occurred_at": "2027-01-01T00:00:00Z"}]),
    ledger([{"id": "a", "confirmed": True, "amount": "1", "occurred_at": "2026-12-15T00:00:00Z"}] * 2),
])
def test_incomplete_or_ambiguous_ledgers_never_produce_a_total(source):
    result = build_store_expense_summary(source, "all", now=NOW)
    assert result["статус"] == "нужна_проверка" and result["сумма"] is None


def test_missing_and_confirmed_empty_ledger_are_distinct(tmp_path):
    path = tmp_path / "financial_expenses.json"
    assert load_financial_expenses(path) is None
    assert build_store_expense_summary(None)["статус"] == "недоступно"
    path.write_text(json.dumps(ledger([])), encoding="utf-8")
    assert build_store_expense_summary(load_financial_expenses(path), now=NOW)["сумма"] == "0"
    path.write_text('{"version":1,"version":2}', encoding="utf-8")
    with pytest.raises(ValueError):
        load_financial_expenses(path)
    assert "не подтверждены" in format_store_expense_preview([], None)


def test_store_preview_does_not_double_count_allocated_expenses():
    sales = [{"confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
              "refunds": "5", "expenses": "3", "currency": "RUB"}]
    source = ledger([{"id": "a", "confirmed": True, "amount": "7", "occurred_at": "2026-01-01T00:00:00Z"}])
    assert "Чистая прибыль магазина — 25 RUB" in format_store_expense_preview(sales, source)


def test_admin_report_includes_only_aggregate_store_expenses():
    from admin_assistant import сформировать_отчёт_администратора
    from system_status import собрать_снимок

    sales = [{"confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
              "refunds": "0", "expenses": "3", "currency": "RUB"}]
    source = ledger([{"id": "private-expense-id", "confirmed": True, "amount": "7",
                      "occurred_at": "2026-01-01T00:00:00Z"}])
    report = сформировать_отчёт_администратора(собрать_снимок([]), None,
                                               финансовые_записи=sales, журнал_расходов=source)
    assert "Чистая прибыль магазина — 30 RUB" in repr(report)
    assert "private-expense-id" not in repr(report)


def test_dashboard_reads_local_expenses_without_modifying_files(tmp_path, monkeypatch):
    import threading
    import urllib.request
    from dashboard_local import создать_локальный_сервер

    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    sales = [{"confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
              "refunds": "0", "expenses": "3", "currency": "RUB",
              "occurred_at": "2026-01-01T00:00:00Z"}]
    (tmp_path / "financial_records.json").write_text(json.dumps(sales), encoding="utf-8")
    path = tmp_path / "financial_expenses.json"
    path.write_text(json.dumps(ledger([{"id": "private", "confirmed": True, "amount": "7",
                                       "occurred_at": "2026-01-01T00:00:00Z"}])), encoding="utf-8")
    original = path.read_bytes()
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="expense-test-token-00000000000001")
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/finance",
                                         headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=3) as response:
            data = json.load(response)
        assert data["расходы_магазина"]["чистая_прибыль_магазина"] == "30"
        assert "private" not in json.dumps(data)
        assert path.read_bytes() == original
        path.write_text("{", encoding="utf-8")
        with urllib.request.urlopen(request, timeout=3) as response:
            assert json.load(response)["расходы_магазина"]["статус"] == "нужна_проверка"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_selected_currency_does_not_claim_store_wide_profit():
    snapshot = {"статус": "готово", "валюта": "RUB", "чистая_прибыль": "20",
                "доступные_валюты": ["RUB", "USD"]}
    result = attach_store_expenses(snapshot, ledger(), "7d", now=NOW)
    assert result["расходы_магазина"]["сумма"] == "7.5"
    assert result["расходы_магазина"]["чистая_прибыль_магазина"] is None
