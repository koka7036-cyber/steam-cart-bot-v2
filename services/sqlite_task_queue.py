"""Долговечная очередь задач поверх проверенного SQLite inbox ядра."""
from __future__ import annotations

import logging
import math

from services.trading_core import ТорговоеСобытие

МАКСИМУМ_ПОПЫТОК_СВЕРКИ = 8


def отправить_после_сбоя(очередь, задача: ТорговоеСобытие) -> bool:
    """Вернуть True только при переводе текущего claim на ручную проверку."""
    if not isinstance(задача, ТорговоеСобытие) or задача.попытка < 1:
        raise ValueError("Для повтора требуется захваченная задача с номером попытки")
    if задача.попытка >= МАКСИМУМ_ПОПЫТОК_СВЕРКИ:
        moved = очередь.отправить_на_проверку(задача, причина="retry_exhausted")
        if moved:
            logging.getLogger(__name__).warning(
                "Сверка %s остановлена после %s попыток. Требуется ручная проверка.",
                задача.источник, задача.попытка,
            )
        return moved
    очередь.отложить(задача)
    return False


class SQLiteОчередьЗадач:
    """Очередь нормализованных задач с дедупликацией, lease и fencing token.

    Очередь не хранит произвольный payload и не исполняет задачу. Вызвавший код
    обязан валидировать задачу до постановки и обработать claim отдельно.
    """

    def __init__(
        self,
        хранилище,
        *,
        namespace: str = "core-task",
        retry_base_seconds: float = 1,
        retry_max_seconds: float = 300,
    ) -> None:
        if not isinstance(namespace, str) or not namespace.strip():
            raise ValueError("пространство очереди обязательно")
        for value, label in (
            (retry_base_seconds, "Базовая задержка повтора"),
            (retry_max_seconds, "Максимальная задержка повтора"),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
                or value > 86_400
            ):
                raise ValueError(f"{label} должна быть от 0 до 86400 секунд")
        if retry_max_seconds < retry_base_seconds:
            raise ValueError("Максимальная задержка не может быть меньше базовой")
        required = (
            "принять_событие", "забрать_события", "продлить_аренду",
            "завершить_событие", "отложить_событие",
            "отправить_событие_на_проверку", "восстановить_прерванные_события",
            "сводка_очереди",
        )
        if any(not callable(getattr(хранилище, name, None)) for name in required):
            raise ValueError("хранилище не реализует контракт durable inbox")
        self._хранилище = хранилище
        self.namespace = namespace.strip()
        self._retry_base_seconds = float(retry_base_seconds)
        self._retry_max_seconds = float(retry_max_seconds)

    def поставить(self, событие: ТорговоеСобытие) -> bool:
        if not isinstance(событие, ТорговоеСобытие):
            raise ValueError("в очередь принимаются только нормализованные задачи")
        if событие.источник != self.namespace:
            raise ValueError("задача не принадлежит пространству этой очереди")
        return self._хранилище.принять_событие(событие)

    def опубликовать(self, событие: ТорговоеСобытие) -> bool:
        """Долговечно опубликовать событие через inbox выбранного пространства."""
        return self.поставить(событие)

    def забрать(self, limit: int = 10, *, lease_seconds: float = 60) -> tuple[ТорговоеСобытие, ...]:
        return self._хранилище.забрать_события(
            limit, источник=self.namespace, lease_seconds=lease_seconds,
        )

    def продлить(self, задача: ТорговоеСобытие, *, lease_seconds: float = 60) -> bool:
        self._проверить_claim(задача)
        return self._хранилище.продлить_аренду(
            задача.источник, задача.идентификатор, задача.claim_token,
            lease_seconds=lease_seconds,
        )

    def завершить(self, задача: ТорговоеСобытие) -> bool:
        self._проверить_claim(задача)
        return self._хранилище.завершить_событие(
            задача.источник, задача.идентификатор, claim_token=задача.claim_token,
        )

    def отложить(
        self, задача: ТорговоеСобытие, *, задержка_секунд: float | None = None,
    ) -> bool:
        self._проверить_claim(задача)
        delay = (
            self._задержка_повтора(задача.попытка)
            if задержка_секунд is None else задержка_секунд
        )
        return self._хранилище.отложить_событие(
            задача.источник,
            задача.идентификатор,
            claim_token=задача.claim_token,
            delay_seconds=delay,
        )

    def _задержка_повтора(self, попытка: int) -> float:
        if self._retry_base_seconds == 0:
            return 0
        multiplier = 2 ** min(max(0, попытка - 1), 20)
        return min(self._retry_max_seconds, self._retry_base_seconds * multiplier)

    def отправить_на_проверку(self, задача: ТорговоеСобытие, *, причина: str | None = None) -> bool:
        self._проверить_claim(задача)
        return self._хранилище.отправить_событие_на_проверку(
            задача.источник, задача.идентификатор, claim_token=задача.claim_token,
            **({"причина": причина} if причина is not None else {}),
        )

    def восстановить_истёкшие(self) -> int:
        return self._хранилище.восстановить_прерванные_события(источник=self.namespace)

    def сводка(self, *, включить_аренды: bool = False) -> dict[str, int]:
        """Получить безопасные агрегаты очереди без event/order ID и payload."""
        if включить_аренды:
            return self._хранилище.сводка_очереди(self.namespace, включить_аренды=True)
        return self._хранилище.сводка_очереди(self.namespace)

    def _проверить_claim(self, задача: ТорговоеСобытие) -> None:
        if not isinstance(задача, ТорговоеСобытие):
            raise ValueError("требуется задача из очереди")
        if задача.источник != self.namespace:
            raise ValueError("задача не принадлежит пространству этой очереди")
        if not задача.claim_token:
            raise ValueError("для операции требуется fencing token claim")
