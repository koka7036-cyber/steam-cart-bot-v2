"""Нормализованный read-only снимок состояния магазина."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Состояние(StrEnum):
    ОК = "ок"
    ПРЕДУПРЕЖДЕНИЕ = "предупреждение"
    ОШИБКА = "ошибка"
    НЕИЗВЕСТНО = "неизвестно"


@dataclass(frozen=True)
class КомпонентСостояния:
    имя: str
    состояние: Состояние
    задержка_мс: int | None = None
    ошибка: str = ""

    def __post_init__(self) -> None:
        if not self.имя.strip():
            raise ValueError("имя компонента обязательно")
        if self.задержка_мс is not None and (
            isinstance(self.задержка_мс, bool) or not isinstance(self.задержка_мс, int) or self.задержка_мс < 0
        ):
            raise ValueError("задержка должна быть неотрицательным целым")
        if self.состояние == Состояние.ОШИБКА and not self.ошибка.strip():
            raise ValueError("ошибка компонента должна содержать причину")


@dataclass(frozen=True)
class СнимокСостояния:
    компоненты: tuple[КомпонентСостояния, ...]
    очередь: int | None = None
    ошибки: int | None = None

    def __post_init__(self) -> None:
        names = [item.имя for item in self.компоненты]
        if len(names) != len(set(names)):
            raise ValueError("компоненты не должны дублироваться")
        for field in (self.очередь, self.ошибки):
            if field is None:
                continue
            if isinstance(field, bool) or not isinstance(field, int) or field < 0:
                raise ValueError("счётчики должны быть неотрицательными целыми")

    @property
    def состояние(self) -> Состояние:
        states = {item.состояние for item in self.компоненты}
        if Состояние.ОШИБКА in states:
            return Состояние.ОШИБКА
        if Состояние.НЕИЗВЕСТНО in states:
            return Состояние.НЕИЗВЕСТНО
        if Состояние.ПРЕДУПРЕЖДЕНИЕ in states or self.ошибки:
            return Состояние.ПРЕДУПРЕЖДЕНИЕ
        return Состояние.ОК


def собрать_снимок(
    компоненты: tuple[КомпонентСостояния, ...] | list[КомпонентСостояния],
    *,
    очередь: int | None = None,
    ошибки: int | None = None,
) -> СнимокСостояния:
    """Собрать snapshot без сетевых запросов и изменения runtime-состояния."""
    return СнимокСостояния(tuple(компоненты), очередь, ошибки)


def собрать_снимок_магазина(
    *,
    funpay_online: bool,
    steam_session_valid: bool,
    очередь: int | None = None,
    ошибки: int | None = None,
) -> СнимокСостояния:
    """Единообразно собрать read-only статус для Telegram и Web Dashboard.

    Наличие файла склада, записи заказа или настроенного API-токена само по
    себе не подтверждает доступный остаток, оплату или доступность поставщика.
    """
    return собрать_снимок(
        [
            КомпонентСостояния(
                "FunPay",
                Состояние.ОК if funpay_online else Состояние.НЕИЗВЕСТНО,
            ),
            КомпонентСостояния(
                "Steam",
                Состояние.ОК if steam_session_valid else Состояние.ПРЕДУПРЕЖДЕНИЕ,
            ),
            КомпонентСостояния("Telegram", Состояние.ОК),
            КомпонентСостояния("склад", Состояние.НЕИЗВЕСТНО),
            КомпонентСостояния("заказы", Состояние.НЕИЗВЕСТНО),
            КомпонентСостояния("внешние API", Состояние.НЕИЗВЕСТНО),
        ],
        очередь=очередь,
        ошибки=ошибки,
    )
