import json

import pytest

from supplier_purchase import (
    СостояниеЗакупки,
    ОтветЗакупки,
    действие_восстановления,
    проверить_переход,
    разобрать_ответ_закупки,
    собрать_план_закупки,
)


def plan(**changes):
    values = {
        "ключ_идемпотентности": "shop-order_0001",
        "товар_id": 42,
        "количество": 2,
        "цена_единицы_коп": 19900,
        "доступно": 5,
        "максимум_итого_коп": 39800,
        "client_order_id": "local-0001",
    }
    values.update(changes)
    return собрать_план_закупки(**values)


def test_purchase_plan_is_dry_run_and_contains_exact_idempotent_request():
    result = plan()
    assert result.режим == "dry_run"
    assert result.закупка_разрешена is False
    assert result.тело == {
        "product_id": 42,
        "quantity": 2,
        "max_total_kopeks": 39800,
        "client_order_id": "local-0001",
    }
    assert result.ключ_идемпотентности == "shop-order_0001"
    assert result.итого_по_снимку_коп == 39800
    assert json.loads(json.dumps(result.тело_для_запроса())) == dict(result.тело)


@pytest.mark.parametrize(
    "changes",
    [
        {"ключ_идемпотентности": "short"},
        {"ключ_идемпотентности": "unsafe key!"},
        {"товар_id": True},
        {"количество": 0},
        {"количество": 101},
        {"цена_единицы_коп": 0},
        {"доступно": 1},
        {"максимум_итого_коп": 39799},
    ],
)
def test_purchase_plan_fails_closed_for_invalid_or_over_budget_request(changes):
    with pytest.raises(ValueError):
        plan(**changes)


def test_purchase_status_requires_delivery_data_only_when_delivered_and_redacts_repr():
    response = ОтветЗакупки(
        "LF-1", СостояниеЗакупки.ВЫДАН, 42, 2, 39800,
        данные_выдачи="synthetic-secret|password",
    )
    assert response.данные_выдачи == "synthetic-secret|password"
    assert "synthetic-secret" not in repr(response)
    with pytest.raises(ValueError):
        ОтветЗакупки("LF-2", СостояниеЗакупки.ВЫДАН, 42, 1, 100)
    with pytest.raises(ValueError):
        ОтветЗакупки(
            "LF-3", СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ, 42, 1, 100,
            данные_выдачи="must-not-be-exposed",
        )


def test_supplier_purchase_state_machine_blocks_regression_after_terminal_state():
    assert проверить_переход(СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ, СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ)
    assert проверить_переход(СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ, СостояниеЗакупки.ВЫДАН)
    assert not проверить_переход(СостояниеЗакупки.ВЫДАН, СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ)
    assert not проверить_переход(СостояниеЗакупки.ОШИБКА, СостояниеЗакупки.ВОЗВРАЩЁН)


def test_recovery_reuses_saved_idempotency_key_or_reads_known_order():
    request = plan()
    unknown = действие_восстановления(request)
    assert (unknown.метод, unknown.ключ_идемпотентности, unknown.заказ_id) == (
        "POST", request.ключ_идемпотентности, None,
    )
    assert unknown.тело == request.тело
    assert unknown.минимальный_интервал_сек == 5
    known = действие_восстановления(request, "LF-1")
    assert (known.метод, known.ключ_идемпотентности, known.заказ_id, known.минимальный_интервал_сек) == (
        "GET", request.ключ_идемпотентности, "LF-1", 5,
    )


@pytest.mark.parametrize("status", ["processing", "recovering", "failed", "refunded"])
def test_documented_non_delivery_supplier_statuses_are_normalized_without_delivery_data(status):
    request = plan()
    result = разобрать_ответ_закупки(request, {
        "ok": True,
        "data": {
            "id": "LF-1", "status": status,
            "product": {"id": 42}, "quantity": 2, "total_kopeks": 39800,
            "failure_message": "synthetic private data",
        },
    })
    assert result.состояние.value == status
    assert result.данные_выдачи is None
    assert "synthetic private data" not in repr(result)


def test_documented_delivered_response_preserves_delivery_data_without_logging_it():
    response = разобрать_ответ_закупки(plan(), {
        "ok": True,
        "data": {
            "id": "LF-1", "status": "delivered", "product": {"id": 42},
            "quantity": 2, "total_kopeks": 39800,
            "delivery_data": "synthetic-secret|password",
        },
    })
    assert response.данные_выдачи == "synthetic-secret|password"
    assert "synthetic-secret" not in repr(response)


@pytest.mark.parametrize(
    "changes",
    [
        {"product": {"id": 999}},
        {"quantity": 1},
        {"total_kopeks": 39801},
        {"status": "unknown"},
        {"delivery_data": "unexpected", "status": "processing"},
    ],
)
def test_supplier_response_mismatch_or_unknown_state_is_rejected(changes):
    request = plan()
    data = {
        "id": "LF-1", "status": "processing", "product": {"id": 42},
        "quantity": 2, "total_kopeks": 39800,
    }
    data.update(changes)
    with pytest.raises(ValueError):
        разобрать_ответ_закупки(request, {"ok": True, "data": data})


def test_supplier_error_is_generic_and_never_leaks_supplier_message():
    with pytest.raises(ValueError) as error:
        разобрать_ответ_закупки(plan(), {
            "ok": False,
            "error": {"code": "insufficient_balance", "message": "secret payload"},
        })
    assert "secret payload" not in str(error.value)
