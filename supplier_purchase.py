"""Безопасные контракты планирования и восстановления закупки LittleFox.

Модуль не выполняет HTTP-запросы и не списывает средства. Он формирует
проверяемый DRY RUN запрос и описывает безопасное продолжение сохранённой
операции после неопределённого результата.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import re
from types import MappingProxyType
from typing import Mapping


_КЛЮЧ_ИДЕМПОТЕНТНОСТИ = re.compile(r"[A-Za-z0-9:_-]{8,128}\Z", re.ASCII)
_ИДЕНТИФИКАТОР_ЗАКАЗА = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z", re.ASCII)


class СостояниеЗакупки(StrEnum):
    ОБРАБАТЫВАЕТСЯ = "processing"
    ВОССТАНАВЛИВАЕТСЯ = "recovering"
    ВЫДАН = "delivered"
    ОШИБКА = "failed"
    ВОЗВРАЩЁН = "refunded"


@dataclass(frozen=True)
class ПланЗакупки:
    ключ_идемпотентности: str
    товар_id: int
    количество: int
    цена_единицы_коп: int
    максимум_итого_коп: int
    итого_по_снимку_коп: int
    тело: Mapping[str, object]
    режим: str = "dry_run"
    закупка_разрешена: bool = False

    def тело_для_запроса(self) -> dict[str, object]:
        """Вернуть независимую JSON-совместимую копию тела операции."""
        return dict(self.тело)


@dataclass(frozen=True)
class ОтветЗакупки:
    идентификатор: str
    состояние: СостояниеЗакупки
    товар_id: int
    количество: int
    итого_коп: int
    данные_выдачи: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.идентификатор, str) or not _ИДЕНТИФИКАТОР_ЗАКАЗА.fullmatch(self.идентификатор):
            raise ValueError("Некорректный идентификатор заказа поставщика")
        if not isinstance(self.состояние, СостояниеЗакупки):
            raise ValueError("Неизвестный статус закупки")
        _целое_в_диапазоне(self.товар_id, 1, 2**31 - 1, "ID товара")
        _целое_в_диапазоне(self.количество, 1, 100, "Количество")
        _целое_в_диапазоне(self.итого_коп, 0, 100_000_000, "Итоговая сумма")
        if self.состояние is СостояниеЗакупки.ВЫДАН:
            if not isinstance(self.данные_выдачи, str) or not self.данные_выдачи:
                raise ValueError("У завершённой закупки отсутствуют данные выдачи")
        elif self.данные_выдачи is not None:
            raise ValueError("Данные выдачи разрешены только для завершённого заказа")


@dataclass(frozen=True)
class ДействиеВосстановления:
    метод: str
    ключ_идемпотентности: str
    тело: Mapping[str, object] | None
    заказ_id: str | None
    минимальный_интервал_сек: int


def _целое_в_диапазоне(значение: object, минимум: int, максимум: int, поле: str) -> int:
    if isinstance(значение, bool) or not isinstance(значение, int) or not минимум <= значение <= максимум:
        raise ValueError(f"{поле} должно быть целым числом от {минимум} до {максимум}")
    return значение


def собрать_план_закупки(
    *,
    ключ_идемпотентности: str,
    товар_id: int,
    количество: int,
    цена_единицы_коп: int,
    доступно: int | None,
    максимум_итого_коп: int,
    client_order_id: str | None = None,
) -> ПланЗакупки:
    """Проверить предложение и собрать DRY RUN тело без сетевого вызова."""
    if not isinstance(ключ_идемпотентности, str) or not _КЛЮЧ_ИДЕМПОТЕНТНОСТИ.fullmatch(ключ_идемпотентности):
        raise ValueError("Idempotency-Key должен содержать 8–128 допустимых ASCII-символов")
    product_id = _целое_в_диапазоне(товар_id, 1, 2**31 - 1, "ID товара")
    quantity = _целое_в_диапазоне(количество, 1, 100, "Количество")
    price = _целое_в_диапазоне(цена_единицы_коп, 1, 100_000_000, "Цена в копейках")
    maximum = _целое_в_диапазоне(максимум_итого_коп, 1, 100_000_000, "Лимит в копейках")
    if доступно is not None:
        _целое_в_диапазоне(доступно, 0, 2**63 - 1, "Остаток")
        if доступно < quantity:
            raise ValueError("Остатка поставщика недостаточно для запрошенного количества")
    total = price * quantity
    if total > 100_000_000 or total > maximum:
        raise ValueError("Расчётная сумма превышает лимит закупки")
    body: dict[str, object] = {
        "product_id": product_id,
        "quantity": quantity,
        "max_total_kopeks": maximum,
    }
    if client_order_id is not None:
        if (
            not isinstance(client_order_id, str)
            or not client_order_id.strip()
            or len(client_order_id) > 128
            or any(ord(char) < 32 or ord(char) == 127 for char in client_order_id)
        ):
            raise ValueError("client_order_id должен быть непустой строкой до 128 символов")
        body["client_order_id"] = client_order_id
    return ПланЗакупки(
        ключ_идемпотентности,
        product_id,
        quantity,
        price,
        maximum,
        total,
        MappingProxyType(body),
    )


def проверить_переход(текущее: СостояниеЗакупки, новое: СостояниеЗакупки) -> bool:
    """Не разрешать регресс терминального результата к активной закупке."""
    if not isinstance(текущее, СостояниеЗакупки) or not isinstance(новое, СостояниеЗакупки):
        return False
    if текущее is новое:
        return True
    if текущее in {СостояниеЗакупки.ВЫДАН, СостояниеЗакупки.ОШИБКА, СостояниеЗакупки.ВОЗВРАЩЁН}:
        return False
    if текущее is СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ:
        return новое in {
            СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ,
            СостояниеЗакупки.ВЫДАН,
            СостояниеЗакупки.ОШИБКА,
            СостояниеЗакупки.ВОЗВРАЩЁН,
        }
    return новое in {
        СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
        СостояниеЗакупки.ВЫДАН,
        СостояниеЗакупки.ОШИБКА,
        СостояниеЗакупки.ВОЗВРАЩЁН,
    }


def действие_восстановления(
    план: ПланЗакупки, заказ_id: str | None = None,
) -> ДействиеВосстановления:
    """Описать безопасный запрос сверки; функция ничего не отправляет."""
    if not isinstance(план, ПланЗакупки):
        raise ValueError("Для восстановления требуется сохранённый план операции")
    if заказ_id is None:
        return ДействиеВосстановления(
            "POST", план.ключ_идемпотентности, план.тело, None, 5,
        )
    if not isinstance(заказ_id, str) or not _ИДЕНТИФИКАТОР_ЗАКАЗА.fullmatch(заказ_id):
        raise ValueError("Некорректный идентификатор заказа поставщика")
    return ДействиеВосстановления(
        "GET", план.ключ_идемпотентности, None, заказ_id, 5,
    )


def разобрать_ответ_закупки(план: ПланЗакупки, ответ: object) -> ОтветЗакупки:
    """Нормализовать документированный ответ LittleFox без сырого текста ошибки."""
    if not isinstance(план, ПланЗакупки) or not isinstance(ответ, Mapping) or ответ.get("ok") is not True:
        raise ValueError("Ответ поставщика не подтверждает успешный формат заказа")
    данные = ответ.get("data")
    if not isinstance(данные, Mapping):
        raise ValueError("Ответ поставщика не содержит данные заказа")
    try:
        товар = данные.get("product")
        if not isinstance(товар, Mapping):
            raise ValueError
        product_id = _целое_в_диапазоне(товар.get("id"), 1, 2**31 - 1, "ID товара")
        quantity = _целое_в_диапазоне(данные.get("quantity"), 1, 100, "Количество")
        total = _целое_в_диапазоне(данные.get("total_kopeks"), 0, 100_000_000, "Итоговая сумма")
        state = СостояниеЗакупки(данные.get("status"))
        if (
            product_id != план.товар_id
            or quantity != план.количество
            or total > план.максимум_итого_коп
        ):
            raise ValueError
        delivery_data = данные.get("delivery_data")
        if state is not СостояниеЗакупки.ВЫДАН and delivery_data is not None:
            raise ValueError
        return ОтветЗакупки(
            данные.get("id"), state, product_id, quantity, total,
            данные_выдачи=delivery_data,
        )
    except (TypeError, ValueError):
        raise ValueError("Ответ поставщика не прошёл проверку соответствия операции") from None
