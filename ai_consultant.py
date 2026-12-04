"""Read-only консультант: объясняет факты и рекомендации, не выполняя действий."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from market_model import СнимокРынка
from system_status import СнимокСостояния, Состояние


@dataclass(frozen=True)
class Рекомендация:
    тема: str
    текст: str
    приоритет: int = 0

    def __post_init__(self) -> None:
        if not self.тема.strip() or not self.текст.strip():
            raise ValueError("тема и текст рекомендации обязательны")


@dataclass(frozen=True)
class ОтветКонсультанта:
    рекомендации: tuple[Рекомендация, ...]
    достаточно_данных: bool
    только_рекомендации: bool = True


def проанализировать(
    состояние: СнимокСостояния,
    рынок: СнимокРынка | None = None,
    *,
    собственная_цена: Decimal | None = None,
    собственная_валюта: str | None = None,
) -> ОтветКонсультанта:
    """Сформировать рекомендации строго из переданных фактов.

    Функция не меняет цены, заказы, склад или площадки. Если фактов нет,
    результат явно сообщает о недостатке данных вместо догадок.
    """
    recommendations: list[Рекомендация] = []
    if состояние.состояние in (Состояние.ОШИБКА, Состояние.НЕИЗВЕСТНО):
        recommendations.append(Рекомендация("состояние", "Проверить компоненты с ошибкой или неизвестным статусом до автоматических действий.", 100))
    elif состояние.состояние == Состояние.ПРЕДУПРЕЖДЕНИЕ:
        recommendations.append(Рекомендация("состояние", "Есть предупреждения; проверить их перед изменением цен или закупками.", 50))
    if состояние.очередь:
        recommendations.append(Рекомендация("очередь", f"В очереди {состояние.очередь} операций; проверить задержки.", 40))

    market_known = рынок is not None and рынок.количество_предложений > 0
    if not market_known:
        recommendations.append(Рекомендация("рынок", "Недостаточно данных о рынке; решение о цене оставить оператору.", 30))
    else:
        minimum = рынок.минимальная_цена
        recommendations.append(Рекомендация("рынок", f"Найдено предложений: {рынок.количество_предложений}; минимальная цена: {minimum}.", 10))
        if собственная_цена is not None and minimum is not None:
            try:
                own = Decimal(str(собственная_цена))
            except (InvalidOperation, TypeError, ValueError):
                raise ValueError("собственная цена должна быть конечным неотрицательным числом") from None
            if not own.is_finite() or own < 0:
                raise ValueError("собственная цена должна быть конечным неотрицательным числом")
            market_currency = рынок.предложения[0].валюта
            own_currency = собственная_валюта.strip().upper() if isinstance(собственная_валюта, str) else ""
            if not own_currency or own_currency != market_currency:
                recommendations.append(
                    Рекомендация(
                        "цена",
                        "Недостаточно данных для сравнения: валюта собственной цены не подтверждена или отличается от рынка.",
                        20,
                    )
                )
            elif own > minimum:
                recommendations.append(Рекомендация("цена", "Собственная цена выше минимальной рыночной; проверить конкурентоспособность.", 20))
            elif own < minimum:
                recommendations.append(Рекомендация("цена", "Собственная цена ниже минимальной рыночной; проверить маржу.", 20))
            else:
                recommendations.append(Рекомендация("цена", "Собственная цена совпадает с минимальной рыночной.", 20))

    return ОтветКонсультанта(tuple(sorted(recommendations, key=lambda item: -item.приоритет)), market_known)
