"""Проверка защищённого интерфейса ручной сверки в изолированном деморежиме."""
import json
from http.client import HTTPConnection
from threading import Thread

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


def test_manual_review_demo_http():
    server = создать_демо_сервер(порт=0)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def post(data, auth=True, origin=None):
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + _ДЕМО_ТОКЕН
        if origin:
            headers["Origin"] = origin
        try:
            client.request("POST", "/api/orders/digital-review-staging", json.dumps(data).encode(), headers)
            response = client.getresponse()
            body = response.read()
            return response.status, json.loads(body) if response.status == 200 else None
        finally:
            client.close()

    try:
        for platform, order, lot in (("FunPay", "DEMODIGITAL1", "900004"),
                                     ("Playerok", "DEMO-DIGITAL-2", "demo-item-004")):
            query = {"action": "status", "площадка": platform, "заказ_id": order}
            assert post(query, auth=False)[0] == 401
            assert post(query, origin="http://example.org")[0] == 400
            code, initial = post(query)
            assert code == 200 and initial["отметка"] is None
            save = dict(query, action="save", лот_id=lot, продаж=2,
                        версия=initial["версия"], подтверждение=True)
            assert post(dict(save, подтверждение=False))[0] == 400
            code, result = post(save)
            assert code == 200 and result["отметка"]["количество"] == 6
            assert post(save)[0] == 409
            assert post(query)[1] == result
        assert post({"action": "status", "площадка": "FunPay", "заказ_id": "../x"})[0] == 400
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
