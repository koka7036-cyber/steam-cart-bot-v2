"""Синтетические свидетельства цифровых заказов для изолированной демонстрации."""
from dataclasses import dataclass
from enum import Enum

from services.digital_order_review import DigitalOrderReview
from services.funpay_verified_digital import (
    СвязьЗаказаСЛотомFunPay, проверить_цифровой_заказ_funpay,
)
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok


class _Status(Enum):
    PAID = "paid"


@dataclass(frozen=True)
class _Order:
    id: str
    status: _Status
    seller_id: int
    amount: int


def демонстрационная_проверка_цифровых_заказов(read_catalog):
    """Возвращает только фиктивные данные. Сетевых вызовов и записи нет."""
    def record(platform, order_id):
        if (platform, order_id) == ("FunPay", "DEMODIGITAL1"):
            return {"funpay_order_number": order_id, "status": "awaiting_input"}
        if (platform, order_id) == ("Playerok", "DEMO-DIGITAL-2"):
            return {"deal_id": order_id, "item_id": "demo-item-004",
                    "platform_status": "paid", "fulfillment_status": "needs_review", "sets": None}
        return None

    def event(order_id):
        if order_id != "DEMO-DIGITAL-2":
            return None
        return нормализовать_playerok_событие({
            "deal_id": order_id, "item_id": "demo-item-004",
            "event_type": "ITEM_PAID", "status": "paid", "sets": None,
        })

    def funpay(order_id):
        order = _Order(order_id, _Status.PAID, 123, 2)
        return проверить_цифровой_заказ_funpay(
            order_id, order, продавец_id=123, тип_полного_заказа=_Order,
            оплаченный_статус=_Status.PAID,
            источник_связи=lambda number, seller: СвязьЗаказаСЛотомFunPay(number, seller, "900004", 2),
        )

    def quantity(order_id):
        if order_id == "DEMO-DIGITAL-2":
            return ПодтверждённоеКоличествоPlayerok(order_id, "demo-item-004", 2)
        return None

    from services.sqlite_trading_read_model import ОстаткиТовараЯдра

    def stock(product_id):
        return ОстаткиТовараЯдра(product_id, 8, 2, 1, 1) if product_id == "DEMO-KEY-004" else None

    return DigitalOrderReview(record, event, read_catalog, read_funpay=funpay, read_quantity=quantity, read_stock=stock)
