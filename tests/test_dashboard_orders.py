import hashlib
import json

import pytest

from services.dashboard_order_read_model import (
    ЗаписьСнимкаЗаказа,
    собрать_заказы_панели,
)
from services.trading_core import СостояниеЗаказа


def _write_ledger(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_in_progress_filter_uses_core_membership_and_keeps_conflicts_visible(tmp_path):
    funpay, playerok = tmp_path / "funpay.json", tmp_path / "playerok.json"
    _write_ledger(funpay, {"orders": {}})
    _write_ledger(playerok, {"orders": {
        "conflict": {"deal_id": "conflict", "platform_status": "problem", "fulfillment_status": "problem"},
        "ledger-only": {"deal_id": "ledger-only", "platform_status": "sent", "fulfillment_status": "sent"},
    }})
    core = (
        ЗаписьСнимкаЗаказа("Playerok", "conflict", "set", 1, "paid", 1),
        ЗаписьСнимкаЗаказа("Playerok", "done", "set", 1, "completed", 1),
        ЗаписьСнимкаЗаказа("FunPay", "active", "set", 1, "reserved", 1),
    )
    rows = собрать_заказы_панели(core, funpay, playerok, лимит=10, состояние="in_progress")
    assert {row.заказ_id for row in rows} == {"conflict", "active"}
    assert next(row for row in rows if row.заказ_id == "conflict").состояние == "manual_review"


@pytest.mark.parametrize(("core_state", "ledger_state"), [
    ("paid", "delivery_uncertain"),
    ("delivery_uncertain", "awaiting_input"),
])
def test_uncertain_delivery_filter_includes_conflicting_sources(tmp_path, core_state, ledger_state):
    funpay_path = tmp_path / "funpay_orders.json"
    _write_ledger(funpay_path, {"orders": {
        "fp-order-FP42": {"funpay_order_number": "FP42", "status": ledger_state, "quantity": 1},
        "fp-order-FP43": {"funpay_order_number": "FP43", "status": "review", "quantity": 1},
    }})
    core = [ЗаписьСнимкаЗаказа("FunPay", "FP42", "DEMO-SKU", 1, core_state, 1)]
    orders = собрать_заказы_панели(
        core, funpay_path, tmp_path / "playerok_orders.json",
        площадка="FunPay", состояние="delivery_uncertain",
    )

    assert [order.заказ_id for order in orders] == ["FP42"]
    assert orders[0].состояние == "manual_review"
    assert "расходятся" in orders[0].причина


def test_dashboard_unifies_local_order_sources_without_exposing_private_fields(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {
        "orders": {
            "fp-order-FP123": {
                "key": "fp-order-FP123",
                "funpay_order_number": "FP123",
                "status": "delivery_uncertain",
                "quantity": 2,
                "buyer": "private-buyer",
                "node_id": "private-chat",
                "reservation": {"asset_ids": ["private-asset"]},
                "trade_url": "https://steamcommunity.com/tradeoffer/new/?token=private",
            }
        },
    })
    _write_ledger(playerok_path, {
        "orders": {
            "deal-456": {
                "deal_id": "deal-456",
                "platform_status": "sent",
                "fulfillment_status": "sent",
                "item_id": "listing-42",
                "item_name": "private listing title",
                "chat_id": "private-chat",
                "sets": 5,
                "trade_url_received": True,
                "created_at": 100,
                "updated_at": 200,
            }
        },
    })
    hashes = tuple(hashlib.sha256(path.read_bytes()).digest() for path in (funpay_path, playerok_path))

    orders = собрать_заказы_панели(
        (), funpay_path, playerok_path, лимит=100,
    )

    assert len(orders) == 2
    by_id = {order.заказ_id: order for order in orders}
    assert by_id["FP123"].площадка == "FunPay"
    assert by_id["FP123"].состояние == "delivery_uncertain"
    assert by_id["FP123"].состояние_выдачи == "delivery_uncertain"
    assert by_id["FP123"].товар_id is None
    assert by_id["FP123"].количество == 2
    assert by_id["deal-456"].площадка == "Playerok"
    assert by_id["deal-456"].состояние == "sending"
    assert by_id["deal-456"].состояние_площадки == "sent"
    assert by_id["deal-456"].состояние_выдачи == "sent"
    assert by_id["deal-456"].товар_id is None
    assert by_id["deal-456"].количество is None
    rendered = repr(orders)
    for private_value in (
        "private-buyer", "private-chat", "private-asset", "private listing title",
        "steamcommunity.com", "private-token",
    ):
        assert private_value not in rendered
    assert tuple(hashlib.sha256(path.read_bytes()).digest() for path in (funpay_path, playerok_path)) == hashes


def test_dashboard_merges_exact_core_order_identity_and_applies_filters(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {"orders": {}})
    _write_ledger(playerok_path, {
        "orders": {
            "deal-456": {
                "deal_id": "deal-456",
                "platform_status": "sent",
                "fulfillment_status": "sent",
                "updated_at": 200,
            }
        },
    })
    core = ЗаписьСнимкаЗаказа(
        "Playerok", "deal-456", "steam-set", 5,
        СостояниеЗаказа.ОПЛАЧЕН.value, 3, обновлено=300,
    )

    orders = собрать_заказы_панели(
        (core,), funpay_path, playerok_path,
        лимит=10, площадка="Playerok", состояние="manual_review",
    )

    assert len(orders) == 1
    assert orders[0].товар_id == "steam-set"
    assert orders[0].количество == 5
    assert orders[0].ревизия == 3
    assert orders[0].источник == "sqlite_core+playerok_ledger"
    assert orders[0].состояние == "manual_review"
    assert orders[0].состояние_площадки == "sent"
    assert orders[0].состояние_выдачи == "sent"
    assert orders[0].обновлено == 300
    assert собрать_заказы_панели(
        (core,), funpay_path, playerok_path,
        лимит=10, площадка="FunPay",
    ) == ()


def test_dashboard_does_not_merge_platform_names_with_different_exact_values(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {"orders": {}})
    _write_ledger(playerok_path, {
        "orders": {
            "deal-456": {
                "deal_id": "deal-456",
                "platform_status": "sent",
                "fulfillment_status": "sent",
            }
        },
    })
    core = ЗаписьСнимкаЗаказа(
        "playerok", "deal-456", "legacy-product", 1,
        СостояниеЗаказа.ОПЛАЧЕН.value, 1,
    )

    orders = собрать_заказы_панели(
        (core,), funpay_path, playerok_path, лимит=10,
    )

    assert {(item.площадка, item.источник) for item in orders} == {
        ("Playerok", "playerok_ledger"),
        ("playerok", "sqlite_core"),
    }


def test_dashboard_order_sources_reject_duplicate_json_keys_and_symlinks(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    funpay_path.write_text('{"orders":{"one":{"status":"reserved"},"one":{"status":"completed"}}}', encoding="utf-8")
    _write_ledger(playerok_path, {"orders": {}})

    with pytest.raises(ValueError, match="журнал FunPay"):
        собрать_заказы_панели((), funpay_path, playerok_path, лимит=10)

    funpay_path.unlink()
    target = tmp_path / "external.json"
    _write_ledger(target, {"orders": {}})
    try:
        funpay_path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Создание символических ссылок недоступно в этой среде")

    with pytest.raises(ValueError, match="журнал FunPay"):
        собрать_заказы_панели((), funpay_path, playerok_path, лимит=10)


def test_dashboard_marks_conflicting_playerok_states_for_manual_review(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {"orders": {}})
    _write_ledger(playerok_path, {
        "orders": {"deal-conflict": {
            "deal_id": "deal-conflict",
            "platform_status": "confirmed",
            "fulfillment_status": "awaiting_trade_url",
        }}
    })

    (order,) = собрать_заказы_панели((), funpay_path, playerok_path, лимит=10)

    assert order.состояние == "manual_review"
    assert order.состояние_площадки == "confirmed"
    assert order.состояние_выдачи == "awaiting_trade_url"


def test_dashboard_maps_funpay_review_reason_to_safe_russian_text(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {"orders": {
        "fp-order-FP1": {"funpay_order_number": "FP1", "status": "review",
                   "manual_review_reason": "wrong_recipient"},
        "fp-order-FP2": {"funpay_order_number": "FP2", "status": "review",
                   "manual_review_reason": "<img src=x onerror=alert(1)>"},
        "fp-order-FP3": {"funpay_order_number": "FP3", "status": "review",
                   "manual_review_reason": ["wrong_recipient"]},
        "fp-order-FP4": {"funpay_order_number": "FP4", "status": "awaiting_input",
                   "quantity": 101},
        "fp-order-FP5": {"funpay_order_number": "FP5", "status": "awaiting_input",
                   "quantity": "many"},
        "fp-order-FP6": {"funpay_order_number": "FP6", "status": "completed",
                   "manual_review_reason": "cache_reconcile_failed"},
    }})
    _write_ledger(playerok_path, {"orders": {}})

    orders = {item.заказ_id: item for item in собрать_заказы_панели(
        (), funpay_path, playerok_path, лимит=10,
    )}

    assert orders["FP1"].причина == "Получатель Steam не совпадает с ожидаемым"
    assert orders["FP2"].причина == "Причина ручной проверки в журнале не сохранена"
    assert orders["FP3"].причина == "Причина ручной проверки в журнале не сохранена"
    assert orders["FP4"].причина == "Количество товара не поддерживается автоматической выдачей"
    assert orders["FP5"].причина == "Количество заказа FunPay не подтверждено"
    assert orders["FP6"].причина is None
    assert "onerror" not in repr(orders)


def test_dashboard_projects_only_safe_funpay_recipient_attestation_status(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    expected_steam_id = "76561197960265851"
    _write_ledger(funpay_path, {"orders": {
        "valid": {
            "status": "reserved",
            "expected_steam_partner_id": expected_steam_id,
            "expected_recipient_verification": {
                "source": "admin_independent_attestation",
                "expected_partner_id": "123", "verified_by": 7, "verified_at": 100,
            },
            "trade_url": "https://steamcommunity.com/tradeoffer/new/?token=private-url",
            "reservation": {"asset_ids": ["private-asset"]},
        },
        "mismatch": {"status": "review", "manual_review_reason": "wrong_recipient"},
        "unverified": {"status": "review", "manual_review_reason": "recipient_unverified"},
        "invalid": {
            "status": "sending", "expected_steam_partner_id": expected_steam_id,
            "expected_recipient_verification": {
                "source": "buyer_url", "expected_partner_id": expected_steam_id,
                "verified_by": 7, "verified_at": 100,
            },
        },
        "terminal": {"status": "completed"},
    }})
    _write_ledger(playerok_path, {"orders": {}})

    orders = {item.заказ_id: item for item in собрать_заказы_панели(
        (), funpay_path, playerok_path, лимит=10,
    )}

    assert orders["valid"].проверка_получателя == "operator_attested"
    assert orders["mismatch"].проверка_получателя == "mismatch_recorded"
    assert orders["unverified"].проверка_получателя == "unverified"
    assert orders["invalid"].проверка_получателя == "unverified"
    assert orders["terminal"].проверка_получателя is None
    projected = repr(orders)
    for private_value in (expected_steam_id, "private-url", "private-asset"):
        assert private_value not in projected


@pytest.mark.parametrize("value", ["unexpected", ["operator_attested"], {"state": "operator_attested"}])
def test_order_recipient_status_rejects_unallowlisted_values(value):
    with pytest.raises(ValueError, match="Проверка получателя"):
        ЗаписьСнимкаЗаказа(
            "FunPay", "FP123", None, 1, "paid", None,
            проверка_получателя=value,
        )


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (
            {"platform_status": "pending", "fulfillment_status": "needs_review",
             "sets": 5, "mapping_conflict": True},
            "Конфликт ID товара или количества в заказе Playerok",
        ),
        (
            {"platform_status": "problem", "fulfillment_status": "problem", "sets": 1},
            "На площадке зарегистрирована проблема сделки",
        ),
        (
            {"platform_status": "confirmed", "fulfillment_status": "awaiting_trade_url", "sets": 1},
            "Состояния площадки и выдачи конфликтуют",
        ),
    ],
)
def test_dashboard_explains_playerok_review_from_allowlisted_state(record, expected, tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {"orders": {}})
    _write_ledger(playerok_path, {"orders": {
        "deal-reason": {"deal_id": "deal-reason", "updated_at": 200, **record},
    }})

    (order,) = собрать_заказы_панели((), funpay_path, playerok_path, лимит=10)

    assert order.причина == expected


def test_dashboard_reports_reason_when_core_and_marketplace_statuses_conflict(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    _write_ledger(funpay_path, {"orders": {}})
    _write_ledger(playerok_path, {"orders": {
        "deal-conflict": {
            "deal_id": "deal-conflict", "platform_status": "problem",
            "fulfillment_status": "problem",
        },
    }})
    core = ЗаписьСнимкаЗаказа(
        "Playerok", "deal-conflict", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН.value, 1,
    )

    (order,) = собрать_заказы_панели(
        (core,), funpay_path, playerok_path, лимит=10,
    )

    assert order.состояние == "manual_review"
    assert order.причина == "Состояния торгового ядра и журнала площадки расходятся"


@pytest.mark.parametrize(("quantity", "state"), [(1, "paid"), (2, "manual_review"), (None, "paid")])
def test_dashboard_compares_funpay_quantity_with_core(tmp_path, quantity, state):
    funpay = tmp_path / "funpay_orders.json"
    playerok = tmp_path / "playerok_orders.json"
    _write_ledger(funpay, {"orders": {"fp-order-FP1": {
        "funpay_order_number": "FP1", "status": "awaiting_input", "quantity": quantity,
    }}})
    _write_ledger(playerok, {"orders": {}})
    core = ЗаписьСнимкаЗаказа("FunPay", "FP1", "steam-set", 1, "paid", 1)

    (order,) = собрать_заказы_панели((core,), funpay, playerok, лимит=10)

    assert order.состояние == state
    assert order.количество == (None if state == "manual_review" else 1)
    if state == "manual_review":
        assert order.причина == "Количество в торговом ядре и журнале FunPay расходится"


@pytest.mark.parametrize("reason", ["<img src=x onerror=alert(1)>", ["wrong_recipient"]])
def test_dashboard_reason_dto_rejects_untrusted_free_text(reason):
    with pytest.raises(ValueError, match="безопасный список"):
        ЗаписьСнимкаЗаказа(
            "FunPay", "FP123", None, 1, "manual_review", None,
            источник="funpay_ledger", причина=reason,
        )
