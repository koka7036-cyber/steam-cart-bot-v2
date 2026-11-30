"""Тестовый магазин без сети и реальных выдач.

Все изменения заказа и склада проходят через SQLite-ядро. Fake-адаптеры
только доставляют заранее заданные события и результаты, не выполняя IO.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from services.sqlite_trading_store import (
    КонфликтРезервирования,
    НедостаточноЕдиниц,
    SQLiteТорговоеХранилище,
)
from services.trading_core import (
    Выдача,
    Заказ,
    СостояниеЗаказа,
    СостояниеВыдачи,
    ТорговоеСобытие,
)
from supplier_model import ПоставщикТолькоЧтение, ТоварПоставщика


@dataclass(frozen=True)
class СобытиеЗаказа:
    событие: ТорговоеСобытие
    заказ: Заказ


class ЛокальнаяПлощадка:
    """Очередь событий площадки, управляемая тестом."""

    def __init__(self) -> None:
        self._события: deque[СобытиеЗаказа] = deque()
        self._ошибка_опроса: RuntimeError | None = None
        self._заказы: dict[tuple[str, str], Заказ] = {}

    def добавить(self, событие: СобытиеЗаказа) -> None:
        self._заказы[(событие.заказ.площадка, событие.заказ.идентификатор)] = событие.заказ
        self._события.append(событие)

    def повторить(self, событие: СобытиеЗаказа) -> None:
        self.добавить(событие)

    def найти_заказ(self, площадка: str, заказ_id: str) -> Заказ | None:
        return self._заказы.get((площадка, заказ_id))

    def сорвать_следующий_опрос(self, ошибка: RuntimeError | None = None) -> None:
        self._ошибка_опроса = ошибка or TimeoutError("Локальный таймаут площадки")

    def получить_событие(self) -> СобытиеЗаказа | None:
        if self._ошибка_опроса is not None:
            ошибка, self._ошибка_опроса = self._ошибка_опроса, None
            raise ошибка
        return self._события.popleft() if self._события else None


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

    def __init__(self, состояния: list[СостояниеВыдачи] | None = None) -> None:
        self._состояния = deque(состояния or [СостояниеВыдачи.ВЫПОЛНЕНА])
        self.вызовы = 0

    def выполнить(self, выдача: Выдача) -> Выдача:
        self.вызовы += 1
        state = self._состояния.popleft() if self._состояния else СостояниеВыдачи.НЕИЗВЕСТНО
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
    ) -> None:
        self.хранилище = хранилище
        self.площадка = площадка
        self.выдача = выдача

    def обработать_следующее(self) -> str:
        incoming = self.площадка.получить_событие()
        duplicate = False
        if incoming is not None:
            duplicate = not self.хранилище.принять_событие(incoming.событие)
        claimed = self.хранилище.забрать_события(1)
        if not claimed:
            return "повтор_игнорирован" if duplicate else "очередь_пуста"
        event = claimed[0]
        order = self.площадка.найти_заказ(event.источник, event.заказ_id)
        if order is None and event.заказ_id:
            order = self.хранилище.получить_заказ(event.источник, event.заказ_id)
        if order is None:
            self._на_проверку(event)
            return "требуется_проверка"
        if event.тип == "payment_pending":
            if order.состояние is not СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ:
                self._на_проверку(event)
                return "требуется_проверка"
            self._завершить(event)
            return "ожидает_оплаты"
        if event.тип in {"cancelled", "refunded"}:
            reserve = self.хранилище.получить_резерв_заказа(order.площадка, order.идентификатор)
            if reserve is None:
                self._завершить(event)
                return "отмена_без_резерва"
            target = СостояниеЗаказа.ОТМЕНЁН if event.тип == "cancelled" else СостояниеЗаказа.ВОЗВРАТ
            try:
                self.хранилище.освободить_резерв(reserve.идентификатор, подтверждённое_состояние=target)
            except КонфликтРезервирования:
                self._на_проверку(event)
                return "требуется_проверка"
            self._завершить(event)
            return "резерв_освобождён"
        if event.тип != "paid":
            self._на_проверку(event)
            return "событие_пропущено"
        try:
            reserve = self.хранилище.получить_резерв_заказа(order.площадка, order.идентификатор)
            if reserve is not None and reserve.состояние.value == "released":
                self._на_проверку(event)
                return "требуется_проверка"
            if reserve is None:
                reserve = self.хранилище.создать(order, order.количество)
        except НедостаточноЕдиниц:
            self._отложить(event)
            return "недостаточно_товара"
        except КонфликтРезервирования:
            # Заказ с уже сохранённым intent нельзя повторно направлять в выдачу.
            existing = self.хранилище.получить_выдачу_заказа(order.площадка, order.идентификатор)
            if existing is not None:
                self._завершить(event)
                return "повтор_игнорирован"
            self._на_проверку(event)
            return "требуется_проверка"
        attempt, should_send = self.хранилище.начать_выдачу(
            order, reserve.идентификатор, event.ключ_идемпотентности
        )
        if not should_send:
            self._завершить(event)
            return "повтор_игнорирован"
        result = self.выдача.выполнить(attempt)
        self.хранилище.зафиксировать_результат_выдачи(result)
        self._завершить(event)
        return result.состояние.value

    def _завершить(self, event: ТорговоеСобытие) -> bool:
        return self.хранилище.завершить_событие(
            event.источник, event.идентификатор, claim_token=event.claim_token,
        )

    def _на_проверку(self, event: ТорговоеСобытие) -> bool:
        return self.хранилище.отправить_событие_на_проверку(
            event.источник, event.идентификатор, claim_token=event.claim_token,
        )

    def _отложить(self, event: ТорговоеСобытие) -> bool:
        return self.хранилище.отложить_событие(
            event.источник, event.идентификатор, claim_token=event.claim_token,
        )
