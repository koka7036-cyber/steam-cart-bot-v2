"""Подключение локального индекса чатов FunPay и синтетического демо."""

import json

import dashboard_demo
import dashboard_local


def test_local_index_reads_only_explicit_data_directory(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    ledger = data / "funpay_orders.json"
    original = json.dumps({"orders": {"fp-order-AB1234": {
        "key": "fp-order-AB1234", "funpay_order_number": "AB1234", "node_id": "123456789", "updated_at": 100,
    }}}).encode()
    ledger.write_bytes(original)
    captured = {}
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kw: captured.update(kw) or object())
    dashboard_local.создать_локальный_сервер(data, порт=0)
    index = captured["поставщик_индекса_чатов_funpay"]()
    assert index["чаты"][0]["чат_id"] == "123456789"
    assert index["чаты"][0]["заказы"] == ["AB1234"]
    assert ledger.read_bytes() == original


def test_demo_index_matches_synthetic_chat(monkeypatch):
    captured = {}
    monkeypatch.setattr(dashboard_demo, "создать_сервер", lambda *a, **kw: captured.update(kw) or object())
    dashboard_demo.создать_демо_сервер()
    index = captured["поставщик_индекса_чатов_funpay"]()
    chat_id = index["чаты"][0]["чат_id"]
    assert captured["поставщик_чата_funpay"](chat_id)["чат_id"] == chat_id
