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


@dataclass(frozen=True)
class СобытиеЗаказа:
    событие: ТорговоеСобытие
    заказ: Заказ


class ЛокальнаяПлощадка:
    """Очередь событий площадки, управляемая тестом."""

    def __init__(self) -> None:
        self._события: deque[СобытиеЗаказа] = deque()
        self._ошибка_опроса: RuntimeError | None = None

    def добавить(self, событие: СобытиеЗаказа) -> None:
        self._события.append(событие)

    def повторить(self, событие: СобытиеЗаказа) -> None:
        self._события.append(событие)

    def сорвать_следующий_опрос(self, ошибка: RuntimeError | None = None) -> None:
        self._ошибка_опроса = ошибка or TimeoutError("Локальный таймаут площадки")

    def получить_событие(self) -> СобытиеЗаказа | None:
        if self._ошибка_опроса is not None:
            ошибка, self._ошибка_опроса = self._ошибка_опроса, None
            raise ошибка
        return self._события.popleft() if self._события else None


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
        queued = self.площадка.получить_событие()
        if queued is None:
            return "очередь_пуста"
        event, order = queued.событие, queued.заказ
        if event.тип in {"cancelled", "refunded"}:
            reserve = self.хранилище.получить_резерв_заказа(order.площадка, order.идентификатор)
            if reserve is None:
                return "отмена_без_резерва"
            target = СостояниеЗаказа.ОТМЕНЁН if event.тип == "cancelled" else СостояниеЗаказа.ВОЗВРАТ
            self.хранилище.освободить_резерв(reserve.идентификатор, подтверждённое_состояние=target)
            return "резерв_освобождён"
        if event.тип != "paid":
            return "событие_пропущено"
        try:
            reserve = self.хранилище.создать(order, order.количество)
        except НедостаточноЕдиниц:
            return "недостаточно_товара"
        except КонфликтРезервирования:
            # Заказ с уже сохранённым intent нельзя повторно направлять в выдачу.
            existing = self.хранилище.получить_выдачу_заказа(order.площадка, order.идентификатор)
            if existing is not None:
                return "повтор_игнорирован"
            raise
        attempt, should_send = self.хранилище.начать_выдачу(
            order, reserve.идентификатор, event.ключ_идемпотентности
        )
        if not should_send:
            return "повтор_игнорирован"
        result = self.выдача.выполнить(attempt)
        self.хранилище.зафиксировать_результат_выдачи(result)
        return result.состояние.value
