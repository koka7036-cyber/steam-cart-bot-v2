"""Явный безопасный порядок восстановления состояния торгового ядра."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable

from services.sqlite_task_queue import SQLiteОчередьЗадач


class ОшибкаВосстановленияТорговогоЯдра(RuntimeError):
    """Восстановление не запущено из-за небезопасных исходных условий."""


@dataclass(frozen=True, slots=True)
class ОтчётВосстановленияТорговогоЯдра:
    """Количество локальных переходов состояния, выполненных при запуске."""

    незавершённых_выдач_переведено_в_unknown: int
    истёкших_событий: tuple[tuple[str, int], ...]


class МенеджерВосстановленияТорговогоЯдра:
    """Восстанавливает SQLite ledger только после явного offline-подтверждения.

    Компонент не обращается к адаптерам площадок или доставки. Его вызывающая
    сторона отвечает за подтверждение, что предыдущий процесс уже остановлен.
    В production runtime менеджер вызывается из ``bot.py:run_bot()`` после
    singleton/deployment guards и блокировки каталога данных, до фоновых workers.
    Сейчас восстанавливается только пространство очереди ``Playerok``.
    """

    def __init__(self, хранилище, *, пространства: Iterable[str]) -> None:
        if isinstance(пространства, (str, bytes)):
            raise ValueError("Пространства очередей передаются отдельным списком")
        try:
            names = tuple(пространства)
        except TypeError as exc:
            raise ValueError("Пространства очередей должны быть перечислением") from exc

        if any(not isinstance(name, str) or not name.strip() for name in names):
            raise ValueError("Имя пространства очереди обязательно")
        normalized = tuple(name.strip() for name in names)
        if len(set(normalized)) != len(normalized):
            raise ValueError("Пространства очередей не должны повторяться")

        recover_deliveries = getattr(хранилище, "восстановить_прерванные_выдачи", None)
        if not callable(recover_deliveries):
            raise ValueError("Хранилище не реализует восстановление прерванных выдач")

        self._хранилище = хранилище
        self._очереди = tuple(
            SQLiteОчередьЗадач(хранилище, namespace=name)
            for name in sorted(normalized)
        )

    def восстановить_перед_запуском(
        self, *, старый_процесс_остановлен: bool,
    ) -> ОтчётВосстановленияТорговогоЯдра:
        """Закрыть прерванные попытки как unknown и вернуть истёкшие claims.

        Требуется именно ``True`` типа bool. Проверка выполняется до любых
        записей, поскольку конкурентный старый процесс мог бы продолжать
        выполнять внешнюю выдачу.
        """
        if старый_процесс_остановлен is not True:
            raise ОшибкаВосстановленияТорговогоЯдра(
                "Восстановление запрещено: подтвердите, что старый процесс остановлен"
            )

        delivery_count = self._хранилище.восстановить_прерванные_выдачи()
        event_counts = tuple(
            (queue.namespace, queue.восстановить_истёкшие())
            for queue in self._очереди
        )
        return ОтчётВосстановленияТорговогоЯдра(delivery_count, event_counts)
