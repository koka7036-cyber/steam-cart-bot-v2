"""Нормализованный read-only снимок состояния магазина."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from services.sqlite_trading_read_model import СводкаСкладаЯдра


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
    подробности: str = ""

    def __post_init__(self) -> None:
        if not self.имя.strip():
            raise ValueError("имя компонента обязательно")
        if self.задержка_мс is not None and (
            isinstance(self.задержка_мс, bool) or not isinstance(self.задержка_мс, int) or self.задержка_мс < 0
        ):
            raise ValueError("задержка должна быть неотрицательным целым")
        if self.состояние == Состояние.ОШИБКА and not self.ошибка.strip():
            raise ValueError("ошибка компонента должна содержать причину")
        if not isinstance(self.подробности, str) or len(self.подробности) > 320:
            raise ValueError("подробности состояния должны быть строкой до 320 символов")


@dataclass(frozen=True)
class СводкаОчереди:
    готово: int
    отложено: int
    обрабатывается: int
    ручная_проверка: int
    завершено: int = 0
    аренда_истекла: int | None = None
    аренда_неизвестна: int | None = None

    def __post_init__(self) -> None:
        for value in (
            self.готово, self.отложено, self.обрабатывается,
            self.ручная_проверка, self.завершено,
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("счётчики очереди должны быть неотрицательными целыми")
        leases = (self.аренда_истекла, self.аренда_неизвестна)
        if leases != (None, None) and (
            any(type(value) is not int or value < 0 for value in leases)
            or sum(leases) > self.обрабатывается
        ):
            raise ValueError("счётчики аренды должны соответствовать обрабатываемым событиям")

    @property
    def всего(self) -> int:
        return self.готово + self.отложено + self.обрабатывается + self.ручная_проверка


@dataclass(frozen=True)
class СнимокСостояния:
    компоненты: tuple[КомпонентСостояния, ...]
    очередь: int | None = None
    ошибки: int | None = None
    сводка_очереди: СводкаОчереди | None = None
    доступные_сеты: int | None = None
    записи_заказов_funpay: int | None = None
    сводка_склада_ядра: СводкаСкладаЯдра | None = None
    сводка_очереди_funpay: СводкаОчереди | None = None

    def __post_init__(self) -> None:
        names = [item.имя for item in self.компоненты]
        if len(names) != len(set(names)):
            raise ValueError("компоненты не должны дублироваться")
        if self.сводка_очереди is not None:
            if not isinstance(self.сводка_очереди, СводкаОчереди):
                raise ValueError("сводка очереди имеет неверный тип")
            if self.очередь != self.сводка_очереди.всего:
                raise ValueError("общий счётчик очереди не совпадает со сводкой")
        for field in (self.очередь, self.ошибки):
            if field is None:
                continue
            if isinstance(field, bool) or not isinstance(field, int) or field < 0:
                raise ValueError("счётчики должны быть неотрицательными целыми")
        for field in (self.доступные_сеты, self.записи_заказов_funpay):
            if field is None:
                continue
            if isinstance(field, bool) or not isinstance(field, int) or field < 0:
                raise ValueError("счётчики магазина должны быть неотрицательными целыми")
        if self.сводка_склада_ядра is not None and not isinstance(
            self.сводка_склада_ядра, СводкаСкладаЯдра,
        ):
            raise ValueError("сводка склада ядра имеет неверный тип")
        if self.сводка_очереди_funpay is not None and not isinstance(
            self.сводка_очереди_funpay, СводкаОчереди,
        ):
            raise ValueError("сводка очереди FunPay имеет неверный тип")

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
    сводка_очереди: СводкаОчереди | None = None,
    доступные_сеты: int | None = None,
    записи_заказов_funpay: int | None = None,
    сводка_склада_ядра: СводкаСкладаЯдра | None = None,
    сводка_очереди_funpay: СводкаОчереди | None = None,
) -> СнимокСостояния:
    """Собрать snapshot без сетевых запросов и изменения runtime-состояния."""
    if сводка_очереди is not None and очередь is None:
        очередь = сводка_очереди.всего
    return СнимокСостояния(
        tuple(компоненты), очередь, ошибки, сводка_очереди,
        доступные_сеты, записи_заказов_funpay, сводка_склада_ядра,
        сводка_очереди_funpay,
    )


def собрать_снимок_магазина(
    *,
    funpay_online: bool,
    steam_session_valid: bool,
    playerok_state: Mapping[str, object] | None = None,
    очередь: int | None = None,
    ошибки: int | None = None,
    сводка_очереди: СводкаОчереди | None = None,
    доступные_сеты: int | None = None,
    записи_заказов_funpay: int | None = None,
    сводка_склада_ядра: СводкаСкладаЯдра | None = None,
    сводка_очереди_funpay: СводкаОчереди | None = None,
    ошибка_склада_ядра: bool = False,
    компонент_сверки_funpay: КомпонентСостояния | None = None,
    компонент_резервной_копии: КомпонентСостояния | None = None,
    компонент_восстановления_обновления: КомпонентСостояния | None = None,
    компонент_api_поставщика: КомпонентСостояния | None = None,
    компоненты_api_поставщиков: Sequence[КомпонентСостояния] | None = None,
) -> СнимокСостояния:
    """Единообразно собрать read-only статус для Telegram и Web Dashboard.

    Наличие файла склада, записи заказа или настроенного API-токена само по
    себе не подтверждает доступный остаток, оплату или доступность поставщика.
    """
    if type(ошибка_склада_ядра) is not bool:
        raise ValueError("Признак ошибки локального склада должен быть логическим")
    backup_component = _локальный_компонент(
        компонент_резервной_копии, "Резервная копия",
    )
    update_component = _локальный_компонент(
        компонент_восстановления_обновления, "Восстановление обновления",
    )
    if компоненты_api_поставщиков is None:
        supplier_api_components = (
            _локальный_компонент(компонент_api_поставщика, "API поставщиков"),
        )
    else:
        if (
            isinstance(компоненты_api_поставщиков, (str, bytes))
            or not isinstance(компоненты_api_поставщиков, Sequence)
            or len(компоненты_api_поставщиков) > 32
            or any(not isinstance(item, КомпонентСостояния) for item in компоненты_api_поставщиков)
        ):
            raise ValueError("Список компонентов API поставщиков задан неверно")
        expected_names = tuple(
            f"API поставщика {index}"
            for index in range(1, len(компоненты_api_поставщиков) + 1)
        )
        if tuple(item.имя for item in компоненты_api_поставщиков) != expected_names:
            raise ValueError("Имена компонентов API поставщиков заданы неверно")
        supplier_api_components = tuple(компоненты_api_поставщиков) or (
            КомпонентСостояния(
                "API поставщиков", Состояние.НЕИЗВЕСТНО,
                подробности="Поставщики не настроены; сетевые запросы не выполнялись.",
            ),
        )
    core_state = (
        Состояние.ОШИБКА if ошибка_склада_ядра
        else Состояние.ПРЕДУПРЕЖДЕНИЕ
        if сводка_склада_ядра is not None and сводка_склада_ядра.ручная_проверка > 0
        else Состояние.ОК if сводка_склада_ядра is not None
        else Состояние.НЕИЗВЕСТНО
    )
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
            компонент_playerok(playerok_state),
            КомпонентСостояния("Telegram", Состояние.ОК),
            КомпонентСостояния("склад", Состояние.НЕИЗВЕСТНО),
            КомпонентСостояния(
                "Общее торговое ядро",
                core_state,
                ошибка=(
                    "Локальная база торгового ядра недоступна или повреждена."
                    if ошибка_склада_ядра else ""
                ),
            ),
            КомпонентСостояния("заказы", Состояние.НЕИЗВЕСТНО),
            КомпонентСостояния("внешние API", Состояние.НЕИЗВЕСТНО),
            *(
                (_локальный_компонент(компонент_сверки_funpay, "Сверка очереди FunPay"),)
                if компонент_сверки_funpay is not None else ()
            ),
            *supplier_api_components,
            backup_component,
            update_component,
        ],
        очередь=очередь,
        ошибки=ошибки,
        сводка_очереди=сводка_очереди,
        доступные_сеты=доступные_сеты,
        записи_заказов_funpay=записи_заказов_funpay,
        сводка_склада_ядра=сводка_склада_ядра,
        сводка_очереди_funpay=сводка_очереди_funpay,
    )


def _локальный_компонент(
    component: КомпонентСостояния | None,
    expected_name: str,
) -> КомпонентСостояния:
    if component is None:
        return КомпонентСостояния(
            expected_name, Состояние.НЕИЗВЕСТНО,
            подробности="Локальный источник состояния не подключён.",
        )
    if not isinstance(component, КомпонентСостояния) or component.имя != expected_name:
        raise ValueError("Локальный компонент состояния имеет неверный тип или имя")
    return component


def компонент_playerok(playerok_state: Mapping[str, object] | None) -> КомпонентСостояния:
    """Нормализовать только сохранённый статус Playerok без сетевых проверок."""
    state = playerok_state.get("state") if isinstance(playerok_state, Mapping) else None
    components = {
        "listening": КомпонентСостояния("Playerok", Состояние.ОК),
        "connecting": КомпонентСостояния("Playerok", Состояние.ПРЕДУПРЕЖДЕНИЕ),
        "stopped": КомпонентСостояния("Playerok", Состояние.ПРЕДУПРЕЖДЕНИЕ),
        "not_configured": КомпонентСостояния("Playerok", Состояние.НЕИЗВЕСТНО),
        "missing_dependency": КомпонентСостояния(
            "Playerok", Состояние.ОШИБКА,
            ошибка="Не установлена дополнительная библиотека Playerok.",
        ),
        "error": КомпонентСостояния(
            "Playerok", Состояние.ОШИБКА,
            ошибка="Слушатель Playerok остановлен или недоступен.",
        ),
    }
    if not isinstance(state, str):
        return КомпонентСостояния("Playerok", Состояние.НЕИЗВЕСТНО)
    return components.get(state, КомпонентСостояния("Playerok", Состояние.НЕИЗВЕСТНО))


def подпись_состояния_playerok(playerok_state: Mapping[str, object] | None) -> str:
    """Короткая локализованная подпись без раскрытия исключений SDK."""
    state = playerok_state.get("state") if isinstance(playerok_state, Mapping) else None
    if not isinstance(state, str):
        return "состояние не подтверждено"
    return {
        "listening": "слушатель запущен",
        "connecting": "подключается",
        "stopped": "остановлен",
        "not_configured": "не настроен",
        "missing_dependency": "нет дополнительной библиотеки",
        "error": "ошибка слушателя",
    }.get(state, "состояние не подтверждено")
