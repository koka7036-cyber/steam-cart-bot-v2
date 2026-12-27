"""Явная цифровая сверка панели без обращения к сети."""
import json

import pytest

import services.funpay_order_reader as reader
from dashboard_local import _digital_order_review
from product_model import Product


@pytest.fixture
def setup_review(tmp_path, monkeypatch):
    record = tmp_path / "funpay_orders.json"
    record.write_text(json.dumps({"orders": {
        "fp-order-ABCD": {"funpay_order_number": "ABCD", "status": "awaiting_input"},
    }}), encoding="utf-8")
    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, funpay_lot_id="456",
                      funpay_units_per_item=3)
    calls = []
    row = {"order_uid": "ABCD", "status": "paid", "seller": {"user_id": 42},
           "type_data": {"amount": "2", "offer_id": 456, "secrets": ["synthetic-private"]}}

    def read(order_id, root, *, session_factory):
        calls.append((order_id, root))
        return {"status": "SUCCESS", "data": {"ABCD": row}}, 42

    monkeypatch.setattr(reader, "_прочитать_ответ_заказа_funpay", read)
    review = _digital_order_review(tmp_path, lambda: (product,))
    return review, row, calls, record


def test_explicit_preview_marks_unverified_lot_as_candidate_without_writes(setup_review):
    review, row, calls, record = setup_review
    original = record.read_bytes()
    def forbidden_stock(_):
        raise AssertionError("Остаток кандидата не должен проверяться как подтверждённый")
    review.read_stock = forbidden_stock
    assert calls == []
    result = review.preview("FunPay", "ABCD")
    assert result["готово"] is False
    assert "не подтверждена" in result["причина"]
    assert result["кандидат"] == {"товар_id": "key-1", "количество": 6}
    assert "склад" not in result
    assert calls == [("ABCD", record.parent)]
    assert record.read_bytes() == original
    assert "synthetic-private" not in repr(result)
    assert list(record.parent.iterdir()) == [record]


@pytest.mark.parametrize("offer_id", [None, False, "0456", "４５６", 789])
def test_unconfirmed_or_unbound_lot_fails_closed(setup_review, offer_id):
    review, row, calls, record = setup_review
    row["type_data"]["offer_id"] = offer_id
    original = record.read_bytes()
    result = review.preview("FunPay", "ABCD")
    assert result["готово"] is False
    assert record.read_bytes() == original


def test_unpaid_order_cannot_be_projected(setup_review):
    review, row, calls, record = setup_review
    row["status"] = "refunded"
    assert review.preview("FunPay", "ABCD")["готово"] is False


def test_local_conflict_and_missing_order_do_not_query_funpay(setup_review):
    review, row, calls, record = setup_review
    assert review.preview("FunPay", "EFGH")["готово"] is False
    data = json.loads(record.read_text(encoding="utf-8"))
    data["orders"]["fp-order-ABCD"]["reservation"] = {"id": "test"}
    record.write_text(json.dumps(data), encoding="utf-8")
    assert review.preview("FunPay", "ABCD")["готово"] is False
    assert calls == []
