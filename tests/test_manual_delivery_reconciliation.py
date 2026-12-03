"""Проверки авторизованной ручной сверки в изолированном ядре."""
import json
import sqlite3

import pytest

from services.manual_delivery_reconciliation import (
    АдминистративнаяСверкаВыдачи,
    КатегорияРучнойПроверки,
)
from services.sqlite_trading_store import (
    SQLiteТорговоеХранилище,
)
from services.trading_core import (
    Заказ,
    СостояниеЗаказа,
    СостояниеРезерва,
    СостояниеВыдачи,
)


def _неизвестная_выдача(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"manual-check-card-{index}" for index in range(5))
    store.добавить_единицы("steam-set", unit_ids)
    order = Заказ(
        "Тест", "manual-check-order", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "test:manual-check-order",
    )
    reserve = store.зарезервировать_точные_единицы(
        order, "manual-check-reservation", unit_ids,
    )
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-check-order",
    )
    store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567890",
    )
    assert store.восстановить_прерванные_выдачи() == 1
    return store, order, reserve, attempt


def _сверить(service, attempt, *, result=СостояниеВыдачи.ВЫПОЛНЕНА):
    return service.сверить(
        operator_id=42,
        delivery_id=attempt.идентификатор,
        provider="steam_trade_offer",
        reference="1234567890",
        result=result,
        evidence_source=КатегорияРучнойПроверки.STEAM_HISTORY,
    )


def test_authorized_operator_records_actor_and_evidence_without_external_reference(tmp_path):
    store, order, reserve, attempt = _неизвестная_выдача(tmp_path)
    service = АдминистративнаяСверкаВыдачи(store, lambda actor_id: actor_id == 42)

    assert _сверить(service, attempt) is True

    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.ВЫДАН
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.ИСПОЛЬЗОВАН
    with sqlite3.connect(tmp_path / "trading.sqlite3") as connection:
        details = json.loads(connection.execute(
            "SELECT details_json FROM audit_log WHERE action = 'delivery_reconciled_confirmed'"
        ).fetchone()[0])
    assert details["operator_id"] == 42
    assert details["evidence_source"] == "steam_history"
    assert "1234567890" not in json.dumps(details)
    assert "steam_trade_offer" not in json.dumps(details)


@pytest.mark.parametrize("checker_result", [False, None, 1])
def test_non_authorized_operator_cannot_mutate_unknown_delivery(tmp_path, checker_result):
    store, order, reserve, attempt = _неизвестная_выдача(tmp_path)
    service = АдминистративнаяСверкаВыдачи(store, lambda _actor_id: checker_result)

    with pytest.raises(PermissionError):
        _сверить(service, attempt)

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА
    assert "delivery_reconciled_confirmed" not in store.аудит_заказа(order.площадка, order.идентификатор)


def test_admin_checker_exception_fails_closed_without_exposing_exception(tmp_path):
    store, _order, _reserve, attempt = _неизвестная_выдача(tmp_path)

    def broken_checker(_actor_id):
        raise RuntimeError("private-key-value")

    service = АдминистративнаяСверкаВыдачи(store, broken_checker)

    with pytest.raises(PermissionError) as error:
        _сверить(service, attempt)

    assert "private-key-value" not in str(error.value)
    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО


@pytest.mark.parametrize("operator_id", [True, 0, -1, "42", 1 << 63])
def test_invalid_operator_id_is_rejected_before_authorization(tmp_path, operator_id):
    store, _order, _reserve, attempt = _неизвестная_выдача(tmp_path)
    calls = []
    service = АдминистративнаяСверкаВыдачи(store, lambda actor_id: calls.append(actor_id) or True)

    with pytest.raises(ValueError):
        service.сверить(
            operator_id=operator_id,
            delivery_id=attempt.идентификатор,
            provider="steam_trade_offer",
            reference="1234567890",
            result=СостояниеВыдачи.ВЫПОЛНЕНА,
            evidence_source=КатегорияРучнойПроверки.STEAM_HISTORY,
        )

    assert calls == []
    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО


def test_unknown_evidence_category_is_rejected_before_authorization(tmp_path):
    store, _order, _reserve, attempt = _неизвестная_выдача(tmp_path)
    calls = []
    service = АдминистративнаяСверкаВыдачи(store, lambda actor_id: calls.append(actor_id) or True)

    with pytest.raises(ValueError):
        service.сверить(
            operator_id=42,
            delivery_id=attempt.идентификатор,
            provider="steam_trade_offer",
            reference="1234567890",
            result=СостояниеВыдачи.ВЫПОЛНЕНА,
            evidence_source="steam_history",
        )

    assert calls == []
    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО


def test_store_rejects_unrecognized_audit_evidence_category(tmp_path):
    store, _order, _reserve, attempt = _неизвестная_выдача(tmp_path)

    with pytest.raises(ValueError):
        store.сверить_внешнюю_выдачу(
            attempt.идентификатор,
            "steam_trade_offer",
            "1234567890",
            СостояниеВыдачи.ВЫПОЛНЕНА,
            operator_id=42,
            evidence_source="private-arbitrary-text",
        )

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО


def test_authorized_failed_reconciliation_keeps_stock_locked_and_does_not_retry(tmp_path):
    store, order, reserve, attempt = _неизвестная_выдача(tmp_path)
    service = АдминистративнаяСверкаВыдачи(store, lambda actor_id: actor_id == 42)

    assert _сверить(service, attempt, result=СостояниеВыдачи.ОШИБКА) is True
    retry, should_send = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-check-order",
    )

    assert retry.состояние is СостояниеВыдачи.ОШИБКА
    assert should_send is False
    assert store.свободные_единицы(order.товар_id) == ()
