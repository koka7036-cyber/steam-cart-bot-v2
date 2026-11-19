import ast
import json
import os

import pytest


ROOT = os.path.dirname(os.path.dirname(__file__))


def load_funpay_orders_function():
    source = open(os.path.join(ROOT, "bot.py"), "r", encoding="utf-8").read()
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "load_funpay_orders"
    )
    namespace = {"os": os, "json": json, "FP_ORDERS_FILE": None}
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
