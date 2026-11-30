"""Долговечная очередь задач поверх проверенного SQLite inbox ядра."""
from __future__ import annotations

from services.trading_core import ТорговоеСобытие


class SQLiteОчередьЗадач:
    """Очередь нормализованных задач с дедупликацией, lease и fencing token.

    Очередь не хранит произвольный payload и не исполняет задачу. Вызвавший код
    обязан валидировать задачу до постановки и обработать claim отдельно.
    """

    def __init__(self, хранилище, *, namespace: str = "core-task") -> None:
        if not isinstance(namespace, str) or not namespace.strip():
            raise ValueError("пространство очереди обязательно")
        required = (
            "принять_событие", "забрать_события", "продлить_аренду",
            "завершить_событие", "отложить_событие",
            "отправить_событие_на_проверку", "восстановить_прерванные_события",
        )
        if any(not callable(getattr(хранилище, name, None)) for name in required):
            raise ValueError("хранилище не реализует контракт durable inbox")
        self._хранилище = хранилище
        self.namespace = namespace.strip()

    def поставить(self, событие: ТорговоеСобытие) -> bool:
        if not isinstance(событие, ТорговоеСобытие):
            raise ValueError("в очередь принимаются только нормализованные задачи")
        if событие.источник != self.namespace:
            raise ValueError("задача не принадлежит пространству этой очереди")
        return self._хранилище.принять_событие(событие)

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

    def отложить(self, задача: ТорговоеСобытие) -> bool:
        self._проверить_claim(задача)
        return self._хранилище.отложить_событие(
            задача.источник, задача.идентификатор, claim_token=задача.claim_token,
        )

    def отправить_на_проверку(self, задача: ТорговоеСобытие) -> bool:
        self._проверить_claim(задача)
        return self._хранилище.отправить_событие_на_проверку(
            задача.источник, задача.идентификатор, claim_token=задача.claim_token,
        )

    def восстановить_истёкшие(self) -> int:
        return self._хранилище.восстановить_прерванные_события(источник=self.namespace)

    def _проверить_claim(self, задача: ТорговоеСобытие) -> None:
        if not isinstance(задача, ТорговоеСобытие):
            raise ValueError("требуется задача из очереди")
        if задача.источник != self.namespace:
            raise ValueError("задача не принадлежит пространству этой очереди")
        if not задача.claim_token:
            raise ValueError("для операции требуется fencing token claim")
