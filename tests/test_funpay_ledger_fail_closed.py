import ast
import json
import os
from types import SimpleNamespace

import pytest

from funpay_orders import reservation_assets_are_unique


ROOT = os.path.dirname(os.path.dirname(__file__))


def load_funpay_orders_function():
    source = open(os.path.join(ROOT, "bot.py"), "r", encoding="utf-8").read()
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "load_funpay_orders"
    )
    namespace = {
        "os": os, "json": json, "FP_ORDERS_FILE": None,
        "reservation_assets_are_unique": reservation_assets_are_unique,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["load_funpay_orders"], namespace


def test_missing_funpay_ledger_is_created_as_empty_state(tmp_path):
    loader, namespace = load_funpay_orders_function()
    namespace["FP_ORDERS_FILE"] = str(tmp_path / "funpay_orders.json")

    assert loader() == {"orders": {}}


def test_corrupt_funpay_ledger_blocks_processing(tmp_path):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    ledger.write_text("{broken", encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    try:
        loader()
    except ValueError as exc:
        assert "processing is blocked" in str(exc)
    else:
        raise AssertionError("Corrupt FunPay ledger must block processing")


@pytest.mark.parametrize(
    "contents",
    (
        '{"orders":{"ORDER-1":{"status":"reserved"},"ORDER-1":{"status":"completed"}}}',
        '{"orders":{"ORDER-1":{"status":"reserved","reservation":{"asset_ids":["7"],"asset_ids":["8"]}}}}',
    ),
)
def test_duplicate_funpay_ledger_json_keys_block_processing_without_rewrite(tmp_path, contents):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    ledger.write_text(contents, encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    with pytest.raises(ValueError, match="ledger; processing is blocked"):
        loader()

    assert ledger.read_text(encoding="utf-8") == contents


def test_unreadable_funpay_ledger_blocks_processing_without_rewriting(tmp_path):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    original = '{"orders": {"ORDER-1": {"status": "reserved"}}}'
    ledger.write_text(original, encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    real_open = open

    def deny_ledger_read(path, *args, **kwargs):
        if os.fspath(path) == str(ledger):
            raise PermissionError("access denied")
        return real_open(path, *args, **kwargs)

    namespace["open"] = deny_ledger_read
    with pytest.raises(ValueError, match="processing is blocked"):
        loader()

    assert ledger.read_text(encoding="utf-8") == original


def test_ledger_stat_permission_error_does_not_look_like_missing_file(tmp_path):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    original = '{"orders": {"ORDER-1": {"status": "reserved"}}}'
    ledger.write_text(original, encoding="utf-8")

    def deny_stat(_path):
        raise PermissionError("synthetic stat denial")

    namespace["FP_ORDERS_FILE"] = str(ledger)
    namespace["os"] = SimpleNamespace(stat=deny_stat, path=os.path)

    with pytest.raises(ValueError, match="processing is blocked"):
        loader()

    assert ledger.read_text(encoding="utf-8") == original


def test_invalid_funpay_ledger_structure_blocks_processing(tmp_path):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    ledger.write_text(json.dumps({"orders": []}), encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    try:
        loader()
    except ValueError as exc:
        assert "structure" in str(exc)
    else:
        raise AssertionError("Invalid FunPay ledger structure must block processing")


def test_invalid_funpay_order_record_blocks_processing(tmp_path):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    ledger.write_text(json.dumps({"orders": {"ORDER-1": []}}), encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    try:
        loader()
    except ValueError as exc:
        assert "order record" in str(exc)
    else:
        raise AssertionError("Invalid FunPay order record must block processing")


@pytest.mark.parametrize(
    "record",
    (
        {
            "key": "fp-order-ABC123",
            "funpay_order_number": "ABC123",
            "status": "awaiting_input",
            "reservation": None,
        },
        {
            "funpay_order_number": "ABC123",
            "status": "awaiting_input",
            "reservation": None,
        },
    ),
)
def test_mismatched_funpay_order_key_blocks_processing_without_rewriting(tmp_path, record):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    original = json.dumps({
        "orders": {
            "fp-order-ALIAS": record
        }
    })
    ledger.write_text(original, encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    with pytest.raises(ValueError, match="Mismatched FunPay order (key|number); processing is blocked"):
        loader()

    assert ledger.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    "orders,consumed",
    [
        ({"one": {"status": "reserved", "reservation": {"asset_ids": ["7"]}},
          "two": {"status": "reserved", "reservation": {"asset_ids": ["7"]}}}, []),
        ({"one": {"status": "completed", "reservation": None,
                   "consumed_asset_ids": ["7"]},
          "two": {"status": "reserved", "reservation": {"asset_ids": ["7"]}}}, []),
        ({"one": {"status": "reserved", "reservation": {"asset_ids": ["7"]}}}, ["7"]),
    ],
)
def test_duplicate_funpay_asset_allocations_block_ledger_loading(tmp_path, orders, consumed):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    original = json.dumps({"orders": orders, "refunds": {}, "consumed_asset_ids": consumed})
    ledger.write_text(original, encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    with pytest.raises(ValueError, match="asset reservation; processing is blocked"):
        loader()

    assert ledger.read_text(encoding="utf-8") == original


def test_valid_funpay_ledger_is_preserved(tmp_path):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    expected = {
        "orders": {"ORDER-1": {"status": "reserved"}},
        "refunds": {"ABC123": {"node_id": "node-1", "refunded_at": 1}},
    }
    ledger.write_text(json.dumps(expected), encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    assert loader() == expected


@pytest.mark.parametrize("refunds", (None, [], "ABC123"))
def test_invalid_refund_index_blocks_processing_without_rewriting_ledger(tmp_path, refunds):
    loader, namespace = load_funpay_orders_function()
    ledger = tmp_path / "funpay_orders.json"
    original = json.dumps({"orders": {}, "refunds": refunds})
    ledger.write_text(original, encoding="utf-8")
    namespace["FP_ORDERS_FILE"] = str(ledger)

    with pytest.raises(ValueError, match="refund.*processing is blocked"):
        loader()

    assert ledger.read_text(encoding="utf-8") == original
