"""Проверки цифрового просмотра без выдачи и сетевых вызовов."""
import json
from http.client import HTTPConnection
from threading import Thread

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from services.digital_order_review import _read_record, локальная_проверка_цифровых_заказов


def test_local_missing_does_not_create_files(tmp_path):
    review = локальная_проверка_цифровых_заказов(tmp_path, lambda: ())
    assert review.preview("FunPay", "ABCD")["готово"] is False
    assert review.preview("Playerok", "deal-1")["готово"] is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("platform", "identifier"), [
    ("other", "ABCD"), ("FunPay", "../ABCD"), ("FunPay", "abcd"),
    ("Playerok", "../deal"), ("Playerok", ""), ([], "ABCD"),
])
def test_invalid_input_is_rejected(tmp_path, platform, identifier):
    review = локальная_проверка_цифровых_заказов(tmp_path, lambda: ())
    with pytest.raises(ValueError):
        review.preview(platform, identifier)


def test_local_ledger_is_strict_and_read_only(tmp_path):
    path = tmp_path / "funpay_orders.json"
    payload = {"orders": {"fp-order-ABCD": {"funpay_order_number": "ABCD", "status": "awaiting_input"}}}
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    assert _read_record(tmp_path, "FunPay", "ABCD")["status"] == "awaiting_input"
    review = локальная_проверка_цифровых_заказов(tmp_path, lambda: ())
    assert "не подключены" in review.preview("FunPay", "ABCD")["причина"]
    assert path.read_bytes() == before
    path.write_text('{"orders":{},"orders":{}}', encoding="utf-8")
    assert review.preview("FunPay", "ABCD")["готово"] is False


def test_demo_http_auth_and_preview():
    server = создать_демо_сервер(порт=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def get(query, token=None):
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            headers = {"Authorization": "Bearer " + token} if token else {}
            client.request("GET", "/api/orders/digital-review?" + query, headers=headers)
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()
    try:
        assert get("platform=FunPay&order_id=DEMODIGITAL1")[0] == 401
        for platform, number in (("FunPay", "DEMODIGITAL1"), ("Playerok", "DEMO-DIGITAL-2")):
            status, body = get(f"platform={platform}&order_id={number}", _ДЕМО_ТОКЕН)
            assert status == 200
            assert json.loads(body) == {
                "готово": True, "товар_id": "DEMO-KEY-004", "количество": 6,
                "склад": {"доступно": 8, "зарезервировано": 2, "ручная_проверка": 1, "достаточно": True},
            }
        status, body = get("platform=Playerok&order_id=unknown", _ДЕМО_ТОКЕН)
        assert status == 200 and json.loads(body)["готово"] is False
        for query in ("platform=FunPay&order_id=bad", "platform=FunPay&order_id=ABCD&quantity=2",
                      "platform=FunPay&order_id=ABCD&order_id=EFGH"):
            assert get(query, _ДЕМО_ТОКЕН)[0] == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
