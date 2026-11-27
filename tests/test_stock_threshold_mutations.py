import pytest

from stock_thresholds import (
    StockThresholds,
    load_stock_threshold_config,
    remove_stock_thresholds,
    save_stock_threshold_config,
    set_stock_thresholds,
    stock_thresholds_from_config,
)


def test_set_and_remove_thresholds_round_trip(tmp_path):
    path = tmp_path / "thresholds.json"
    config = set_stock_thresholds({"products": {}}, "cards", 5, 10, 20)
    save_stock_threshold_config(path, config)
    loaded = load_stock_threshold_config(path)
    assert stock_thresholds_from_config(loaded, "cards") == StockThresholds(5, 10, 20)
    removed = remove_stock_thresholds(loaded, "cards")
    save_stock_threshold_config(path, removed)
    assert load_stock_threshold_config(path) == {"products": {}}


def test_invalid_thresholds_are_not_built():
    with pytest.raises(ValueError):
        set_stock_thresholds({"products": {}}, "cards", 10, 5, 20)


def test_remove_missing_thresholds_is_explicit():
    with pytest.raises(KeyError):
        remove_stock_thresholds({"products": {}}, "missing")


def test_save_rejects_partial_entries(tmp_path):
    with pytest.raises(ValueError):
        save_stock_threshold_config(tmp_path / "thresholds.json", {"products": {"cards": {"minimum_quantity": 1}}})