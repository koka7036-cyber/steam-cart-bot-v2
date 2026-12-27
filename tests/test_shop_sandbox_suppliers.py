"""Сравнение локальных поставщиков без закупок и изменения склада."""
from services.shop_sandbox_playground import replay_playground


def test_supplier_comparison_uses_catalog_and_does_not_change_stock():
    result = replay_playground([{"type": "stock", "quantity": 2},
                                {"type": "supplier_compare", "quantity": 3}])
    assert result["stock"]["available"] == 2
    assert [row["supplier"] for row in result["suppliers"]] == ["A", "B"]
    assert [row["cost"] for row in result["suppliers"]] == ["189.00", "226.80"]
    assert all(row["recommended"] for row in result["suppliers"])


def test_timeout_excludes_only_affected_supplier_and_can_recover():
    actions = [{"type": "supplier_timeout", "supplier": "A"},
               {"type": "supplier_compare", "quantity": 1}]
    result = replay_playground(actions)
    assert result["suppliers"][0]["status"] == "Таймаут каталога"
    assert not result["suppliers"][0]["recommended"]
    assert result["suppliers"][1]["recommended"]
    recovered = replay_playground(actions + [{"type": "supplier_recover", "supplier": "A"},
                                             {"type": "supplier_compare", "quantity": 1}])
    assert recovered["suppliers"][0]["recommended"]


def test_stock_shortage_and_restore_do_not_invent_availability():
    result = replay_playground([{"type": "supplier_timeout", "supplier": "B"}, {"type": "backup"},
                                {"type": "supplier_recover", "supplier": "B"}, {"type": "restore"},
                                {"type": "supplier_compare", "quantity": 6}])
    assert result["suppliers"][0]["status"] == "Недостаточно товара"
    assert result["suppliers"][1]["status"] == "Таймаут каталога"
    assert not any(row["recommended"] for row in result["suppliers"])
    assert result["stock"]["available"] == 0


def test_invalid_supplier_actions_are_rejected():
    import pytest

    for action in ({"type": "supplier_compare", "quantity": True},
                   {"type": "supplier_compare", "quantity": 21},
                   {"type": "supplier_timeout", "supplier": "unknown"},
                   {"type": "supplier_recover", "supplier": "A", "url": "anything"}):
        with pytest.raises(ValueError):
            replay_playground([action])
