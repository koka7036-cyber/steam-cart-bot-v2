"""Безопасный dry-run плана закупки без выполнения покупки."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from decimal_limits import is_within_monetary_range
from market_model import РыночноеПредложение
from profit_model import РасходыТовара

_MAX_PREVIEW_QUANTITY = 10_000


def _decimal(value: Decimal | int | str, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} не может быть отрицательным или нечисловым")
    return result


def _money(value: Decimal | int | str, field: str) -> Decimal:
    result = _decimal(value, field)
    if not is_within_monetary_range(result):
        raise ValueError(f"{field} вне поддерживаемого денежного диапазона")
    return result


@dataclass(frozen=True)
class ОграниченияЗакупки:
    максимальная_цена: Decimal
    количество: int
    максимум_у_продавца: int = 0
    минимальный_рейтинг: Decimal | None = None
    валюта: str | None = None
    максимальный_бюджет: Decimal | None = None
    минимальная_прибыль: Decimal = Decimal("0")
    дневной_бюджет: Decimal | None = None
    потрачено_сегодня: Decimal = Decimal("0")
    разрешённые_продавцы: frozenset[str] = frozenset()
    запрещённые_продавцы: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "максимальная_цена", _money(self.максимальная_цена, "максимальная_цена"))
        if (
            not isinstance(self.количество, int)
            or isinstance(self.количество, bool)
            or not 1 <= self.количество <= _MAX_PREVIEW_QUANTITY
        ):
            raise ValueError("Количество выходит за допустимый диапазон предпросмотра")
        if not isinstance(self.максимум_у_продавца, int) or isinstance(self.максимум_у_продавца, bool) or self.максимум_у_продавца < 0:
            raise ValueError("максимум_у_продавца не может быть отрицательным")
        if self.минимальный_рейтинг is not None:
            object.__setattr__(self, "минимальный_рейтинг", _decimal(self.минимальный_рейтинг, "минимальный_рейтинг"))
        if self.валюта is not None:
            if not self.валюта.strip():
                raise ValueError("валюта не может быть пустой")
            object.__setattr__(self, "валюта", self.валюта.strip().upper())
        for name in ("максимальный_бюджет", "дневной_бюджет"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _money(value, name))
        object.__setattr__(self, "минимальная_прибыль", _money(self.минимальная_прибыль, "минимальная_прибыль"))
        object.__setattr__(self, "потрачено_сегодня", _money(self.потрачено_сегодня, "потрачено_сегодня"))
        if self.дневной_бюджет is not None and self.потрачено_сегодня > self.дневной_бюджет:
            raise ValueError("потрачено_сегодня не может превышать дневной_бюджет")
        if self.разрешённые_продавцы & self.запрещённые_продавцы:
            raise ValueError("продавец не может одновременно быть в белом и чёрном списке")


@dataclass(frozen=True)
class ПредпросмотрЗакупки:
    товар: str
    выбранные_предложения: tuple[РыночноеПредложение, ...]
    запрошенное_количество: int
    общая_стоимость: Decimal
    прибыль_на_единицу: Decimal
    общая_прибыль: Decimal
    статус: str
    причина: str


def построить_dry_run_закупки(
    товар: str,
    предложения: list[РыночноеПредложение] | tuple[РыночноеПредложение, ...],
    ограничения: ОграниченияЗакупки,
    прочие_расходы: РасходыТовара,
    цена_продажи: Decimal,
) -> ПредпросмотрЗакупки:
    """Сформировать план; функция намеренно не вызывает площадки и не меняет склад."""
    if not товар.strip():
        raise ValueError("товар не может быть пустым")
    if прочие_расходы.закупка != 0:
        raise ValueError("прочие_расходы должны содержать закупку=0; цена закупки берётся из выбранных предложений")
    кандидаты = sorted(
        (
            p for p in предложения
            if p.идентификатор_товара == товар
            and (not ограничения.разрешённые_продавцы or (p.продавец or p.источник) in ограничения.разрешённые_продавцы)
            and (p.продавец or p.источник) not in ограничения.запрещённые_продавцы
            and p.цена <= ограничения.максимальная_цена
            and (
                ограничения.валюта is None
                or p.валюта.strip().upper() == ограничения.валюта.strip().upper()
            )
            and (
                ограничения.минимальный_рейтинг is None
                or (p.рейтинг is not None and p.рейтинг >= ограничения.минимальный_рейтинг)
            )
        ),
        key=lambda p: p.цена,
    )
    выбранные: list[РыночноеПредложение] = []
    по_продавцам: dict[str, int] = {}
    for предложение in кандидаты:
        лимит = ограничения.максимум_у_продавца
        доступно = предложение.количество
        if лимит:
            доступно = min(доступно, max(0, лимит - по_продавцам.get(предложение.продавец or предложение.источник, 0)))
        взять = min(доступно, ограничения.количество - len(выбранные))
        выбранные.extend([предложение] * взять)
        продавец = предложение.продавец or предложение.источник
        по_продавцам[продавец] = по_продавцам.get(продавец, 0) + взять
        if len(выбранные) >= ограничения.количество:
            break
    общая_стоимость = sum((p.цена for p in выбранные), Decimal("0"))
    if not is_within_monetary_range(общая_стоимость):
        raise ValueError("Общая стоимость вне поддерживаемого денежного диапазона")
    if len(выбранные) < ограничения.количество:
        return ПредпросмотрЗакупки(товар, tuple(выбранные), ограничения.количество, общая_стоимость, Decimal("0"), Decimal("0"), "остановить", "недостаточно_подходящих_предложений")
    общая_прибыль = (
        прочие_расходы.прибыль(цена_продажи) * Decimal(ограничения.количество)
        - общая_стоимость
    )
    прибыль_на_единицу = общая_прибыль / Decimal(ограничения.количество)
    if (
        not is_within_monetary_range(общая_прибыль)
        or not is_within_monetary_range(прибыль_на_единицу)
    ):
        raise ValueError("Прибыль вне поддерживаемого денежного диапазона")
    дневной_остаток = (
        None if ограничения.дневной_бюджет is None
        else ограничения.дневной_бюджет - ограничения.потрачено_сегодня
    )
    if общая_прибыль < ограничения.минимальная_прибыль:
        причина = "защита_минимальной_прибыли"
        статус = "остановить"
    elif ограничения.максимальный_бюджет is not None and общая_стоимость > ограничения.максимальный_бюджет:
        причина = "превышен_бюджет_закупки"
        статус = "остановить"
    elif дневной_остаток is not None and общая_стоимость > дневной_остаток:
        причина = "превышен_дневной_бюджет"
        статус = "остановить"
    else:
        причина = "требуется_ручное_подтверждение"
        статус = "dry_run"
    return ПредпросмотрЗакупки(товар, tuple(выбранные), ограничения.количество, общая_стоимость, прибыль_на_единицу, общая_прибыль, статус, причина)
