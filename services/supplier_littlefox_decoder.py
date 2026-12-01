"""Декодер LittleFox для подтверждённой выдачи одного товара."""
from __future__ import annotations

from dataclasses import dataclass, field


_СХЕМА = "littlefox-api-v1-delivery-data-single-unit"


@dataclass(frozen=True)
class ДекодерПоставкиLittleFox:
    """Сохраняет `delivery_data` целиком как одну складскую единицу.

    Публичная документация LittleFox описывает поле как строку без преобразований,
    но не задаёт разделитель отдельных единиц при quantity > 1. Поэтому decoder
    намеренно принимает только заказ на одну единицу и никогда не делит текст.
    """

    товар_поставщика_id: int
    поставщик_id: str = field(default="LittleFox", init=False)
    схема_id: str = field(default=_СХЕМА, init=False)

    def __post_init__(self) -> None:
        if (
            isinstance(self.товар_поставщика_id, bool)
            or not isinstance(self.товар_поставщика_id, int)
            or self.товар_поставщика_id < 1
            or self.товар_поставщика_id > 2**31 - 1
        ):
            raise ValueError("ID товара LittleFox должен быть положительным целым числом")

    def декодировать(self, данные: object, количество: int) -> tuple[str, ...]:
        """Вернуть точные bytes-as-text без разбора или разделения содержимого."""
        if isinstance(количество, bool) or not isinstance(количество, int) or количество != 1:
            raise ValueError("Формат LittleFox подтверждён только для количества 1")
        if not isinstance(данные, str) or not данные.strip():
            raise ValueError("delivery_data должен быть непустой строкой с данными")
        try:
            данные.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("delivery_data не является корректной строкой UTF-8") from None
        return (данные,)
