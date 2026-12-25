"""Проверки выбора валюты финансового отчёта через локальный API."""
import csv
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_local import создать_локальный_сервер


def test_finance_currency_queries_and_csv(tmp_path):
    base = {"confirmed": True, "cost": "4", "commission": "1", "refunds": "0",
            "expenses": "0", "product": "Тест", "occurred_at": "2026-01-01T10:00:00Z"}
    records = [{**base, "currency": "RUB", "revenue": "10"},
               {**base, "currency": "USD", "revenue": "20"}]
    ledger = tmp_path / "financial_records.json"
    ledger.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    original = ledger.read_bytes()
    token = "financial-currency-test-token-0123456789-abcdef"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base_url = f"http://127.0.0.1:{server.server_port}/api/finance"

    def request(path, auth=True):
        headers = {"Authorization": f"Bearer {token}"} if auth else {}
        return urllib.request.urlopen(urllib.request.Request(base_url + path, headers=headers), timeout=5)

    def rejected(path, code, auth=True):
        with pytest.raises(urllib.error.HTTPError) as error:
            request(path, auth)
        assert error.value.code == code

    try:
        rejected("?currency=USD", 401, False)
        for query in ("?currency=", "?currency=usd", "?currency=USD&currency=RUB",
                      "?currency=USD&extra=1", "?period=bad&currency=USD"):
            rejected(query, 400)
            rejected("/export.csv" + query, 400)
        rejected("?currency=EUR", 422)
        rejected("/export.csv?currency=EUR", 422)
        with request("") as response:
            mixed = json.load(response)
        assert mixed["статус"] == "нужна_проверка"
        assert mixed["доступные_валюты"] == ["RUB", "USD"]
        assert mixed["выручка"] is None
        for currency, revenue in (("RUB", "10"), ("USD", "20")):
            with request("?currency=" + currency) as response:
                report = json.load(response)
            assert report["статус"] == "готово"
            assert report["валюта"] == currency and report["выручка"] == revenue
            assert report["доступные_валюты"] == ["RUB", "USD"]
            with request("/export.csv?period=all&currency=" + currency) as response:
                rows = list(csv.reader(io.StringIO(response.read().decode("utf-8")), delimiter=";"))
            assert rows[1][3] == currency and rows[1][5] == revenue
        assert ledger.read_bytes() == original
        ledger.write_text(json.dumps([records[0], {**records[1], "currency": None}]), encoding="utf-8")
        with request("?currency=RUB") as response:
            invalid = json.load(response)
        assert invalid["статус"] == "нужна_проверка" and invalid["выручка"] is None
        rejected("/export.csv?currency=RUB", 422)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
