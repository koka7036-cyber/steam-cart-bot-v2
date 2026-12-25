"""Проверка защищённого экспорта финансового отчёта."""
import csv
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_local import создать_локальный_сервер


def test_full_csv_requires_auth_and_does_not_modify_ledger(tmp_path):
    records = [
        {"confirmed": True, "revenue": "10", "cost": "4", "commission": "1", "refunds": "0",
         "expenses": "0", "currency": "RUB", "product": f"Товар {i:03}",
         "category": "Категория", "platform": "FunPay", "supplier": "Поставщик",
         "occurred_at": "2026-01-01T10:00:00Z"}
        for i in range(105)
    ]
    ledger = tmp_path / "financial_records.json"
    ledger.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    original = ledger.read_bytes()
    token = "financial-csv-test-token-0123456789-abcdef"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/finance/export.csv"

    def request(query="", auth=True):
        headers = {"Authorization": f"Bearer {token}"} if auth else {}
        return urllib.request.urlopen(urllib.request.Request(base + query, headers=headers), timeout=5)

    try:
        for query, auth, code in (("", False, 401), ("?period=bad", True, 400),
                                  ("?period=7d&period=30d", True, 400)):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(query, auth)
            assert error.value.code == code
        with request("?period=all") as response:
            assert response.headers.get_content_type() == "text/csv"
            text = response.read().decode("utf-8")
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        assert rows and "Товар 000" in text and "Товар 104" in text
        assert ledger.read_bytes() == original
        invalid = [records[0], dict(records[1], currency="USD")]
        ledger.write_text(json.dumps(invalid, ensure_ascii=False), encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as error:
            request("?period=all")
        assert error.value.code == 422
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
