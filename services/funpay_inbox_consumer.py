"""Сверка подтверждённой оплаты FunPay и атомарный резерв цифрового товара.

Обработчик не выдаёт товар и не вызывает торговые операции. Доверенный
проверяющий callback должен получать полный заказ SDK и независимо проверять
связь заказа с лотом через `проверить_цифровой_заказ_funpay`.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from hashlib import sha256

from product_model import Product
from services.digital_marketplace_binding import (
    ПодтверждённаяПокупка, проецировать_цифровую_покупку, проецировать_возврат_funpay,
)
from services.funpay_verified_refund import (
    ПодтверждённыйВозвратFunPay, РезультатПроверкиВозвратаFunPay,
)
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.sqlite_task_queue import SQLiteОчередьЗадач, отправить_после_сбоя
from services.sqlite_trading_store import КонфликтРезервирования, НедостаточноЕдиниц
from services.trading_core import Заказ, ОчередьЗадач, ТорговоеСобытие

_НОМЕР = re.compile(r"[A-Z0-9]{4,24}\Z", re.ASCII)


def событие_оплаты_funpay(номер: str) -> ТорговоеСобытие:
    """Каноническая задача для сверки; сама по себе не доказывает оплату."""
    if type(номер) is not str or not _НОМЕР.fullmatch(номер):
        raise ValueError("Некорректный номер заказа FunPay")
    digest = sha256(f"FunPay:order_paid:{номер}".encode("ascii")).hexdigest()
    return ТорговоеСобытие("FunPay", digest, "order_paid", f"FunPay:{digest}", номер)


def событие_возврата_funpay(номер: str) -> ТорговоеСобытие:
    """Создать задачу сверки полного возврата без доверия к самому событию."""
    if type(номер) is not str or not _НОМЕР.fullmatch(номер):
        raise ValueError("Некорректный номер заказа FunPay")
    digest = sha256(f"FunPay:order_refunded:{номер}".encode("ascii")).hexdigest()
    return ТорговоеСобытие("FunPay", digest, "order_refunded", f"FunPay:{digest}", номер)


@dataclass(frozen=True)
class РезультатСверкиFunPay:
    проверено: int
    завершено: int
    ручная_проверка: int
    отложено: int
    заказы: tuple[Заказ, ...]


class FunPayInboxConsumer:
    """Сверяет задачи оплаты с доверенным источником и резервирует склад."""

    def __init__(
        self, store, *,
        проверить_покупку: Callable[[str], РезультатПроверкиFunPay],
        загрузить_каталог: Callable[[], Sequence[Product]],
        проверить_возврат: Callable[[str], РезультатПроверкиВозвратаFunPay] | None = None,
        очередь: ОчередьЗадач | None = None,
    ) -> None:
        self._store = store
        self._очередь = очередь if очередь is not None else SQLiteОчередьЗадач(
            store, namespace="FunPay",
        )
        if self._очередь.namespace != "FunPay":
            raise ValueError("Очередь обработчика должна принадлежать FunPay")
        if проверить_возврат is not None and not callable(проверить_возврат):
            raise TypeError("Источник проверки возврата должен быть вызываемым")
        self._проверить_возврат = проверить_возврат
        self._проверить_покупку = проверить_покупку
        self._загрузить_каталог = загрузить_каталог

    def обработать(self, limit: int = 10) -> РезультатСверкиFunPay:
        self._очередь.восстановить_истёкшие()
        events = self._очередь.забрать(limit)
        done = manual = deferred = 0
        orders: list[Заказ] = []
        for event in events:
            try:
                if not self._валидное_событие(event):
                    if self._очередь.отправить_на_проверку(event, причина="invalid_event"):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if event.тип == "order_refunded":
                    order = self._сверить_возврат(event)
                    if order is None:
                        if self._очередь.отправить_на_проверку(event, причина="refund_unconfirmed"):
                            manual += 1
                        else:
                            deferred += 1
                        continue
                    if order is False or not self._очередь.завершить(event):
                        deferred += 1
                        continue
                    orders.append(order)
                    done += 1
                    continue
                result = self._проверить_покупку(event.заказ_id)
                if type(result) is РезультатПроверкиFunPay and result.причина == "link_unavailable":
                    if отправить_после_сбоя(self._очередь, event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if (
                    type(result) is not РезультатПроверкиFunPay
                    or type(result.покупка) is not ПодтверждённаяПокупка
                    or result.покупка.площадка != "FunPay"
                    or result.покупка.заказ_id != event.заказ_id
                ):
                    if self._очередь.отправить_на_проверку(event, причина="payment_unconfirmed"):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                catalog = self._загрузить_каталог()
                try:
                    order = проецировать_цифровую_покупку(result.покупка, catalog)
                except ValueError:
                    if self._очередь.отправить_на_проверку(event, причина="product_mapping_invalid"):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                current = self._store.получить_снимок_заказа("FunPay", event.заказ_id)
                reservation_id = "funpay-" + sha256(
                    f"FunPay:{event.заказ_id}".encode("ascii")
                ).hexdigest()
                reserved = self._store.создать_оплаченный_снимок_и_резервировать(
                    order, reservation_id,
                    ожидаемая_ревизия=current.ревизия if current is not None else None,
                    требуемый_claim=event,
                )
                if reserved is None:
                    self._очередь.отложить(event)
                    deferred += 1
                    continue
                if not self._очередь.завершить(event):
                    deferred += 1
                    continue
                orders.append(order)
                done += 1
            except (КонфликтРезервирования, НедостаточноЕдиниц) as exc:
                reason = "stock_insufficient" if isinstance(exc, НедостаточноЕдиниц) else "reservation_conflict"
                if self._очередь.отправить_на_проверку(event, причина=reason):
                    manual += 1
                else:
                    deferred += 1
            except Exception as exc:
                if отправить_после_сбоя(self._очередь, event):
                    manual += 1
                else:
                    deferred += 1
                logging.getLogger(__name__).warning(
                    "Сбой сверки события очереди FunPay (%s)", type(exc).__name__,
                )
        return РезультатСверкиFunPay(len(events), done, manual, deferred, tuple(orders))

    def _сверить_возврат(self, event: ТорговоеСобытие) -> Заказ | bool | None:
        """None означает ручную проверку, False — потерянную ревизию или claim."""
        if self._проверить_возврат is None:
            return None
        result = self._проверить_возврат(event.заказ_id)
        if type(result) is РезультатПроверкиВозвратаFunPay and result.причина == "link_unavailable":
            raise TimeoutError("Источник связи возврата временно недоступен")
        if (type(result) is not РезультатПроверкиВозвратаFunPay
                or type(result.возврат) is not ПодтверждённыйВозвратFunPay
                or result.возврат.заказ_id != event.заказ_id):
            return None
        try:
            order = проецировать_возврат_funpay(result.возврат, self._загрузить_каталог())
        except ValueError:
            return None
        current = self._store.получить_снимок_заказа("FunPay", event.заказ_id)
        if not self._store.сохранить_возврат_и_освободить_резерв(
            order, ожидаемая_ревизия=current.ревизия if current is not None else None,
            требуемый_claim=event,
        ):
            self._очередь.отложить(event)
            return False
        return order

    @staticmethod
    def _валидное_событие(event: ТорговоеСобытие) -> bool:
        if not isinstance(event, ТорговоеСобытие) or not event.claim_token:
            return False
        try:
            if event.тип == "order_refunded":
                expected = событие_возврата_funpay(event.заказ_id)
            else:
                expected = событие_оплаты_funpay(event.заказ_id)
        except ValueError:
            return False
        return event == expected
