"""Проверка допуска и повторов существующей тестовой очереди продавца."""

import pytest

from services.local_shop_sandbox import ЛокальнаяВыдача
from services.seller_workspace import SellerWorkspace, initialize_workspace
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import СостояниеВыдачи, СостояниеЗаказа


def test_sandbox_delivery_unknown_is_not_reissued_after_reopen(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    calls = []

    def timeout(self, attempt):
        calls.append(attempt.идентификатор)
        raise TimeoutError("Ответ не получен")

    monkeypatch.setattr(ЛокальнаяВыдача, "выполнить", timeout)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        operations = workspace.operations()
        operations.sandbox_queue("seed")
        operations.sandbox_queue("process")
        with pytest.raises(ValueError, match="требует проверки"):
            operations.sandbox_queue("deliver")
    finally:
        workspace.close()

    reopened = SellerWorkspace(root, isolated=True)
    try:
        with pytest.raises(ValueError, match="требует проверки"):
            reopened.operations().sandbox_queue("deliver")
        assert len(calls) == 1
        with SQLiteТорговоеХранилище(root / "trading_core.sqlite3", без_миграций=True) as store:
            result = store.получить_выдачу_заказа("FunPay", "SANDBOX01")
            order = store.получить_заказ("FunPay", "SANDBOX01")
            assert result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
            assert order.состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
            assert store.проверить_целостность().здорово
        assert not (root / "financial_records.json").exists()
    finally:
        reopened.close()


def test_sandbox_delivery_uses_checked_plan_and_reuses_result(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    calls = []
    original = ЛокальнаяВыдача.выполнить

    def record(self, attempt):
        calls.append(attempt.идентификатор)
        return original(self, attempt)

    monkeypatch.setattr(ЛокальнаяВыдача, "выполнить", record)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        operations = workspace.operations()
        operations.sandbox_queue("seed")
        operations.sandbox_queue("process")
        assert operations.sandbox_queue("deliver")["financial"]
        assert operations.sandbox_queue("deliver")["financial"]
        assert len(calls) == 1
    finally:
        workspace.close()


def test_sandbox_finance_waits_for_completed_order_after_storage_failure(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    calls = []
    original = ЛокальнаяВыдача.выполнить

    def record(self, attempt):
        calls.append(attempt.идентификатор)
        return original(self, attempt)

    def fail_snapshot(*args, **kwargs):
        raise OSError("Синтетический сбой записи")

    monkeypatch.setattr(ЛокальнаяВыдача, "выполнить", record)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        operations = workspace.operations()
        operations.sandbox_queue("seed")
        operations.sandbox_queue("process")
        with monkeypatch.context() as failure:
            failure.setattr(SQLiteТорговоеХранилище, "сохранить_снимок_заказа", fail_snapshot)
            with pytest.raises(OSError):
                operations.sandbox_queue("deliver")
        assert not (root / "financial_records.json").exists()
        assert operations.sandbox_queue("deliver")["financial"]
        assert len(calls) == 1
        with SQLiteТорговоеХранилище(root / "trading_core.sqlite3", без_миграций=True) as store:
            snapshot = store.получить_снимок_заказа("FunPay", "SANDBOX01")
            assert snapshot.заказ.состояние is СостояниеЗаказа.ВЫДАН
        assert (root / "financial_records.json").is_file()
    finally:
        workspace.close()


def test_sandbox_finance_interrupted_write_can_be_retried_without_reissue(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    calls = []
    original = ЛокальнаяВыдача.выполнить

    def record(self, attempt):
        calls.append(attempt.идентификатор)
        return original(self, attempt)

    def interrupted_dump(value, out, **kwargs):
        out.write('[{"confirmed":')
        raise OSError("Синтетический сбой журнала")

    monkeypatch.setattr(ЛокальнаяВыдача, "выполнить", record)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        operations = workspace.operations()
        operations.sandbox_queue("seed")
        operations.sandbox_queue("process")
        with monkeypatch.context() as failure:
            failure.setattr("json.dump", interrupted_dump)
            with pytest.raises(OSError):
                operations.sandbox_queue("deliver")
        assert not (root / "financial_records.json").exists()
        assert not list(root.glob(".sandbox-finance-*.tmp"))
        assert operations.sandbox_queue("deliver")["financial"]
        assert len(calls) == 1
        assert (root / "financial_records.json").is_file()
    finally:
        workspace.close()
