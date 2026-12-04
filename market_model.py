"""Минимальная модель рыночного снимка для универсальных цифровых товаров.

Модуль не выполняет сетевые запросы и не покупает товары.
Он только нормализует уже полученные предложения одного явно заданного товара.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable

from decimal_limits import is_within_monetary_range


@dataclass(frozen=True)
class РыночноеПредложение:
    """Одно предложение продавца для уже идентифицированного товара."""

    источник: str
    идентификатор_предложения: str
    идентификатор_товара: str
    цена: Decimal
    валюта: str
    количество: int = 1
    продавец: str = ""
    рейтинг: Decimal | None = None

    def __post_init__(self) -> None:
        if not self.источник.strip():
            raise ValueError("Источник предложения не может быть пустым.")
        if not self.идентификатор_предложения.strip():
            raise ValueError("Идентификатор предложения не может быть пустым.")
        if not self.идентификатор_товара.strip():
            raise ValueError("Идентификатор товара не может быть пустым.")
        try:
            цена = Decimal(str(self.цена))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Цена предложения должна быть числом.") from None
        if not is_within_monetary_range(цена) or цена < 0:
            raise ValueError("Цена предложения не может быть отрицательной или вне денежного диапазона.")
        if not isinstance(self.количество, int) or isinstance(self.количество, bool) or self.количество < 1:
            raise ValueError("Количество товара должно быть положительным целым числом.")
        валюта = self.валюта.strip().upper()
        if not валюта:
            raise ValueError("Валюта предложения не может быть пустой.")
        if self.продавец and not self.продавец.strip():
            raise ValueError("Идентификатор продавца не может быть пустым.")
        рейтинг = self.рейтинг
        if рейтинг is not None:
            try:
                рейтинг = Decimal(str(рейтинг))
            except (InvalidOperation, TypeError, ValueError):
                raise ValueError("Рейтинг продавца должен быть числом.") from None
            if not рейтинг.is_finite() or рейтинг < 0:
                raise ValueError("Рейтинг продавца не может быть отрицательным или нечисловым.")
        object.__setattr__(self, "цена", цена)
        object.__setattr__(self, "валюта", валюта)
        object.__setattr__(self, "рейтинг", рейтинг)


@dataclass(frozen=True)
class СнимокРынка:
    """Набор предложений одного товара в момент сканирования."""

    идентификатор_товара: str
    предложения: tuple[РыночноеПредложение, ...]

    def __post_init__(self) -> None:
        товар = self.идентификатор_товара
        if not isinstance(товар, str) or not товар.strip():
            raise ValueError("Идентификатор товара не может быть пустым.")
        товар = товар.strip()
        try:
            предложения = tuple(self.предложения)
        except TypeError:
            raise ValueError("Предложения должны быть последовательностью.") from None
        if any(not isinstance(item, РыночноеПредложение) for item in предложения):
            raise ValueError("Снимок рынка содержит предложение некорректного типа.")
        offer_keys = [
            (item.источник.strip().casefold(), item.идентификатор_предложения.strip())
            for item in предложения
        ]
        if len(offer_keys) != len(set(offer_keys)):
            raise ValueError("Снимок рынка содержит повторное предложение.")
        if any(item.идентификатор_товара != товар for item in предложения):
            raise ValueError("Снимок рынка может содержать только один товар.")
        if len({item.валюта for item in предложения}) > 1:
            raise ValueError("Снимок рынка может содержать только одну валюту.")
        object.__setattr__(self, "идентификатор_товара", товар)
        object.__setattr__(self, "предложения", предложения)

    @property
    def количество_предложений(self) -> int:
        return len(self.предложения)

    @property
    def минимальная_цена(self) -> Decimal | None:
        if not self.предложения:
            return None
        return min(предложение.цена for предложение in self.предложения)


def собрать_снимок_рынка(
    идентификатор_товара: str,
    предложения: Iterable[РыночноеПредложение],
) -> СнимокРынка:
    """Собрать снимок и отклонить предложения другого товара."""

    товар = идентификатор_товара.strip()
    if not товар:
        raise ValueError("Идентификатор товара не может быть пустым.")

    нормализованные = tuple(предложения)
    offer_keys = [
        (предложение.источник.strip().casefold(), предложение.идентификатор_предложения.strip())
        for предложение in нормализованные
    ]
    if len(offer_keys) != len(set(offer_keys)):
        raise ValueError("Снимок рынка содержит повторное предложение.")
    чужие = [
        предложение
        for предложение in нормализованные
        if предложение.идентификатор_товара != товар
    ]
    if чужие:
        raise ValueError("Снимок рынка может содержать только один товар.")
    currencies = {предложение.валюта for предложение in нормализованные}
    if len(currencies) > 1:
        raise ValueError("Снимок рынка может содержать только одну валюту.")

    return СнимокРынка(идентификатор_товара=товар, предложения=нормализованные)


def отфильтровать_конкурентов(
    снимок: СнимокРынка,
    *,
    разрешённые_источники: Iterable[str] | None = None,
    исключённые_продавцы: Iterable[str] = (),
    минимальный_рейтинг: Decimal | int | str | None = None,
) -> СнимокРынка:
    """Filter a market snapshot only by caller-supplied, auditable criteria."""
    if not isinstance(снимок, СнимокРынка):
        raise ValueError("Рыночный снимок имеет некорректный тип.")

    def normalized_ids(values, field_name):
        if isinstance(values, str):
            raise ValueError(f"{field_name} должен быть списком строк.")
        try:
            values = tuple(values)
        except TypeError:
            raise ValueError(f"{field_name} должен быть списком строк.") from None
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"{field_name} должен содержать непустые строки.")
        return {value.strip().casefold() for value in values}

    allowed_sources = (
        normalized_ids(разрешённые_источники, "разрешённые_источники")
        if разрешённые_источники is not None else None
    )
    excluded_sellers = normalized_ids(исключённые_продавцы, "исключённые_продавцы")
    minimum_rating = None
    if минимальный_рейтинг is not None:
        try:
            minimum_rating = Decimal(str(минимальный_рейтинг))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Минимальный рейтинг должен быть неотрицательным числом.") from None
        if not minimum_rating.is_finite() or minimum_rating < 0:
            raise ValueError("Минимальный рейтинг должен быть неотрицательным числом.")

    offers = tuple(
        offer for offer in снимок.предложения
        if (allowed_sources is None or offer.источник.strip().casefold() in allowed_sources)
        and offer.продавец.strip().casefold() not in excluded_sellers
        and (
            minimum_rating is None
            or (offer.рейтинг is not None and offer.рейтинг >= minimum_rating)
        )
    )
    return СнимокРынка(снимок.идентификатор_товара, offers)


@dataclass(frozen=True)
class ПрофильРынка:
    """Read-only статистика одного снимка рынка."""

    снимок: СнимокРынка

    @property
    def количество_предложений(self) -> int:
        return self.снимок.количество_предложений

    @property
    def доступное_количество(self) -> int:
        return sum(предложение.количество for предложение in self.снимок.предложения)

    @property
    def минимальная_цена(self) -> Decimal | None:
        return self.снимок.минимальная_цена

    @property
    def максимальная_цена(self) -> Decimal | None:
        if not self.снимок.предложения:
            return None
        return max(предложение.цена for предложение in self.снимок.предложения)

    @property
    def средняя_цена(self) -> Decimal | None:
        if not self.снимок.предложения:
            return None
        сумма = sum(
            (предложение.цена * предложение.количество for предложение in self.снимок.предложения),
            Decimal("0"),
        )
        return сумма / Decimal(self.доступное_количество)

    @property
    def самое_дешёвое_предложение(self) -> РыночноеПредложение | None:
        if not self.снимок.предложения:
            return None
        return min(
            self.снимок.предложения,
            key=lambda item: (item.цена, item.источник, item.идентификатор_предложения),
        )

    @property
    def источники(self) -> tuple[str, ...]:
        return tuple(sorted({предложение.источник for предложение in self.снимок.предложения}))


@dataclass(frozen=True)
class ИзменениеРынка:
    """Разница между двумя снимками одного товара."""

    предыдущий: СнимокРынка
    текущий: СнимокРынка

    def __post_init__(self) -> None:
        if self.предыдущий.идентификатор_товара != self.текущий.идентификатор_товара:
            raise ValueError("Нельзя сравнивать снимки разных товаров.")
        if _валюты(self.предыдущий) != _валюты(self.текущий):
            raise ValueError("Нельзя сравнивать снимки с разными валютами.")

    @property
    def изменение_минимальной_цены(self) -> Decimal | None:
        старая = self.предыдущий.минимальная_цена
        новая = self.текущий.минимальная_цена
        if старая is None or новая is None:
            return None
        return новая - старая

    @property
    def изменение_минимальной_цены_в_процентах(self) -> Decimal | None:
        старая = self.предыдущий.минимальная_цена
        изменение = self.изменение_минимальной_цены
        if старая is None or изменение is None or старая == 0:
            return None
        return (изменение / старая) * Decimal("100")

    @property
    def направление_цены(self) -> str:
        изменение = self.изменение_минимальной_цены
        if изменение is None:
            return "нет данных"
        if изменение > 0:
            return "вверх"
        if изменение < 0:
            return "вниз"
        return "без изменений"

    @property
    def изменение_количества_предложений(self) -> int:
        return self.текущий.количество_предложений - self.предыдущий.количество_предложений

    @property
    def изменение_доступного_количества(self) -> int:
        return (
            ПрофильРынка(self.текущий).доступное_количество
            - ПрофильРынка(self.предыдущий).доступное_количество
        )


@dataclass(frozen=True)
class ИсторияРынка:
    """Последовательность снимков одного товара для анализа истории цен."""

    снимки: tuple[СнимокРынка, ...]

    def __post_init__(self) -> None:
        снимки = tuple(self.снимки)
        if not снимки:
            raise ValueError("История рынка не может быть пустой.")
        товар = снимки[0].идентификатор_товара
        валюта = _валюты(снимки[0])
        if any(снимок.идентификатор_товара != товар for снимок in снимки):
            raise ValueError("История рынка может содержать только один товар.")
        if any(_валюты(снимок) != валюта for снимок in снимки):
            raise ValueError("История рынка не может смешивать валюты.")
        object.__setattr__(self, "снимки", снимки)

    @property
    def последний(self) -> СнимокРынка:
        return self.снимки[-1]

    @property
    def изменение_за_период(self) -> ИзменениеРынка | None:
        if len(self.снимки) < 2:
            return None
        return ИзменениеРынка(self.снимки[0], self.снимки[-1])

    def добавить(self, снимок: СнимокРынка) -> "ИсторияРынка":
        return ИсторияРынка(self.снимки + (снимок,))


@dataclass(frozen=True)
class ВозможностьЗакупки:
    """Результат проверки, хватает ли рынка для закупки по цене."""

    доступна: bool
    доступное_количество: int
    минимальная_цена: Decimal | None
    максимальная_цена: Decimal
    нужное_количество: int
    причина: str


@dataclass(frozen=True)
class ОценкаЦеныПродажи:
    """Позиция заданной цены относительно минимальной цены рынка."""

    позиция: str
    минимальная_цена: Decimal | None
    разница: Decimal | None


def _валюты(снимок: СнимокРынка) -> frozenset[str]:
    return frozenset(предложение.валюта for предложение in снимок.предложения)


def _неотрицательный_decimal(значение: Decimal | int | str, поле: str) -> Decimal:
    try:
        результат = Decimal(str(значение))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{поле} должен быть числом.") from None
    if not результат.is_finite() or результат < 0:
        raise ValueError(f"{поле} не может быть отрицательным или нечисловым.")
    return результат


def оценить_возможность_закупки(
    снимок: СнимокРынка,
    максимальная_цена: Decimal | int | str,
    нужное_количество: int = 1,
) -> ВозможностьЗакупки:
    """Проверить, достаточно ли предложений не дороже заданной цены."""

    предел = _неотрицательный_decimal(максимальная_цена, "максимальная_цена")
    if not isinstance(нужное_количество, int) or isinstance(нужное_количество, bool) or нужное_количество < 1:
        raise ValueError("нужное_количество должно быть положительным целым числом.")

    подходящие = [предложение for предложение in снимок.предложения if предложение.цена <= предел]
    доступно = sum(предложение.количество for предложение in подходящие)
    минимум = min((предложение.цена for предложение in подходящие), default=None)
    if not снимок.предложения:
        причина = "На рынке нет предложений."
    elif not подходящие:
        причина = "Нет предложений в пределах максимальной цены."
    elif доступно < нужное_количество:
        причина = "Предложений в пределах цены недостаточно для нужного количества."
    else:
        причина = "Достаточно предложений в пределах максимальной цены."
    return ВозможностьЗакупки(
        доступна=доступно >= нужное_количество,
        доступное_количество=доступно,
        минимальная_цена=минимум,
        максимальная_цена=предел,
        нужное_количество=нужное_количество,
        причина=причина,
    )


def оценить_цену_продажи(
    снимок: СнимокРынка,
    ваша_цена: Decimal | int | str,
) -> ОценкаЦеныПродажи:
    """Сравнить вашу цену с минимальной ценой рынка без расчёта прибыли."""

    цена = _неотрицательный_decimal(ваша_цена, "ваша_цена")
    минимум = снимок.минимальная_цена
    if минимум is None:
        return ОценкаЦеныПродажи("нет рынка", None, None)
    разница = цена - минимум
    if разница < 0:
        позиция = "ниже минимума рынка"
    elif разница > 0:
        позиция = "выше минимума рынка"
    else:
        позиция = "на уровне минимума рынка"
    return ОценкаЦеныПродажи(позиция, минимум, разница)
