"""Local budget estimate for one market offer; never executes a purchase."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext

from market_model import РыночноеПредложение


@dataclass(frozen=True)
class ОценкаБюджетаЗакупки:
    идентификатор_товара: str
    идентификатор_предложения: str
    количество: int
    валюта: str
    стоимость: Decimal
    остаток_бюджета: Decimal
    бюджет_достаточен: bool


def оценить_бюджет_закупки(
    предложение: РыночноеПредложение,
    *,
    идентификатор_товара: str,
    количество: int,
    бюджет: Decimal,
    валюта_бюджета: str,
) -> ОценкаБюджетаЗакупки:
    """Compare the offer's listed total with an explicitly supplied budget.

    This is not a purchase approval: fees, profitability, seller checks, daily
    limits and other risk controls are not evaluated. The budget must already
    reflect any applicable limits and costs; no conversion is performed.
    """
    if not isinstance(предложение, РыночноеПредложение):
        raise ValueError("Требуется рыночное предложение.")
    if not isinstance(идентификатор_товара, str) or not идентификатор_товара.strip():
        raise ValueError("Требуется идентификатор товара.")
    товар = идентификатор_товара.strip()
    if предложение.идентификатор_товара != товар:
        raise ValueError("Предложение относится к другому товару.")
    if not isinstance(количество, int) or isinstance(количество, bool) or количество < 1:
        raise ValueError("Количество должно быть положительным целым числом.")
    if (
        not isinstance(предложение.количество, int)
        or isinstance(предложение.количество, bool)
        or предложение.количество < количество
    ):
        raise ValueError("Недостаточное или некорректное количество в предложении.")
    if not isinstance(предложение.цена, Decimal) or not предложение.цена.is_finite() or предложение.цена < 0:
        raise ValueError("Цена должна быть конечным неотрицательным Decimal.")
    if not isinstance(бюджет, Decimal) or not бюджет.is_finite() or бюджет < 0:
        raise ValueError("Бюджет должен быть конечным неотрицательным Decimal.")
    if not isinstance(валюта_бюджета, str) or not валюта_бюджета.strip():
        raise ValueError("Требуется валюта бюджета.")
    валюта = валюта_бюджета.strip().upper()
    if not isinstance(предложение.валюта, str) or предложение.валюта.strip().upper() != валюта:
        raise ValueError("Валюта предложения не совпадает с валютой бюджета.")

    with localcontext() as context:
        context.prec = (
            10
            + len(str(количество))
            + sum(len(value.as_tuple().digits) + abs(value.as_tuple().exponent) for value in (предложение.цена, бюджет))
        )
        стоимость = предложение.цена * количество
        остаток = бюджет - стоимость
    return ОценкаБюджетаЗакупки(
        идентификатор_товара=товар,
        идентификатор_предложения=предложение.идентификатор_предложения,
        количество=количество,
        валюта=валюта,
        стоимость=стоимость,
        остаток_бюджета=остаток,
        бюджет_достаточен=остаток >= 0,
    )
