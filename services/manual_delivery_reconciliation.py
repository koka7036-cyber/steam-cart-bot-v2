"""Fail-closed сервис авторизованной ручной сверки внешней выдачи."""
from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import СостояниеВыдачи


class КатегорияРучнойПроверки(StrEnum):
    """Источник, который администратор использовал при внешней проверке."""

    STEAM_HISTORY = "steam_history"
    ASF_STATUS = "asf_status"
    MARKETPLACE_STATUS = "marketplace_status"
    SUPPLIER_STATUS = "supplier_status"
    OTHER_READ_ONLY = "other_read_only"


class АдминистративнаяСверкаВыдачи:
    """Проверить оператора перед делегированием атомарной фиксации в store.

    Проверка полномочий должна быть внедрена доверенным интерфейсом из его
    аутентифицированного контекста. Класс не читает пользовательскую
    конфигурацию, не выполняет запросы к внешним системам и не подключён к runtime.
    """

    def __init__(
        self,
        store: SQLiteТорговоеХранилище,
        проверить_администратора: Callable[[int], bool],
    ) -> None:
        if not callable(getattr(store, "сверить_внешнюю_выдачу", None)):
            raise TypeError("Хранилище не поддерживает ручную сверку внешней выдачи")
        if not callable(проверить_администратора):
            raise TypeError("Проверка полномочий администратора обязательна")
        self._store = store
        self._проверить_администратора = проверить_администратора

    def сверить(
        self,
        *,
        operator_id: int,
        delivery_id: str,
        provider: str,
        reference: str,
        result: СостояниеВыдачи,
        evidence_source: КатегорияРучнойПроверки,
    ) -> bool:
        if (
            isinstance(operator_id, bool)
            or not isinstance(operator_id, int)
            or not 0 < operator_id < (1 << 63)
        ):
            raise ValueError("ID оператора ручной сверки задан некорректно")
        if not isinstance(evidence_source, КатегорияРучнойПроверки):
            raise ValueError("Категория источника ручной сверки не поддерживается")
        try:
            authorized = self._проверить_администратора(operator_id)
        except Exception:
            raise PermissionError("Не удалось подтвердить полномочия администратора") from None
        if authorized is not True:
            raise PermissionError("Оператор не имеет права выполнять ручную сверку")
        return self._store.сверить_внешнюю_выдачу(
            delivery_id,
            provider,
            reference,
            result,
            operator_id=operator_id,
            evidence_source=evidence_source.value,
        )
