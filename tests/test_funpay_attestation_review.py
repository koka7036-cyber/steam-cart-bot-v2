import threading

import pytest

from services.funpay_attestation_review import (
    проверить_аттестацию_funpay,
    поставщик_проверки_аттестации_funpay,
)
from services.funpay_reviewed_bindings import FunPayReviewedBindings


def payload(status="paid", amount=2, seller=42):
    return {"status": "SUCCESS", "data": {"ABCD": {
        "order_uid": "ABCD", "seller": {"user_id": seller}, "status": status,
        "type_data": {"amount": amount},
    }}}


def attest(store, quantity=2, seller=42):
    store.change({"action": "attest", "order_id": "ABCD", "seller_id": seller,
                  "lot_id": "123", "quantity": quantity, "reference": "review-123",
                  "revision": store.status()["revision"], "confirm": True})


def test_review_does_not_change_history_or_trust_other_seller():
    store = FunPayReviewedBindings()
    attest(store, seller=99)
    before = store.status()
    result = проверить_аттестацию_funpay(payload(), "ABCD", 42, store)
    assert result == {"состояние": "нет_аттестации", "продавец_id": 42, "продаж": 2, "лот_id": None}
    assert store.status() == before
    attest(store)
    assert проверить_аттестацию_funpay(payload(), "ABCD", 42, store)["лот_id"] == "123"
    mismatch = проверить_аттестацию_funpay(payload(amount=3), "ABCD", 42, store)
    assert mismatch["состояние"] == "количество_отличается" and mismatch["лот_id"] is None
    unpaid = проверить_аттестацию_funpay(payload(status="closed"), "ABCD", 42, store)
    assert unpaid["состояние"] == "не_оплачен" and unpaid["продаж"] is None
    with pytest.raises(ValueError):
        проверить_аттестацию_funpay(payload(seller=99), "ABCD", 42, store)


def test_provider_validates_before_read_and_releases_lock_after_error(tmp_path):
    store = FunPayReviewedBindings()
    calls = []
    def read(number, root):
        calls.append((number, root))
        if len(calls) == 1:
            raise OSError("недоступно")
        return payload(), 42
    review = поставщик_проверки_аттестации_funpay(tmp_path, store, read_order=read)
    with pytest.raises(ValueError):
        review("../ABCD")
    assert not calls
    with pytest.raises(OSError):
        review("ABCD")
    assert review("ABCD")["состояние"] == "нет_аттестации"
    assert calls == [("ABCD", tmp_path)] * 2


def test_provider_rejects_concurrent_requests(tmp_path):
    entered, finish = threading.Event(), threading.Event()
    def read(number, root):
        entered.set()
        assert finish.wait(5)
        return None
    review = поставщик_проверки_аттестации_funpay(tmp_path, FunPayReviewedBindings(), read_order=read)
    worker = threading.Thread(target=lambda: review("ABCD"))
    worker.start()
    try:
        assert entered.wait(5)
        with pytest.raises(RuntimeError):
            review("ABCD")
    finally:
        finish.set()
        worker.join(timeout=5)
    assert not worker.is_alive()


def test_default_provider_passes_session_factory_without_network(monkeypatch, tmp_path):
    import services.funpay_attestation_review as review_module
    calls = []
    def read(number, root, *, session_factory):
        calls.append((number, root, session_factory))
        return payload(), 42
    monkeypatch.setattr(review_module, "_прочитать_ответ_заказа_funpay", read)
    review = review_module.поставщик_проверки_аттестации_funpay(tmp_path, FunPayReviewedBindings())
    assert review("ABCD")["состояние"] == "нет_аттестации"
    assert calls == [("ABCD", tmp_path, review_module.Session)]

def test_demo_review_endpoint_requires_auth_and_rejects_query():
    import json
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/funpay/attestation-review/DEMODIGITAL1"
    def get(url, authenticated=True):
        headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН} if authenticated else {}
        return urlopen(Request(url, headers=headers), timeout=5)
    try:
        for url, authenticated, expected in ((base, False, 401), (base + "?extra=1", True, 400),
                                              (base.replace("DEMODIGITAL1", "UNKNOWN1"), True, 404)):
            with pytest.raises(HTTPError) as error:
                get(url, authenticated)
            assert error.value.code == expected
        with get(base) as response:
            result = json.load(response)
        assert result == {"состояние": "нет_аттестации", "продавец_id": 42, "продаж": 2, "лот_id": None}
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
