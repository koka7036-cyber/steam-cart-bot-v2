"""Focused tests for universal stock threshold configuration."""
import pytest

from stock_thresholds import StockThresholds, stock_thresholds_from_config


def test_stock_thresholds_validate_order():
    thresholds = StockThresholds(
        minimum_quantity=5,
        target_quantity=10,
        maximum_quantity=20,
    )

    assert thresholds.minimum_quantity == 5
    assert thresholds.target_quantity == 10
    assert thresholds.maximum_quantity == 20


def test_stock_thresholds_reject_invalid_order():
    with pytest.raises(ValueError):
        StockThresholds(
            minimum_quantity=10,
            target_quantity=5,
            maximum_quantity=20,
        )


def test_missing_product_has_no_implicit_thresholds():
    config = {"products": {}}

    assert stock_thresholds_from_config(config, "steam-card-1") is None


def test_product_thresholds_are_loaded_explicitly():
    config = {
        "products": {
            "steam-card-1": {
                "minimum_quantity": 5,
                "target_quantity": 10,
                "maximum_quantity": 20,
            }
        }
    }

    thresholds = stock_thresholds_from_config(config, "steam-card-1")

    assert thresholds == StockThresholds(5, 10, 20)


def test_padded_product_id_is_rejected_by_threshold_resolver():
    config = {
        "products": {
            "steam-card-1": {
                "minimum_quantity": 5,
                "target_quantity": 10,
                "maximum_quantity": 20,
            }
        }
    }
    with pytest.raises(ValueError, match="surrounding whitespace"):
        stock_thresholds_from_config(config, " steam-card-1 ")


def test_partial_product_thresholds_are_rejected():
    config = {
        "products": {
            "steam-card-1": {
                "minimum_quantity": 5,
                "target_quantity": 10,
            }
        }
    }

    with pytest.raises(ValueError):
        stock_thresholds_from_config(config, "steam-card-1")
