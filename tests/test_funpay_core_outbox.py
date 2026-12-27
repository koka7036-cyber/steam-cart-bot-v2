"""Локальная передача подсказок FunPay без обращения к площадке."""
import ast
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import time

import pytest

from services.funpay_core_outbox import пометить_событие_funpay, передать_события_funpay
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_retry_after_partial_publish_is_idempotent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    ledger = {"orders": {}}
    пометить_событие_funpay(ledger, "ABCD", "order_paid")
    пометить_событие_funpay(ledger, "ABCD", "order_refunded")
    saved = deepcopy(ledger)
    calls = []

    def interrupted(event):
        calls.append(event.тип)
        if len(calls) == 2:
            raise OSError("synthetic failure")
        store.принять_событие(event)

    with pytest.raises(OSError):
        передать_события_funpay(ledger, interrupted)
    # При ошибке вызывающая сторона не сохраняет изменённую копию журнала.
    assert передать_события_funpay(saved, store.принять_событие) == 2
    assert "core_event_outbox" not in saved
    queue = SQLiteОчередьЗадач(store, namespace="FunPay")
    assert queue.сводка()["готово"] == 2
    assert {e.тип for e in queue.забрать()} == {"order_paid", "order_refunded"}


@pytest.mark.parametrize("pending", [[], {"order_paid:../../": True}, {"other:ABCD": True},
                                     {"order_paid:ABCD": 1}])
def test_invalid_outbox_does_not_publish(pending):
    calls = []
    with pytest.raises(ValueError):
        передать_события_funpay({"core_event_outbox": pending}, calls.append)
    assert not calls


def test_runtime_records_payment_and_unmatched_refund_before_saving():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    names = {"register_funpay_payment", "register_funpay_refund"}
    nodes = [node for node in ast.parse(source).body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    saved = []
    ledger = {"orders": {}}
    namespace = {
        "extract_order_number": lambda text: "ABCD",
        "funpay_orders_lock": nullcontext(),
        "load_funpay_orders": lambda: deepcopy(ledger),
        "save_json": lambda path, data: saved.append(deepcopy(data)),
        "FP_ORDERS_FILE": "synthetic",
        "payment_key": lambda node, text: "fp-order-ABCD",
        "register_payment": lambda orders, **kwargs: ({"key": "fp-order-ABCD", "status": "review"}, True),
        "log_funpay_audit": lambda *args: None,
        "time": time,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["register_funpay_payment"]("1", "test", "test", 1, 1)
    assert saved[-1]["core_event_outbox"] == {"order_paid:ABCD": True}
    namespace["register_funpay_refund"]("1", "test")
    assert saved[-1]["core_event_outbox"] == {"order_refunded:ABCD": True}
