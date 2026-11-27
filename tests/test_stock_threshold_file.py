import pytest

from stock_thresholds import load_stock_threshold_config


def test_threshold_file_missing_is_empty(tmp_path):
    assert load_stock_threshold_config(tmp_path / "thresholds.json") == {"products": {}}


def test_threshold_file_corruption_fails_closed(tmp_path):
    path = tmp_path / "thresholds.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_stock_threshold_config(path)
