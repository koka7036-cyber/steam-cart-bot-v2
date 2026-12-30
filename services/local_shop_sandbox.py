"""Тестовый магазин без сети и реальных выдач.

Все изменения заказа и склада проходят через SQLite-ядро. Fake-адаптеры
только доставляют заранее заданные события и результаты, не выполняя IO.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
import re
from uuid import uuid4

from services.sqlite_trading_store import (
    КонфликтРезервирования,
    НедостаточноЕдиниц,
    SQLiteТорговоеХранилище,
)
from services.delivery_execution import ИсполнительВыдачи
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.trading_core import (
    Выдача,
    Заказ,
    СостояниеЗаказа,
    СостояниеВыдачи,
    ТорговоеСобытие,
    Резерв,
    ШинаСобытий,
)
from supplier_model import ПоставщикТолькоЧтение, ТоварПоставщика


@dataclass(frozen=True)
class СобытиеЗаказа:
    событие: ТорговоеСобытие
    заказ: Заказ


@dataclass(frozen=True)
class _Платёж:
    платёж_id: str
    заказ: Заказ
    сумма: Decimal
    валюта: str
    состояние: str = "pending"


class ЛокальныйПлатёжныйШлюз:
    """Синтетический шлюз для сценариев; не выполняет финансовый IO."""

    _PAYMENT_ID = re.compile(r"[A-Za-z0-9_-]{1,96}\Z", re.ASCII)
    _CURRENCY = re.compile(r"[A-Z]{3}\Z", re.ASCII)

    def __init__(self) -> None:
        self._платежи: dict[str, _Платёж] = {}

    def создать_платёж(
        self, заказ: Заказ, платёж_id: str, сумма: str | int | Decimal, валюта: str,
    ) -> СобытиеЗаказа:
        if not isinstance(заказ, Заказ) or заказ.состояние is not СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ:
            raise ValueError("Для fake платежа требуется неоплаченный заказ")
        if not isinstance(платёж_id, str) or not self._PAYMENT_ID.fullmatch(платёж_id):
            raise ValueError("Идентификатор fake платежа задан некорректно")
        if not isinstance(валюта, str) or not self._CURRENCY.fullmatch(валюта):
            raise ValueError("Валюта fake платежа задана некорректно")
        if isinstance(сумма, bool) or isinstance(сумма, float):
            raise ValueError("Сумма fake платежа задана некорректно")
        try:
            amount = Decimal(сумма)
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Сумма fake платежа задана некорректно") from None
        if not amount.is_finite() or amount <= 0 or amount > Decimal("1000000000000"):
            raise ValueError("Сумма fake платежа задана некорректно")
        normalized_order = replace(заказ, состояние=СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ)
        payment = _Платёж(платёж_id, normalized_order, amount, валюта)
        existing = self._платежи.get(платёж_id)
        if existing is not None:
            if replace(existing, состояние="pending") != payment:
                raise ValueError("Повтор fake платежа не совпадает с исходными параметрами")
            payment = existing
        else:
            self._платежи[платёж_id] = payment
        kind = {"pending": "payment_pending", "paid": "paid", "failed": "payment_failed"}[payment.состояние]
        return self._событие(payment, kind)

    def подтвердить_оплату(self, платёж_id: str) -> СобытиеЗаказа:
        return self._завершить_платёж(платёж_id, "paid")

    def отклонить_оплату(self, платёж_id: str) -> СобытиеЗаказа:
        return self._завершить_платёж(платёж_id, "failed")

    def _завершить_платёж(self, платёж_id: str, состояние: str) -> СобытиеЗаказа:
        if not isinstance(платёж_id, str) or not self._PAYMENT_ID.fullmatch(платёж_id):
            raise ValueError("Идентификатор fake платежа задан некорректно")
        payment = self._платежи.get(платёж_id)
        if payment is None:
            raise ValueError("Fake платеж не найден")
        if payment.состояние not in {"pending", состояние}:
            raise ValueError("Fake платеж уже завершён противоположным исходом")
        if payment.состояние == "pending":
            payment = replace(payment, состояние=состояние)
            self._платежи[платёж_id] = payment
        kind = "paid" if состояние == "paid" else "payment_failed"
        return self._событие(payment, kind)

    @staticmethod
    def _событие(payment: _Платёж, kind: str) -> СобытиеЗаказа:
        state = (
            СостояниеЗаказа.ОПЛАЧЕН
            if kind == "paid"
            else СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ
        )
        order = replace(payment.заказ, состояние=state)
        event_id = f"fake-payment:{payment.платёж_id}:{kind}"
        return СобытиеЗаказа(
            ТорговоеСобытие(
                order.площадка, event_id, kind, event_id, order.идентификатор,
            ),
            order,
        )


class ЛокальнаяПлощадка:
    """Очередь событий площадки, управляемая тестом."""

    def __init__(self) -> None:
        self._события: deque[СобытиеЗаказа] = deque()
        self._ошибка_опроса: Exception | None = None
        self._заказы: dict[tuple[str, str, str], Заказ] = {}
        self._последние_заказы: dict[tuple[str, str], Заказ] = {}

    def запомнить_заказ(self, заказ: Заказ) -> None:
        self._последние_заказы[(заказ.площадка, заказ.идентификатор)] = заказ

    def добавить(self, событие: СобытиеЗаказа, *, обновить_снимок: bool = True) -> None:
        key = (событие.заказ.площадка, событие.заказ.идентификатор)
        self._заказы[(*key, событие.событие.идентификатор)] = событие.заказ
        if обновить_снимок:
            self.запомнить_заказ(событие.заказ)
        self._события.append(событие)

    def повторить(self, событие: СобытиеЗаказа) -> None:
        key = (событие.заказ.площадка, событие.заказ.идентификатор)
        if key not in self._последние_заказы:
            self.запомнить_заказ(событие.заказ)
        self.добавить(событие, обновить_снимок=False)

    def найти_заказ(self, площадка: str, заказ_id: str, event_id: str) -> Заказ | None:
        return self._заказы.get((площадка, заказ_id, event_id))

    def последний_заказ(self, площадка: str, заказ_id: str) -> Заказ | None:
        return self._последние_заказы.get((площадка, заказ_id))

    def сорвать_следующий_опрос(self, ошибка: Exception | None = None) -> None:
        self._ошибка_опроса = ошибка or TimeoutError("Локальный таймаут площадки")

    def получить_событие(self) -> СобытиеЗаказа | None:
        if self._ошибка_опроса is not None:
            ошибка, self._ошибка_опроса = self._ошибка_опроса, None
            raise ошибка
        return self._события.popleft() if self._события else None


class ЛокальныйАдаптерЛотов:
    """Изменяет только синтетический лот в транзакции тестовой студии."""

    def применить(self, connection, payload, encoded, expected_revision):
        if (payload.get("platform"), payload.get("listing"), payload.get("product")) != (
            "FunPay", "900004", "sandbox-queue-product",
        ):
            raise ValueError("Разрешён только синтетический тестовый лот.")
        listing = connection.execute("SELECT revision FROM sandbox_listings WHERE platform=? AND listing=?",
                                     (payload["platform"], payload["listing"])).fetchone()
        revision = listing[0] if listing else 0
        if revision != expected_revision:
            raise ValueError("Тестовый лот уже изменён. Подготовьте новое предложение после сверки.")
        if listing:
            connection.execute("UPDATE sandbox_listings SET payload=?,revision=revision+1 WHERE platform=? AND listing=? AND revision=?",
                               (encoded, payload["platform"], payload["listing"], revision))
        else:
            connection.execute("INSERT INTO sandbox_listings VALUES(?,?,?,1)",
                               (payload["platform"], payload["listing"], encoded))


class ЛокальныйПоставщик(ПоставщикТолькоЧтение):
    """Fake каталога поставщика; не имеет методов покупки или изменения склада."""

    def __init__(
        self,
        имя: str,
        товары: tuple[ТоварПоставщика, ...] = (),
        *,
        ошибка: Exception | None = None,
    ) -> None:
        self.имя = имя
        self._товары = tuple(товары)
        self._ошибка = ошибка
        self.вызовы = 0

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        self.вызовы += 1
        if self._ошибка is not None:
            raise self._ошибка
        return self._товары


class ЛокальнаяВыдача:
    """Fake выдачи с настраиваемым ответом; сетевых действий нет."""

    def __init__(self, состояния: list[СостояниеВыдачи | Exception] | None = None) -> None:
        self._состояния = deque(состояния or [СостояниеВыдачи.ВЫПОЛНЕНА])
        self.вызовы = 0

    def выполнить(self, выдача: Выдача) -> Выдача:
        self.вызовы += 1
        state = self._состояния.popleft() if self._состояния else СостояниеВыдачи.НЕИЗВЕСТНО
        if isinstance(state, Exception):
            raise state
        return Выдача(
            выдача.идентификатор,
            выдача.заказ_id,
            выдача.резерв_id,
            выдача.ключ_идемпотентности,
            state,
        )


class ЛокальныйМагазин:
    """Минимальный сценарный исполнитель поверх настоящего тестового ядра."""

    def __init__(
        self,
        хранилище: SQLiteТорговоеХранилище,
        площадка: ЛокальнаяПлощадка,
        выдача: ЛокальнаяВыдача,
        *,
        namespace: str = "FakeMarket",
        резервировать_точные_единицы: Callable[[Заказ, str], Резерв] | None = None,
    ) -> None:
        if резервировать_точные_единицы is not None and not callable(
            резервировать_точные_единицы,
        ):
            raise ValueError("Точный резерв тестового магазина должен быть вызываемым адаптером")
        self.хранилище = хранилище
        self.площадка = площадка
        self.выдача = выдача
        self._резервировать_точные_единицы = резервировать_точные_единицы
        self.очередь = SQLiteОчередьЗадач(
            хранилище,
            namespace=namespace,
            retry_base_seconds=0,
            retry_max_seconds=0,
        )
        self.шина: ШинаСобытий = self.очередь

    def обработать_следующее(self) -> str:
        incoming = self.площадка.получить_событие()
        duplicate = False
        if incoming is not None:
            duplicate = not self.шина.опубликовать(incoming.событие)
        claimed = self.очередь.забрать(1)
        if not claimed:
            return "повтор_игнорирован" if duplicate else "очередь_пуста"
        event = claimed[0]
        try:
            return self._обработать_событие(event)
        except КонфликтРезервирования as exc:
            if "Аренда события истекла" in str(exc):
                return "аренда_события_утеряна"
            raise

    def _обработать_событие(self, event: ТорговоеСобытие) -> str:
        order = self.площадка.найти_заказ(
            event.источник, event.заказ_id, event.идентификатор,
        )
        if order is None and event.заказ_id:
            order = self.площадка.последний_заказ(event.источник, event.заказ_id)
        operational_order = self.хранилище.получить_заказ(event.источник, event.заказ_id)
        if (
            event.тип == "paid"
            and operational_order is not None
            and operational_order.состояние in {
                СостояниеЗаказа.ВЫДАН,
                СостояниеЗаказа.ЗАВЕРШЁН,
            }
        ):
            delivery = self.хранилище.получить_выдачу_заказа(event.источник, event.заказ_id)
            if (
                delivery is not None
                and delivery.ключ_идемпотентности == event.ключ_идемпотентности
                and order is not None
                and order.товар_id == operational_order.товар_id
                and order.количество == operational_order.количество
                and order.состояние in {
                    СостояниеЗаказа.ОПЛАЧЕН,
                    СостояниеЗаказа.В_ОБРАБОТКЕ,
                    СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
                    СостояниеЗаказа.ВЫДАЁТСЯ,
                }
            ):
                self._перевести_или_потерять(self._завершить(event))
                return "повтор_игнорирован"
        if operational_order is not None and operational_order.состояние in {
            СостояниеЗаказа.ВЫДАН,
            СостояниеЗаказа.ЗАВЕРШЁН,
            СостояниеЗаказа.ОТМЕНЁН,
            СостояниеЗаказа.ВОЗВРАТ,
            СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА,
        }:
            self._перевести_или_потерять(self._на_проверку(event))
            return "требуется_проверка"
        if order is None:
            order = operational_order
        if order is None:
            self._перевести_или_потерять(self._на_проверку(event))
            return "требуется_проверка"
        current = self.площадка.последний_заказ(event.источник, event.заказ_id) or operational_order
        if event.тип in {"payment_pending", "payment_failed"} and current is not None and current.состояние in {
            СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ,
        }:
            self._перевести_или_потерять(self._на_проверку(event))
            return "требуется_проверка"
        if event.тип == "paid":
            if (current is None or current.состояние not in {
                СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.В_ОБРАБОТКЕ,
                СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, СостояниеЗаказа.ВЫДАЁТСЯ,
            } or (current.товар_id, current.количество, current.ключ_идемпотентности)
                    != (order.товар_id, order.количество, order.ключ_идемпотентности)):
                self._перевести_или_потерять(self._на_проверку(event))
                return "требуется_проверка"
        if event.тип == "payment_pending":
            if (
                order.состояние is not СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ
                or operational_order is not None
            ):
                self._перевести_или_потерять(self._на_проверку(event))
                return "требуется_проверка"
            self._перевести_или_потерять(self._завершить(event))
            return "ожидает_оплаты"
        if event.тип == "payment_failed":
            if (
                order.состояние is not СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ
                or operational_order is not None
            ):
                self._перевести_или_потерять(self._на_проверку(event))
                return "требуется_проверка"
            self._перевести_или_потерять(self._завершить(event))
            return "оплата_не_прошла"
        if event.тип in {"cancelled", "refunded"}:
            target = СостояниеЗаказа.ОТМЕНЁН if event.тип == "cancelled" else СостояниеЗаказа.ВОЗВРАТ
            if order.состояние is not target:
                self._перевести_или_потерять(self._на_проверку(event))
                return "требуется_проверка"
            reserve = self.хранилище.получить_резерв_заказа(order.площадка, order.идентификатор)
            if reserve is None:
                self._перевести_или_потерять(self._завершить(event))
                return "отмена_без_резерва"
            try:
                self.хранилище.освободить_резерв(reserve.идентификатор, подтверждённое_состояние=target)
            except КонфликтРезервирования:
                self._перевести_или_потерять(self._на_проверку(event))
                return "требуется_проверка"
            self._перевести_или_потерять(self._завершить(event))
            return "резерв_освобождён"
        if event.тип != "paid":
            self._перевести_или_потерять(self._на_проверку(event))
            return "событие_пропущено"
        if operational_order is not None and (
            operational_order.состояние in {
                СостояниеЗаказа.ОТМЕНЁН,
                СостояниеЗаказа.ВОЗВРАТ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
                СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА,
                СостояниеЗаказа.ЗАВЕРШЁН,
            }
            or (
                operational_order.состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
                and order.состояние is not СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
                and self.хранилище.получить_выдачу_заказа(
                    event.источник, event.заказ_id,
                ) is None
            )
        ):
            self._перевести_или_потерять(self._на_проверку(event))
            return "требуется_проверка"
        if order.состояние not in {
            СостояниеЗаказа.ОПЛАЧЕН,
            СостояниеЗаказа.В_ОБРАБОТКЕ,
            СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
            СостояниеЗаказа.ВЫДАЁТСЯ,
        }:
            self._перевести_или_потерять(self._на_проверку(event))
            return "требуется_проверка"
        try:
            reserve = self.хранилище.получить_резерв_заказа(order.площадка, order.идентификатор)
            if reserve is not None and reserve.состояние.value == "released":
                self._перевести_или_потерять(self._на_проверку(event))
                return "требуется_проверка"
            if reserve is None:
                if self._резервировать_точные_единицы is None:
                    reserve = self.хранилище.создать(order, order.количество)
                else:
                    reserve = self._резервировать_точные_единицы(order, uuid4().hex)
        except НедостаточноЕдиниц:
            self._перевести_или_потерять(self._отложить(event))
            return "недостаточно_товара"
        except КонфликтРезервирования:
            # Заказ с уже сохранённым intent нельзя повторно направлять в выдачу.
            existing = self.хранилище.получить_выдачу_заказа(order.площадка, order.идентификатор)
            if existing is not None:
                self._перевести_или_потерять(self._завершить(event))
                return "повтор_игнорирован"
            self._перевести_или_потерять(self._на_проверку(event))
            return "требуется_проверка"
        result, first_call = ИсполнительВыдачи(self.хранилище).выполнить(
            order, reserve, event.ключ_идемпотентности, self.выдача.выполнить,
        )
        if not first_call:
            self._перевести_или_потерять(self._завершить(event))
            return "повтор_игнорирован"
        self._перевести_или_потерять(self._завершить(event))
        return result.состояние.value

    def _завершить(self, event: ТорговоеСобытие) -> bool:
        return self.очередь.завершить(event)

    def _на_проверку(self, event: ТорговоеСобытие) -> bool:
        return self.очередь.отправить_на_проверку(event)

    def _отложить(self, event: ТорговоеСобытие) -> bool:
        return self.очередь.отложить(event)

    @staticmethod
    def _перевести_или_потерять(успешно: bool) -> None:
        if not успешно:
            raise КонфликтРезервирования("Аренда события истекла или передана другому обработчику")
