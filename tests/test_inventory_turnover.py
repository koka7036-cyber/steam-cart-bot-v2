from datetime import datetime, timedelta, timezone
import json
from decimal import Inexact, Rounded, ROUND_UP, localcontext

import pytest

from inventory_turnover import build_inventory_turnover, load_turnover_inputs

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)


def valuations():
    return {
        "version": 1, "scope": "store", "valuation": "cost", "sales_complete": True, "currency": "RUB",
        "coverage_start": "2026-09-01", "coverage_end": "2026-12-15",
        "values": [{"date": (NOW.date() - timedelta(days=i)).isoformat(), "confirmed": True, "amount": "100"}
                   for i in range(1, 8)],
    }


def sale(cost="70", **changes):
    return {"confirmed": True, "cost": cost, "currency": "RUB", "occurred_at": "2026-12-15T12:00:00Z", **changes}


def test_turnover_uses_closed_utc_days_and_matching_costs():
    result = build_inventory_turnover([
        sale(), sale("999", occurred_at="2026-12-16T00:00:00Z"),
        sale("999", occurred_at="2026-12-08T23:59:59Z"), sale("999", confirmed=False),
    ], valuations(), "7d", now=NOW)
    assert result["статус"] == "готово"
    assert result["начало"] == "2026-12-09" and result["конец"] == "2026-12-15"
    assert result["себестоимость_продаж"] == "70"
    assert result["средний_остаток"] == "100.00"
    assert result["оборотов"] == "0.7000" and result["дней_в_запасе"] == "10.00"


def test_zero_sales_and_zero_inventory_are_distinct():
    result = build_inventory_turnover([], valuations(), "7d", now=NOW)
    assert result["оборотов"] == "0.0000" and result["дней_в_запасе"] is None
    source = valuations()
    for row in source["values"]:
        row["amount"] = "0"
    assert build_inventory_turnover([sale()], source, "7d", now=NOW)["статус"] == "неопределено"
    assert build_inventory_turnover([], None, "7d", now=NOW)["статус"] == "недоступно"


@pytest.mark.parametrize("change", ["coverage", "missing_day", "duplicate", "unconfirmed", "currency",
                                     "cost", "date", "sales_complete", "valuation", "negative"])
def test_turnover_withholds_unconfirmed_metrics(change):
    source, sales = valuations(), [sale()]
    if change == "coverage":
        source["coverage_start"] = "2026-12-10"
    elif change == "missing_day":
        source["values"].pop()
    elif change == "duplicate":
        source["values"].append(source["values"][0])
    elif change == "unconfirmed":
        source["values"][0]["confirmed"] = False
    elif change == "currency":
        sales[0]["currency"] = "USD"
    elif change == "cost":
        sales[0]["cost"] = None
    elif change == "date":
        sales[0]["occurred_at"] = None
    elif change == "sales_complete":
        source["sales_complete"] = False
    elif change == "valuation":
        source["valuation"] = "retail"
    elif change == "negative":
        source["values"][0]["amount"] = "-1"
    result = build_inventory_turnover(sales, source, "7d", now=NOW)
    assert result["статус"] == "нужна_проверка" and result["оборотов"] is None


def test_turnover_requires_a_real_sales_file(tmp_path):
    (tmp_path / "inventory_valuations.json").write_text(json.dumps(valuations()), encoding="utf-8")
    assert load_turnover_inputs(tmp_path) is None
    (tmp_path / "financial_records.json").write_text("[]", encoding="utf-8")
    records, source = load_turnover_inputs(tmp_path)
    assert records == () and source["scope"] == "store"


def test_turnover_rejects_unsupported_period_and_naive_time():
    with pytest.raises(ValueError):
        build_inventory_turnover([], valuations(), "all", now=NOW)
    with pytest.raises(ValueError):
        build_inventory_turnover([], valuations(), "7d", now=NOW.replace(tzinfo=None))


def test_turnover_is_independent_of_callers_decimal_context():
    source = valuations()
    source["values"][0]["amount"] = "101"
    expected = build_inventory_turnover([sale("13")], source, "7d", now=NOW)
    with localcontext() as context:
        context.prec = 6
        context.rounding = ROUND_UP
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        assert build_inventory_turnover([sale("13")], source, "7d", now=NOW) == expected


def test_local_dashboard_turnover_is_authenticated_and_read_only(tmp_path, monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    from dashboard_local import создать_локальный_сервер

    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    today = datetime.now(timezone.utc).date()
    source = valuations()
    source.update(coverage_start=(today - timedelta(days=7)).isoformat(),
                  coverage_end=(today - timedelta(days=1)).isoformat(),
                  values=[{"date": (today - timedelta(days=i)).isoformat(), "confirmed": True, "amount": "100"}
                          for i in range(1, 8)])
    valuation_path = tmp_path / "inventory_valuations.json"
    valuation_path.write_text(json.dumps(source), encoding="utf-8")
    sales_path = tmp_path / "financial_records.json"
    sales_path.write_text(json.dumps([sale(occurred_at=(today - timedelta(days=1)).isoformat() + "T12:00:00Z")]), encoding="utf-8")
    before = (valuation_path.read_bytes(), sales_path.read_bytes())
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="turnover-test-token-0000000000000001")
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/finance/turnover"

    def request(query, authorized=True):
        headers = {"Authorization": f"Bearer {token}"} if authorized else {}
        return urllib.request.urlopen(urllib.request.Request(base + query, headers=headers), timeout=5)

    try:
        for query, authorized, code in (("?period=7d", False, 401), ("?period=all", True, 400),
                                         ("?period=7d&period=30d", True, 400)):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(query, authorized)
            assert error.value.code == code
        with request("?period=7d") as response:
            result = json.load(response)
        assert result["оборотов"] == "0.7000" and "occurred_at" not in result
        assert (valuation_path.read_bytes(), sales_path.read_bytes()) == before
        valuation_path.write_text("{broken", encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as error:
            request("?period=7d")
        assert error.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
