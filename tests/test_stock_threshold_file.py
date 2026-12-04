import pytest

from stock_thresholds import load_stock_threshold_config, save_stock_threshold_config


def test_threshold_file_missing_is_empty(tmp_path):
    assert load_stock_threshold_config(tmp_path / "thresholds.json") == {"products": {}}


def test_threshold_file_corruption_fails_closed(tmp_path):
    path = tmp_path / "thresholds.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_stock_threshold_config(path)


@pytest.mark.parametrize(
    "contents",
    (
        '{"products":{},"products":{}}',
        '{"products":{"p1":{"minimum_quantity":1,"minimum_quantity":9,"target_quantity":10,"maximum_quantity":20}}}',
    ),
)
def test_threshold_file_rejects_duplicate_json_keys(tmp_path, contents):
    path = tmp_path / "thresholds.json"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_stock_threshold_config(path)


def test_threshold_file_rejects_noncanonical_product_id_key(tmp_path):
    path = tmp_path / "thresholds.json"
    config = {
        "products": {
            " p1 ": {
                "minimum_quantity": 1,
                "target_quantity": 2,
                "maximum_quantity": 3,
            }
        }
    }

    with pytest.raises(ValueError, match="surrounding whitespace"):
        save_stock_threshold_config(path, config)

    assert not path.exists()


def test_threshold_file_rejects_oversized_input(tmp_path):
    path = tmp_path / "thresholds.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))

    with pytest.raises(ValueError, match="exceeds the supported size"):
        load_stock_threshold_config(path)


def test_threshold_file_refuses_to_save_unloadable_oversized_config(tmp_path):
    path = tmp_path / "thresholds.json"
    config = {
        "products": {
            "p" * (1024 * 1024): {
                "minimum_quantity": 1,
                "target_quantity": 2,
                "maximum_quantity": 3,
            }
        }
    }

    with pytest.raises(ValueError, match="exceeds the supported size"):
        save_stock_threshold_config(path, config)

    assert not path.exists()
