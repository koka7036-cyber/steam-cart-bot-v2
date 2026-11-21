"""Offline formatting of explicitly supplied status data."""

from stock_model import StockSnapshot


def format_stock_status(stock: StockSnapshot) -> str:
    """Display a supplied snapshot without checking its source or freshness."""
    if not isinstance(stock, StockSnapshot):
        raise ValueError("stock must be a StockSnapshot")

    def display_quantity(quantity: int | None) -> str:
        return "неизвестно" if quantity is None else str(quantity)

    return (
        "Склад (переданные данные):\n"
        f"Доступно: {display_quantity(stock.available_quantity)}\n"
        f"Зарезервировано: {display_quantity(stock.reserved_quantity)}\n"
        f"Всего в остатке: {display_quantity(stock.remaining_quantity)}"
    )


def format_order_status(order_count: int | None) -> str:
    """Display a supplied order count without fetching or verifying orders."""
    if order_count is not None and (
        not isinstance(order_count, int) or isinstance(order_count, bool) or order_count < 0
    ):
        raise ValueError("order_count must be a non-negative integer or None")
    value = "неизвестно" if order_count is None else str(order_count)
    return f"Заказы (переданные данные):\nКоличество: {value}"
