import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager

import pytest

import dashboard_demo


class FakeModel:
    def select(self, task, question, choices):
        return choices[0][0]


@contextmanager
def demo_server(monkeypatch, provider=None):
    original = dashboard_demo.создать_сервер
    def create(*args, **kwargs):
        return original(*args, **kwargs, локальный_ии=provider)
    monkeypatch.setattr(dashboard_demo, "создать_сервер", create)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def request(base, path, body=None, authorized=True):
    headers = {"Authorization": f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"} if authorized else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=3) as response:
        return json.load(response)


def test_approved_faq_and_admin_report_are_read_only(monkeypatch):
    with demo_server(monkeypatch, FakeModel()) as base:
        body = {"товар_id": "DEMO-CARD-001", "вопрос": "Как получить товар?", "источник": "approved", "язык": "ru"}
        result = request(base, "/api/catalog/faq-preview", body)
        assert result["ответ"].startswith("ДЕМО:") and result["не_отправлено"]
        body.update(вопрос="How do I receive the item?", язык="en")
        assert request(base, "/api/catalog/faq-preview", body)["ответ"].startswith("DEMO:")
        body.update(вопрос="Какой возврат?", источник="approved", язык="ru")
        assert request(base, "/api/catalog/faq-preview", body)["требуется_оператор"]
        body.update(источник="local_ai")
        assert request(base, "/api/catalog/faq-preview", body)["не_отправлено"]
        report = request(base, "/api/admin/diagnostics?mode=local_ai")
        assert isinstance(report["советы"], list) and report["журналы_доступны"]
        assert request(base, "/api/catalog/ai-recommend", {"вопрос": "Нужна карта"})["название"]
        for path, data in (("/api/admin/diagnostics", None), ("/api/catalog/ai-recommend", {"вопрос": "тест"})):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, path, data, authorized=False)
            assert error.value.code == 401


def test_review_queue_api_is_authenticated_scoped_and_read_only(monkeypatch):
    with demo_server(monkeypatch) as base:
        for source in ("funpay", "playerok"):
            result = request(base, f"/api/queues/{source}/review")
            assert result["события"][0]["заказ"] == ("DEMO1001" if source == "funpay" else "DEMO-READY-3001")
            assert set(result["события"][0]) == {"номер", "заказ", "тип", "попытки", "причина"}
            assert result["события"][0]["причина"] == ("retry_exhausted" if source == "funpay" else "identity_mismatch")
        for path, authorized, code in (
            ("/api/queues/funpay/review", False, 401),
            ("/api/queues/funpay/review?before=0", True, 400),
            ("/api/queues/funpay/review?before=1&before=2", True, 400),
        ):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, path, authorized=authorized)
            assert error.value.code == code


def test_queue_events_api_validates_scope_and_filters(monkeypatch):
    with demo_server(monkeypatch) as base:
        for source in ("funpay", "playerok"):
            all_rows = request(base, f"/api/queues/{source}/events?state=all")["события"]
            assert {row["состояние"] for row in all_rows} == {
                "ready", "delayed", "processing", "manual_review", "processed",
            }
            for state in ("ready", "delayed", "manual_review", "processed", "expired", "unknown_lease"):
                rows = request(base, f"/api/queues/{source}/events?state={state}")["события"]
                assert len(rows) == 1
                if state in ("expired", "unknown_lease"):
                    assert rows[0]["состояние"] == "processing" and rows[0]["аренда"] == state
                else:
                    assert rows[0]["состояние"] == state
            assert len(request(base, f"/api/queues/{source}/events?state=processing")["события"]) == 3
        for query in ("", "state=pending", "state=all&before=0", "state=all&state=ready",
                      "state=all&before=9999999999999999999"):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, "/api/queues/funpay/events?" + query)
            assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request(base, "/api/queues/funpay/events?state=all", authorized=False)
        assert error.value.code == 401


def test_supplier_report_is_authenticated_and_validates_quantity(monkeypatch):
    with demo_server(monkeypatch) as base:
        report = request(base, "/api/suppliers/report?quantity=3")
        assert report["количество"] == 3 and len(report["строки"]) == 2
        assert any(row["рекомендован"] for row in report["строки"])
        assert any(row["состояние"] == "Недостаточно товара" for row in report["строки"])
        for query in ("quantity=0", "quantity=10001", "quantity=1&quantity=2", "quantity=-1"):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, "/api/suppliers/report?" + query)
            assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request(base, "/api/suppliers/report", authorized=False)
        assert error.value.code == 401


def test_catalog_draft_language_is_validated_and_legacy_requests_still_work(monkeypatch):
    with demo_server(monkeypatch) as base:
        body = {"товар_id": "DEMO-CARD-001", "вопрос": "How much does it cost?"}
        legacy = request(base, "/api/catalog/faq-preview", body)
        assert legacy["ответ"].startswith("В локальном каталоге")
        explicit = {**body, "источник": "catalog", "язык": "en"}
        result = request(base, "/api/catalog/faq-preview", explicit)
        assert result["ответ"].startswith("The local catalog lists the price")
        assert result["не_отправлено"] and not result["требуется_оператор"]
        result = request(base, "/api/catalog/faq-preview", {**explicit, "вопрос": "Is it in stock?"})
        assert result["ответ"] is None and result["требуется_оператор"]
        for invalid in ({**explicit, "язык": "de"}, {**explicit, "источник": "unknown"},
                        {**body, "язык": "en"}, {**explicit, "extra": True}):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, "/api/catalog/faq-preview", invalid)
            assert error.value.code == 400


def test_local_model_is_unavailable_without_opt_in(monkeypatch):
    with demo_server(monkeypatch) as base:
        for path, data in (("/api/admin/diagnostics?mode=local_ai", None),
                           ("/api/catalog/ai-recommend", {"вопрос": "тест"})):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, path, data)
            assert error.value.code == 503


def test_admin_questions_are_authenticated_bounded_and_read_only(monkeypatch):
    with demo_server(monkeypatch) as base:
        body = {"вопрос": "Что с очередью?", "источник": "rules"}
        result = request(base, "/api/admin/question", body)
        assert result["темы"] == ["очередь"]
        assert all(item["тема"] == "очередь" for item in result["факты"])
        for data, authorized, status in (
            (body, False, 401),
            ({**body, "вопрос": "x" * 501}, True, 400),
            ({**body, "источник": "local_ai"}, True, 503),
            ({**body, "extra": True}, True, 400),
        ):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, "/api/admin/question", data, authorized=authorized)
            assert error.value.code == status


def test_local_knowledge_is_read_only_and_invalid_file_fails_closed(tmp_path, monkeypatch):
    from decimal import Decimal
    from dashboard_local import создать_локальный_сервер
    from product_catalog import save_catalog
    from product_model import Product

    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    product = Product("p1", "Категория", "Товар", "manual", "p1", Decimal(1), Decimal(2), "RUB", 1, "manual", "low")
    save_catalog(tmp_path / "products.json", [product])
    faq = tmp_path / "buyer_faq.json"
    faq.write_text(json.dumps({"version": 1, "entries": [{"id": "delivery", "product_id": "p1", "approved": True,
        "questions": {"ru": ["Как получить?"]}, "answers": {"ru": "Ответ оператора"}}]}, ensure_ascii=False), encoding="utf-8")
    original = faq.read_bytes()
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="assistant-local-test-token-00000001")
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/api/catalog/faq-preview"
        body = json.dumps({"товар_id": "p1", "вопрос": "Как получить?", "источник": "approved", "язык": "ru"}).encode()
        req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as response:
            assert json.load(response)["ответ"] == "Ответ оператора"
        assert faq.read_bytes() == original
        faq.write_text("{", encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(req, timeout=3)
        assert error.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_admin_financial_period_report_and_questions(monkeypatch):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    records = [{"confirmed": True, "revenue": "100", "cost": "50", "commission": "10",
                "refunds": "0", "expenses": "0", "currency": "RUB",
                "occurred_at": (now - timedelta(days=age)).isoformat()} for age in (1, 20)]
    ledger = {"version": 1, "scope": "unallocated", "complete": True, "currency": "RUB",
              "entries": [{"id": str(age), "confirmed": True, "amount": "5",
                           "occurred_at": (now - timedelta(days=age)).isoformat()} for age in (1, 20)]}
    original = dashboard_demo.создать_сервер
    def create(*args, **kwargs):
        kwargs.update(поставщик_финансовых_записей=lambda: records,
                      поставщик_расходов_магазина=lambda: ledger)
        return original(*args, **kwargs)
    monkeypatch.setattr(dashboard_demo, "создать_сервер", create)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        week = request(base, "/api/admin/diagnostics?period=7d")
        all_time = request(base, "/api/admin/diagnostics")
        assert week["период"] == "7d" and all_time["период"] == "all"
        assert week["финансы_статус"] == week["расходы_статус"] == "готово"
        assert any("заказов — 1" in f["текст"] for f in week["факты"])
        assert any("заказов — 2" in f["текст"] for f in all_time["факты"])
        assert any("прибыль магазина — 35" in f["текст"] for f in week["факты"])
        answer = request(base, "/api/admin/question", {"вопрос": "Какая прибыль?", "источник": "rules", "период": "7d"})
        assert any("заказов — 1" in f["текст"] for f in answer["факты"])
        records[0]["occurred_at"] = None
        invalid = request(base, "/api/admin/diagnostics?period=7d")
        assert invalid["финансы_статус"] == "нужна_проверка"
        assert not any("Подтверждённых заказов" in f["текст"] for f in invalid["факты"])
        for path, body in (("/api/admin/diagnostics?period=bad", None),
                           ("/api/admin/diagnostics?period=7d&period=all", None),
                           ("/api/admin/question", {"вопрос": "Прибыль?", "источник": "rules", "период": "bad"})):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, path, body)
            assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request(base, "/api/admin/diagnostics?period=7d", authorized=False)
        assert error.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_admin_platform_queue_question_excludes_other_platform(monkeypatch):
    with demo_server(monkeypatch) as base:
        result = request(base, "/api/admin/question", {"вопрос": "Что с очередью FunPay?", "источник": "rules"})
        queue = [f["текст"] for f in result["факты"] if f["тема"] == "очередь"]
        assert queue and all(text.startswith("FunPay ·") for text in queue)
        assert any("Аренд истекло — 1" in text for text in queue)
        assert any(s["тема"] == "очередь" and "истекло аренд" in s["наблюдение"] for s in result["советы"])
        assert "Playerok" not in repr(result)

def test_buyer_auto_uses_configured_model_and_falls_back_only_when_unconfigured(monkeypatch):
    class RecordingModel:
        def __init__(self):
            self.calls = []

        def select(self, task, question, choices):
            self.calls.append((task, question))
            return choices[0][0]

    model = RecordingModel()
    body = {"товар_id": "DEMO-CARD-001", "вопрос": "Как получить товар?", "источник": "auto", "язык": "ru"}
    with monkeypatch.context() as scoped:
        with demo_server(scoped, model) as base:
            result = request(base, "/api/catalog/faq-preview", body)
            assert result["ответ"].startswith("ДЕМО:")
            assert "Локальная модель" in result["сообщение"]
            assert result["не_отправлено"] is True
            assert model.calls == [("buyer", "Как получить товар?")]

    with demo_server(monkeypatch) as base:
        result = request(base, "/api/catalog/faq-preview", body)
        assert result["ответ"].startswith("ДЕМО:")
        assert "утверждённой базы" in result["сообщение"]
        body["вопрос"] = "Сколько стоит?"
        result = request(base, "/api/catalog/faq-preview", body)
        assert "локального каталога" in result["сообщение"]
        body["вопрос"] = "Неизвестный сложный вопрос"
        assert request(base, "/api/catalog/faq-preview", body)["требуется_оператор"] is True


def test_buyer_auto_does_not_fall_back_when_model_fails(monkeypatch):
    class FailedModel:
        def select(self, *args):
            raise TimeoutError()

    with demo_server(monkeypatch, FailedModel()) as base:
        body = {"товар_id": "DEMO-CARD-001", "вопрос": "Как получить товар?", "источник": "auto", "язык": "ru"}
        result = request(base, "/api/catalog/faq-preview", body)
        assert result["ответ"] is None
        assert result["требуется_оператор"] is True
        assert result["не_отправлено"] is True
