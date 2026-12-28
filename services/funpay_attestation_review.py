"""Сверка ручной аттестации с прочитанным заказом FunPay. Только чтение."""
from threading import Lock

from requests import Session

from services.funpay_candidate_preview import допустимый_номер_funpay
from services.funpay_order_reader import _прочитать_ответ_заказа_funpay, проверить_ответ_заказа_funpay


def проверить_аттестацию_funpay(payload, order_id, seller_id, bindings):
    """Сверить оплату и количество с записью оператора для текущего продавца."""
    payment = проверить_ответ_заказа_funpay(payload, order_id, seller_id)
    if not payment["оплата"]:
        return {"состояние": "не_оплачен", "продавец_id": seller_id, "продаж": None, "лот_id": None}
    link = bindings.lookup(order_id, seller_id)
    state = "нет_аттестации" if link is None else (
        "совпадает" if link.продаж == payment["продаж"] else "количество_отличается"
    )
    return {"состояние": state, "продавец_id": seller_id, "продаж": payment["продаж"],
            "лот_id": link.лот_id if state == "совпадает" else None}


def поставщик_проверки_аттестации_funpay(data_root, bindings, *, read_order=None):
    """Создать последовательный read-only запрос по явному действию оператора."""
    if read_order is None:
        def read_order(order_id, root):
            return _прочитать_ответ_заказа_funpay(order_id, root, session_factory=Session)

    lock = Lock()

    def review(order_id):
        if not допустимый_номер_funpay(order_id):
            raise ValueError("Некорректный номер заказа")
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка FunPay уже выполняется")
        try:
            result = read_order(order_id, data_root)
            if result is None:
                return None
            payload, seller_id = result
            return проверить_аттестацию_funpay(payload, order_id, seller_id, bindings)
        finally:
            lock.release()

    return review
