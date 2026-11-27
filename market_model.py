"""Минимальная модель рыночного снимка для универсальных цифровых товаров.

Модуль не выполняет сетевые запросы и не покупает товары.
Он только нормализует уже полученные предложения одного явно заданного товара.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable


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
        if not цена.is_finite() or цена < 0:
            raise ValueError("Цена предложения не может быть отрицательной или нечисловой.")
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
    чужие = [
        предложение
        for предложение in нормализованные
        if предложение.идентификатор_товара != товар
    ]
    if чужие:
        raise ValueError("Снимок рынка может содержать только один товар.")

    return СнимокРынка(идентификатор_товара=товар, предложения=нормализованные)
