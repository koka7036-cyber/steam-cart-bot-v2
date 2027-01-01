import pytest

from services.seller_financial_ledger import financial_records_with_ledger, record_confirmed_sale


def sale():
    return dict(platform="FunPay", order_id="order-1", product="product-b", revenue="10",
                cost="2", commission="1", currency="RUB", refunds="0", expenses="0",
                evidence="review-1", confirmed=True)


def test_same_amounts_different_product_is_a_conflict(tmp_path, monkeypatch):
    current = sale()
    legacy = dict(current, product="product-a")
    monkeypatch.setattr("services.seller_financial_ledger.read_confirmed_sales", lambda root: (current,))
    assert financial_records_with_ledger(tmp_path, [current]) == (current,)
    with pytest.raises(ValueError, match="конфликт"):
        financial_records_with_ledger(tmp_path, [legacy])


def test_cannot_record_sale_for_different_legacy_product(tmp_path, monkeypatch):
    current = sale()
    monkeypatch.setattr("financial_preview.load_financial_records", lambda path: [dict(current, product="product-a")])
    data = {key: value for key, value in current.items() if key != "confirmed"}
    with pytest.raises(ValueError, match="другом журнале"):
        record_confirmed_sale(tmp_path, data, confirmed=True)
