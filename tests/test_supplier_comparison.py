from decimal import Decimal
import pytest
from supplier_comparison import SupplierQuote, compare_supplier_quotes

def q(supplier, price, product="p", currency="RUB", stock=5, risk="0"):
    return SupplierQuote(product, supplier, supplier + "-1", price, currency, stock, risk_score=Decimal(risk))

def test_comparison_orders_only_explicit_eligible_quotes():
    result=compare_supplier_quotes("p", [q("b", 11), q("a", 10), q("missing", 1, stock=None), q("other", 1, product="x")], currency="RUB")
    assert [item.supplier for item in result] == ["a", "b"]

def test_comparison_rejects_unknown_currency_and_risk():
    assert compare_supplier_quotes("p", [q("usd", 1, currency="USD"), q("risky", 1, risk=".9")], currency="RUB", maximum_risk=Decimal(".5")) == ()

def test_quote_validation_is_strict():
    with pytest.raises(ValueError): q("bad", -1)
