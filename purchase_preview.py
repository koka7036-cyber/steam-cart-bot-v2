"""Offline preview of one candidate; never authorizes or executes a purchase."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from market_model import РыночноеПредложение
from profit_calculator import ProfitCalculation, calculate_profit
from purchase_budget import ОценкаБюджетаЗакупки, оценить_бюджет_закупки
from purchase_seller_filter import (
    ФильтрПродавцов,
    РезультатФильтраПродавца,
    проверить_продавца,
)
from risk_control import КонтекстРиска, РежимРиска, РезультатРиска, оценить_риск


@dataclass(frozen=True)
class ДанныеПродавца:
    источник: str
    идентификатор_предложения: str
    идентификатор_продавца: str
    рейтинг: Decimal | None


@dataclass(frozen=True)
class ПараметрыПрибыли:
    цена_продажи: Decimal
    валюта_продажи: str
    курс: Decimal
    дополнительные_расходы: Decimal
    резерв_риска: Decimal
    комиссия: Decimal
    комиссия_площадки: Decimal
    шаг_цены: Decimal
    минимальная_прибыль: Decimal


@dataclass(frozen=True)
class ПредпросмотрЗакупки:
    бюджет: ОценкаБюджетаЗакупки
    продавец: РезультатФильтраПродавца
    прибыль: ProfitCalculation
    риск_пробного_запуска: РезультатРиска


def оценить_кандидата(
    предложение: РыночноеПредложение,
    *,
    идентификатор_товара: str,
    количество: int,
    бюджет: Decimal,
    валюта_бюджета: str,
    данные_продавца: ДанныеПродавца,
    фильтр_продавцов: ФильтрПродавцов,
    параметры_прибыли: ПараметрыПрибыли,
    оператор_авторизован: bool,
    состояние_известно: bool,
) -> ПредпросмотрЗакупки:
    """Assess one candidate using caller-supplied facts, without side effects.

    The caller must independently verify the seller-to-offer association and
    the freshness of all data. The budget is for the listed purchase price
    only, after any other limits and purchase fees have been accounted for.
    Profit and its minimum are per unit in the sale currency. Seller limits,
    daily spending, and other purchase controls are not evaluated. Any risk
    result applies only to this partial dry-run and never to a real purchase.
    """
    if not isinstance(оператор_авторизован, bool) or not isinstance(состояние_известно, bool):
        raise ValueError("Состояние и авторизация должны быть явно заданы.")
    if not isinstance(данные_продавца, ДанныеПродавца):
        raise ValueError("Требуются данные продавца для предложения.")
    if not isinstance(параметры_прибыли, ПараметрыПрибыли):
        raise ValueError("Требуются параметры прибыли.")
    минимум = параметры_прибыли.минимальная_прибыль
    if not isinstance(минимум, Decimal) or not минимум.is_finite() or минимум < 0:
        raise ValueError("Минимальная прибыль должна быть конечным неотрицательным Decimal.")

    оценка_бюджета = оценить_бюджет_закупки(
        предложение,
        идентификатор_товара=идентификатор_товара,
        количество=количество,
        бюджет=бюджет,
        валюта_бюджета=валюта_бюджета,
    )
    if (
        данные_продавца.источник != предложение.источник
        or данные_продавца.идентификатор_предложения != предложение.идентификатор_предложения
    ):
        raise ValueError("Данные продавца относятся к другому предложению.")
    продавец = проверить_продавца(
        фильтр_продавцов, данные_продавца.идентификатор_продавца, данные_продавца.рейтинг
    )
    прибыль = calculate_profit(
        purchase_price=предложение.цена,
        purchase_currency=предложение.валюта,
        sale_price=параметры_прибыли.цена_продажи,
        sale_currency=параметры_прибыли.валюта_продажи,
        exchange_rate=параметры_прибыли.курс,
        other_costs=параметры_прибыли.дополнительные_расходы,
        risk_reserve=параметры_прибыли.резерв_риска,
        commission_rate=параметры_прибыли.комиссия,
        marketplace_commission_rate=параметры_прибыли.комиссия_площадки,
        price_step=параметры_прибыли.шаг_цены,
    )
    риск = оценить_риск(
        КонтекстРиска(
            режим=РежимРиска.ПРОБНЫЙ_ЗАПУСК,
            авторизован=оператор_авторизован,
            состояние_известно=состояние_известно,
            условия_выполнены=(
                оценка_бюджета.бюджет_достаточен
                and продавец.соответствует
                and прибыль.profit >= минимум
            ),
            предварительный_просмотр_готов=True,
        )
    )
    return ПредпросмотрЗакупки(оценка_бюджета, продавец, прибыль, риск)
