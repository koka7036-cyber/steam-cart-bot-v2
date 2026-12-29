"""Общие доменные контракты торгового ядра без сетевых операций.

Контракты служат совместимым слоем для существующих FunPay и Playerok ledger.
Они не заменяют хранилища и не отправляют товар.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from collections.abc import Iterable
from typing import Protocol, runtime_checkable


class СостояниеЗаказа(StrEnum):
    НОВЫЙ = "new"
    ОЖИДАЕТ_ОПЛАТЫ = "awaiting_payment"
    ОПЛАЧЕН = "paid"
    В_ОБРАБОТКЕ = "processing"
    РЕЗЕРВ_СОЗДАН = "reserved"
    ВЫДАЁТСЯ = "sending"
    ВЫДАН = "delivered"
    ЗАВЕРШЁН = "completed"
    ОТМЕНЁН = "cancelled"
    ВОЗВРАТ = "refunded"
    РУЧНАЯ_ПРОВЕРКА = "manual_review"
    ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА = "delivery_uncertain"


СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ = frozenset({
    СостояниеЗаказа.ОПЛАЧЕН.value, СостояниеЗаказа.В_ОБРАБОТКЕ.value,
    СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value, СостояниеЗаказа.ВЫДАЁТСЯ.value,
})
ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ = "in_progress"


class СостояниеРезерва(StrEnum):
    СОЗДАН = "reserved"
    ИСПОЛЬЗОВАН = "consumed"
    ОСВОБОЖДЁН = "released"
    РУЧНАЯ_ПРОВЕРКА = "manual_review"


class СостояниеВыдачи(StrEnum):
    ОЖИДАЕТ = "pending"
    ВЫПОЛНЯЕТСЯ = "sending"
    ВЫПОЛНЕНА = "delivered"
    НЕИЗВЕСТНО = "unknown"
    ОШИБКА = "failed"
    РУЧНАЯ_ПРОВЕРКА = "manual_review"


@dataclass(frozen=True)
class Заказ:
    """Нормализованная идентичность заказа, привязанная к источнику."""

    площадка: str
    идентификатор: str
    товар_id: str
    количество: int
    состояние: СостояниеЗаказа
    ключ_идемпотентности: str

    def __post_init__(self) -> None:
        for name in ("площадка", "идентификатор", "товар_id", "ключ_идемпотентности"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} заказа обязателен")
            object.__setattr__(self, name, value.strip())
        if (
            not isinstance(self.количество, int)
            or isinstance(self.количество, bool)
            or self.количество < 1
        ):
            raise ValueError("Количество заказа должно быть положительным целым числом")
        if not isinstance(self.состояние, СостояниеЗаказа):
            raise ValueError("Состояние заказа задано некорректно")


@dataclass(frozen=True)
class СнимокЗаказа:
    """CAS-версия прочитанного внешнего заказа, изолированная от резерва."""

    заказ: Заказ
    ревизия: int

    def __post_init__(self) -> None:
        if not isinstance(self.заказ, Заказ):
            raise ValueError("Снимок должен содержать нормализованный заказ")
        if isinstance(self.ревизия, bool) or not isinstance(self.ревизия, int) or self.ревизия < 1:
            raise ValueError("Ревизия снимка должна быть положительным целым числом")


@dataclass(frozen=True)
class Резерв:
    """Выделение уникальных складских единиц конкретному заказу."""

    идентификатор: str
    заказ_id: str
    товар_id: str
    единицы: tuple[str, ...]
    состояние: СостояниеРезерва = СостояниеРезерва.СОЗДАН

    def __post_init__(self) -> None:
        for name in ("идентификатор", "заказ_id", "товар_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} резерва обязателен")
            object.__setattr__(self, name, value.strip())
        if isinstance(self.единицы, (str, bytes)):
            raise ValueError("Единицы резерва должны быть списком идентификаторов")
        try:
            units = tuple(self.единицы)
        except TypeError:
            raise ValueError("Единицы резерва должны быть списком идентификаторов") from None
        if not units or any(not isinstance(unit, str) or not unit.strip() for unit in units):
            raise ValueError("Резерв должен содержать непустые идентификаторы единиц")
        normalized = tuple(unit.strip() for unit in units)
        if len(normalized) != len(set(normalized)):
            raise ValueError("Одна складская единица не может повторяться в резерве")
        if not isinstance(self.состояние, СостояниеРезерва):
            raise ValueError("Состояние резерва задано некорректно")
        object.__setattr__(self, "единицы", normalized)


@dataclass(frozen=True)
class Выдача:
    """Идемпотентная попытка доставки с явным неопределённым исходом."""

    идентификатор: str
    заказ_id: str
    резерв_id: str
    ключ_идемпотентности: str
    состояние: СостояниеВыдачи = СостояниеВыдачи.ОЖИДАЕТ
    внешний_провайдер: str = ""
    внешняя_ссылка: str = ""

    def __post_init__(self) -> None:
        for name in ("идентификатор", "заказ_id", "резерв_id", "ключ_идемпотентности"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} выдачи обязателен")
            object.__setattr__(self, name, value.strip())
        if not isinstance(self.состояние, СостояниеВыдачи):
            raise ValueError("Состояние выдачи задано некорректно")
        provider, reference = self.внешний_провайдер, self.внешняя_ссылка
        if not isinstance(provider, str) or not isinstance(reference, str):
            raise ValueError("Внешняя ссылка выдачи должна быть строкой")
        provider, reference = provider.strip(), reference.strip()
        if bool(provider) != bool(reference):
            raise ValueError("Провайдер и внешняя ссылка выдачи задаются вместе")
        if (
            len(provider) > 64
            or len(reference) > 256
            or any(ord(char) < 32 or ord(char) == 127 for value in (provider, reference) for char in value)
        ):
            raise ValueError("Внешняя ссылка выдачи задана некорректно")
        object.__setattr__(self, "внешний_провайдер", provider)
        object.__setattr__(self, "внешняя_ссылка", reference)


@dataclass(frozen=True)
class ТорговоеСобытие:
    """Событие с ключом дедупликации для последующей маршрутизации."""

    источник: str
    идентификатор: str
    тип: str
    ключ_идемпотентности: str
    заказ_id: str = ""
    claim_token: str = field(default="", compare=False, repr=False)
    попытка: int = field(default=0, compare=False, repr=False)

    def __post_init__(self) -> None:
        for name in ("источник", "идентификатор", "тип", "ключ_идемпотентности"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} торгового события обязателен")
            object.__setattr__(self, name, value.strip())
        if not isinstance(self.заказ_id, str):
            raise ValueError("Идентификатор заказа в событии должен быть строкой")
        object.__setattr__(self, "заказ_id", self.заказ_id.strip())
        if not isinstance(self.claim_token, str):
            raise ValueError("Токен claim должен быть строкой")
        if isinstance(self.попытка, bool) or not isinstance(self.попытка, int) or self.попытка < 0:
            raise ValueError("Номер попытки события должен быть неотрицательным целым числом")


class ХранилищеЗаказов(Protocol):
    """Минимальная абстракция для адаптации существующих платформенных ledger."""

    def получить(self, площадка: str, идентификатор: str) -> Заказ | None: ...

    def сохранить_если_новее(self, заказ: Заказ, ожидаемое_состояние: СостояниеЗаказа) -> bool: ...


class ХранилищеСнимковЗаказов(Protocol):
    """CAS-хранилище внешних снимков, не связанных с operational inventory."""

    def получить_снимок_заказа(self, площадка: str, заказ_id: str) -> СнимокЗаказа | None: ...

    def сохранить_снимок_заказа(
        self, заказ: Заказ, *, ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие | None = None,
    ) -> bool: ...


class МенеджерРезервов(Protocol):
    """Резервирование предоставлено только владельцем складского ядра."""

    def создать(self, заказ: Заказ, количество_единиц: int) -> Резерв: ...

    def зарезервировать_точные_единицы(
        self, заказ: Заказ, резерв_id: str, unit_ids: Iterable[str],
        *, ожидаемый_товар_единиц: str | None = None,
    ) -> Резерв: ...

    def получить(self, резерв_id: str) -> Резерв | None: ...


class МенеджерВыдачи(Protocol):
    """Адаптер выдачи запрашивается по уже созданному резерву."""

    def выполнить(self, заказ: Заказ, резерв: Резерв, ключ_идемпотентности: str) -> Выдача: ...


@runtime_checkable
class ШинаСобытий(Protocol):
    """Контракт долговечной публикации событий без привязки к очереди."""

    def опубликовать(self, событие: ТорговоеСобытие) -> bool: ...


class ОчередьЗадач(Protocol):
    """Контракт durable задачи: постановка, claim, fencing и терминальный исход."""

    namespace: str

    def поставить(self, событие: ТорговоеСобытие) -> bool: ...

    def забрать(
        self, limit: int = 10, *, lease_seconds: float = 60,
    ) -> tuple[ТорговоеСобытие, ...]: ...

    def продлить(self, задача: ТорговоеСобытие, *, lease_seconds: float = 60) -> bool: ...

    def завершить(self, задача: ТорговоеСобытие) -> bool: ...

    def отложить(self, задача: ТорговоеСобытие, *, задержка_секунд: float | None = None) -> bool: ...

    def отправить_на_проверку(self, задача: ТорговоеСобытие, *, причина: str | None = None) -> bool: ...

    def восстановить_истёкшие(self) -> int: ...
