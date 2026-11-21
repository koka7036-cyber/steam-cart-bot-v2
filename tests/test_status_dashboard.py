import pytest

from status_dashboard import format_order_status, format_stock_status
from stock_model import StockSnapshot


def test_stock_status_displays_remaining_stock_without_sold_units():
    stock = StockSnapshot(available_quantity=7, reserved_quantity=2, sold_quantity=5)

    assert format_stock_status(stock) == (
        "Склад (переданные данные):\n"
        "Доступно: 7\n"
        "Зарезервировано: 2\n"
        "Всего в остатке: 9"
    )


def test_stock_status_distinguishes_zero_from_unknown():
    assert format_stock_status(StockSnapshot(available_quantity=0)) == (
        "Склад (переданные данные):\n"
        "Доступно: 0\n"
        "Зарезервировано: неизвестно\n"
        "Всего в остатке: неизвестно"
    )
    assert "Доступно: неизвестно" in format_stock_status(
        StockSnapshot(available_quantity=None, reserved_quantity=0)
    )


def test_stock_status_rejects_missing_snapshot():
    with pytest.raises(ValueError, match="StockSnapshot"):
        format_stock_status(None)


@pytest.mark.parametrize(
    ("count", "expected"),
    [(3, "3"), (0, "0"), (None, "неизвестно")],
)
def test_order_status_displays_supplied_count(count, expected):
    assert format_order_status(count) == (
        f"Заказы (переданные данные):\nКоличество: {expected}"
    )


@pytest.mark.parametrize("count", [-1, True, 1.5, "1"])
def test_order_status_rejects_invalid_count(count):
    with pytest.raises(ValueError, match="order_count"):
        format_order_status(count)
