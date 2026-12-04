from decimal import Decimal

from decimal_limits import is_within_monetary_range


def test_monetary_range_accepts_values_at_supported_boundaries():
    assert is_within_monetary_range(Decimal("1e1000"))
    assert is_within_monetary_range(Decimal("1e-1000"))
    assert is_within_monetary_range(Decimal("1234567890123456789012345678"))


def test_monetary_range_rejects_excess_precision():
    assert not is_within_monetary_range(Decimal("12345678901234567890123456789"))
