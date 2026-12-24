import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from integrations.funpay_cardinal.steam_cart_bridge import build_order_event
from product_model import Product
from product_catalog import save_catalog
from services.funpay_candidate_preview import прочитать_кандидата_funpay


def test_local_candidate_requires_matching_sources_and_never_writes(tmp_path):
    product = Product("cards", "cards", "Cards", "local", "src", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    record = {"funpay_order_number": "ABC123", "status": "awaiting_input", "sets_per_item": 5}
    ledger = tmp_path / "funpay_orders.json"
    ledger.write_text(json.dumps({"orders": {"fp-order-ABC123": record}}), encoding="utf-8")
    inbox = tmp_path / "funpay_cardinal_inbox"
    inbox.mkdir()
    event_path = inbox / "ABC123.json"
    event_path.write_text(json.dumps(build_order_event("ABC123", 12, 101, 1, created_at=123)), encoding="utf-8")
    before = (ledger.read_bytes(), event_path.read_bytes())
    assert прочитать_кандидата_funpay(tmp_path, "ABC123", [product]) == {
        "статус": "кандидат", "товар_id": "cards", "наборов": 5,
    }
    assert прочитать_кандидата_funpay(tmp_path, "ABC123", [product, product]) == {
        "статус": "не_подтверждено", "причина": "product_conflict",
    }
    assert (ledger.read_bytes(), event_path.read_bytes()) == before
    with pytest.raises(ValueError):
        прочитать_кандидата_funpay(tmp_path, "../ABC123", [product])
    event_path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        прочитать_кандидата_funpay(tmp_path, "ABC123", [product])


def test_candidate_endpoint_requires_authorization():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/funpay/candidate/DEMO1001"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=5)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response)["статус"] == "кандидат"
        request = urllib.request.Request(url + "?path=other", headers={"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"})
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=5)
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_local_dashboard_uses_only_local_candidate_sources(tmp_path):
    product = Product("cards", "cards", "Cards", "local", "src", 10, 20, "RUB", 4,
                      "steam_trade", "low", "101", 5)
    save_catalog(tmp_path / "products.json", [product])
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABC123": {"funpay_order_number": "ABC123", "status": "awaiting_input", "sets_per_item": 5},
    }}), encoding="utf-8")
    inbox = tmp_path / "funpay_cardinal_inbox"
    inbox.mkdir()
    (inbox / "ABC123.json").write_text(
        json.dumps(build_order_event("ABC123", 12, 101, 1, created_at=123)), encoding="utf-8",
    )
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/funpay/candidate/ABC123",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response)["товар_id"] == "cards"
        assert not (tmp_path / "trading_core.sqlite3").exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
