from decimal import Decimal

import pytest

from purchase_seller_filter import ФильтрПродавцов, проверить_продавца


def _filter(allowed=frozenset({"seller-1"}), blocked=frozenset(), minimum=Decimal("4.5")):
    return ФильтрПродавцов(allowed, blocked, minimum)


def test_seller_must_be_allowlisted_and_meet_minimum_rating():
    policy = _filter()
    assert проверить_продавца(policy, "seller-1", Decimal("4.5")).соответствует is True
    low = проверить_продавца(policy, "seller-1", Decimal("4.49"))
    assert (low.соответствует, low.причина) == (False, "рейтинг_ниже_минимума")
    unknown = проверить_продавца(policy, "seller-2", Decimal("5"))
    assert (unknown.соответствует, unknown.причина) == (False, "продавец_не_в_списке")


def test_blacklist_overrides_allowlist_and_empty_allowlist_is_closed():
    policy = _filter(blocked=frozenset({"seller-1"}))
    result = проверить_продавца(policy, "seller-1", Decimal("5"))
    assert (result.соответствует, result.причина) == (False, "продавец_заблокирован")
    assert not проверить_продавца(_filter(allowed=frozenset()), "seller-1", Decimal("5")).соответствует


def test_unknown_rating_does_not_pass_even_at_zero_threshold():
    result = проверить_продавца(_filter(minimum=Decimal("0")), "seller-1", None)
    assert (result.соответствует, result.причина) == (False, "рейтинг_неизвестен")


@pytest.mark.parametrize("rating", [Decimal("-1"), Decimal("NaN"), Decimal("Infinity"), 4.5])
def test_invalid_rating_is_rejected(rating):
    with pytest.raises(ValueError, match="Рейтинг"):
        проверить_продавца(_filter(), "seller-1", rating)


@pytest.mark.parametrize("seller_id", ["", " seller-1", "seller-1 "])
def test_invalid_or_noncanonical_seller_id_is_rejected(seller_id):
    with pytest.raises(ValueError, match="ID продавца"):
        проверить_продавца(_filter(), seller_id, Decimal("5"))


@pytest.mark.parametrize(
    "values",
    [
        {"allowed": {"seller-1"}},
        {"blocked": frozenset({""})},
        {"minimum": Decimal("-1")},
        {"minimum": Decimal("NaN")},
        {"minimum": 4.5},
    ],
)
def test_invalid_policy_is_rejected(values):
    with pytest.raises(ValueError):
        _filter(**values)
