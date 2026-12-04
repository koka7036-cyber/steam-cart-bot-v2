"""Focused tests for the generic stock model and inventory adapter."""
import pytest

from inventory_stock_adapter import stock_from_inventory_cache
from stock_model import StockSnapshot


def test_stock_snapshot_preserves_unknown_dimensions():
    stock = StockSnapshot(available_quantity=12)

    assert stock.available_quantity == 12
    assert stock.reserved_quantity is None
    assert stock.sold_quantity is None
    assert stock.total_tracked_quantity is None


def test_stock_snapshot_calculates_total_when_all_components_are_known():
    stock = StockSnapshot(
        available_quantity=7,
        reserved_quantity=2,
        sold_quantity=5,
    )

    assert stock.total_tracked_quantity == 14


def test_stock_thresholds_must_be_ordered():
    with pytest.raises(ValueError):
        StockSnapshot(
            available_quantity=10,
            minimum_quantity=20,
            target_quantity=15,
            maximum_quantity=30,
        )


@pytest.mark.parametrize(
    "minimum,target,maximum",
    [(10, 5, None), (None, 10, 5), (10, None, 5)],
)
def test_stock_thresholds_validate_known_pairs_without_all_values(minimum, target, maximum):
    with pytest.raises(ValueError, match="minimum <= target <= maximum"):
        StockSnapshot(
            available_quantity=3,
            minimum_quantity=minimum,
            target_quantity=target,
            maximum_quantity=maximum,
        )


def test_inventory_adapter_uses_existing_available_counter():
    cache = {"games": {"Game": {"Card": ["1", "2"]}}}

    def existing_counter(cache_data):
        assert cache_data is cache
        return 4, [("Game", 5, 4)]

    stock = stock_from_inventory_cache(
        cache,
        existing_counter,
        reserved_quantity=2,
        sold_quantity=3,
    )

    assert stock.available_quantity == 4
    assert stock.reserved_quantity == 2
    assert stock.sold_quantity == 3


def test_inventory_adapter_applies_explicit_stock_thresholds():
    from stock_thresholds import StockThresholds

    stock = stock_from_inventory_cache(
        {"games": {}},
        lambda _cache: (4, []),
        thresholds=StockThresholds(5, 10, 20),
    )

    assert stock.minimum_quantity == 5
    assert stock.target_quantity == 10
    assert stock.maximum_quantity == 20
