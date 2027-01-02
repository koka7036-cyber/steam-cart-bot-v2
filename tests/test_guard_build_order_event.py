import pytest

from integrations.funpay_cardinal.steam_cart_bridge import build_order_event


@pytest.mark.parametrize('count', [False, 0.9])
def test_rejects_count_that_would_become_zero(count):
    with pytest.raises(ValueError, match='^invalid event values$'):
        build_order_event('ABC123', 0, None, count)


@pytest.mark.parametrize('value', [False, True, 0.0, 0.9, 1.0, 1.9, None, '', '+1', ' 1', '1_0', '١'])
def test_rejects_invalid_numeric_inputs(value):
    with pytest.raises(ValueError, match='^invalid event values$'):
        build_order_event('ABC123', value, None, 0)
    with pytest.raises(ValueError, match='^invalid event values$'):
        build_order_event('ABC123', 12, '101', value)


@pytest.mark.parametrize('subcategory, count, lot', [
    (0, 0, None), ('0', '0', None), (12, 1, '101'),
    ('012', '01', '101'), (12, 10000, None), ('12', '10000', None),
])
def test_accepts_integers_and_ascii_digits(subcategory, count, lot):
    event = build_order_event('ABC123', subcategory, lot, count, created_at=123.9)
    assert type(event['subcategory_id']) is int
    assert type(event['candidate_count']) is int
    assert event['subcategory_id'] == int(subcategory)
    assert event['candidate_count'] == int(count)
    assert event['lot_id'] == lot
    assert event['created_at'] == 123


@pytest.mark.parametrize('subcategory, count', [(-1, 0), (12, -1), (12, 10001), ('12', '10001')])
def test_rejects_out_of_range_values(subcategory, count):
    with pytest.raises(ValueError, match='^invalid event values$'):
        build_order_event('ABC123', subcategory, None, count)


@pytest.mark.parametrize('count, lot', [(0, '101'), (1, None), ('1', None), (2, '101')])
def test_requires_lot_exactly_for_unique_match(count, lot):
    with pytest.raises(ValueError, match='^lot id must exist only for a unique match$'):
        build_order_event('ABC123', 12, lot, count)
