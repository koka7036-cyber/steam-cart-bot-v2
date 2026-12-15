"""Сравнение поставщиков без сетевых запросов и без закупок."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from enum import StrEnum

from decimal_limits import MAX_SIGNIFICANT_DIGITS, is_within_monetary_range
from profit_model import РасходыТовара


@dataclass(frozen=True)
class КандидатПоставщика:
    имя: str
    цена_единицы: Decimal
    доступно: int | None
    срок_часов: Decimal
    успешность: Decimal
    возвраты: Decimal
    риск: Decimal
    валюта: str
    оптовые_цены: tuple[СтупеньОптовойЦены, ...] = ()
    доступность_подтверждена: bool | None = None
    курс_к_валюте_продажи: Decimal | None = None
    ставка_комиссии_поставщика: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if not isinstance(self.имя, str) or not self.имя.strip():
            raise ValueError("Имя поставщика не может быть пустым")
        if not isinstance(self.валюта, str) or not self.валюта.strip():
            raise ValueError("Валюта поставщика обязательна")
        object.__setattr__(self, "валюта", self.валюта.strip().upper())
        try:
            цена = Decimal(str(self.цена_единицы))
            срок = Decimal(str(self.срок_часов))
            success = Decimal(str(self.успешность))
            returns = Decimal(str(self.возвраты))
            risk = Decimal(str(self.риск))
            supplier_fee = Decimal(str(self.ставка_комиссии_поставщика))
            exchange_rate = (
                None if self.курс_к_валюте_продажи is None
                else Decimal(str(self.курс_к_валюте_продажи))
            )
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Числовые поля поставщика должны быть корректными") from None
        if not is_within_monetary_range(цена) or цена < 0:
            raise ValueError("Цена не может быть отрицательной или вне денежного диапазона")
        if not is_within_monetary_range(supplier_fee) or not 0 <= supplier_fee < 1:
            raise ValueError("Ставка комиссии поставщика должна быть от 0 до 1, не включая 1")
        object.__setattr__(self, "ставка_комиссии_поставщика", supplier_fee)
        if self.доступно is not None and (
            not isinstance(self.доступно, int) or isinstance(self.доступно, bool) or self.доступно < 0
        ):
            raise ValueError("Доступное количество должно быть null или неотрицательным целым числом")
        confirmed = self.доступность_подтверждена
        if confirmed is None:
            confirmed = self.доступно is not None
        elif not isinstance(confirmed, bool):
            raise ValueError("Подтверждение доступности должно быть логическим значением")
        object.__setattr__(self, "доступность_подтверждена", confirmed)
        try:
            tiers = tuple(self.оптовые_цены)
        except TypeError:
            raise ValueError("Оптовые цены должны быть последовательностью") from None
        if any(not isinstance(tier, СтупеньОптовойЦены) for tier in tiers):
            raise ValueError("Кандидат содержит некорректную оптовую ступень")
        if any(tier.валюта != self.валюта for tier in tiers):
            raise ValueError("Валюта оптовой ступени должна совпадать с валютой кандидата")
        thresholds = [tier.минимальное_количество for tier in tiers]
        if len(thresholds) != len(set(thresholds)):
            raise ValueError("Пороговые количества оптовых цен не должны повторяться")
        if not срок.is_finite() or срок < 0:
            raise ValueError("Срок не может быть отрицательным или нечисловым")
        for name, value in (("успешность", success), ("возвраты", returns), ("риск", risk)):
            if not value.is_finite() or not (Decimal("0") <= value <= Decimal("1")):
                raise ValueError(f"{name} должен быть в диапазоне 0..1")
        if exchange_rate is not None and (
            not is_within_monetary_range(exchange_rate) or exchange_rate <= 0
        ):
            raise ValueError("Курс к валюте продажи должен быть положительным числом в допустимом диапазоне")
        object.__setattr__(self, "цена_единицы", цена)
        object.__setattr__(self, "срок_часов", срок)
        object.__setattr__(self, "успешность", success)
        object.__setattr__(self, "возвраты", returns)
        object.__setattr__(self, "риск", risk)
        object.__setattr__(self, "оптовые_цены", tuple(sorted(tiers, key=lambda tier: tier.минимальное_количество)))
        object.__setattr__(self, "курс_к_валюте_продажи", exchange_rate)

    def ступень_для_количества(self, количество: int) -> СтупеньОптовойЦены | None:
        if not isinstance(количество, int) or isinstance(количество, bool) or количество < 1:
            raise ValueError("Количество должно быть положительным целым числом")
        eligible = [tier for tier in self.оптовые_цены if tier.минимальное_количество <= количество]
        return eligible[-1] if eligible else None


@dataclass(frozen=True)
class ОценкаПоставщика:
    кандидат: КандидатПоставщика
    себестоимость: Decimal
    прибыль: Decimal
    доминируется: bool
    применённая_цена: Decimal | None = None
    порог_опта: int | None = None
    курс_к_валюте_продажи: Decimal = Decimal("1")


def сравнить_поставщиков(
    кандидаты: list[КандидатПоставщика] | tuple[КандидатПоставщика, ...],
    другие_расходы: РасходыТовара,
    цена_продажи: Decimal,
    требуемое_количество: int,
    валюта_продажи: str,
) -> tuple[ОценкаПоставщика, ...]:
    """Вернуть кандидатов с расчётом и отметкой Pareto-доминирования.

    Никакие веса не задаются произвольно: решение о выборе остаётся за
    администратором или отдельным явно настроенным правилом.
    """
    if (
        not isinstance(требуемое_количество, int)
        or isinstance(требуемое_количество, bool)
        or требуемое_количество < 1
    ):
        raise ValueError("Требуемое количество должно быть положительным")
    if not isinstance(валюта_продажи, str) or not валюта_продажи.strip():
        raise ValueError("Валюта продажи обязательна")
    expected_currency = валюта_продажи.strip().upper()
    if другие_расходы.закупка != 0:
        raise ValueError("другие_расходы должны содержать закупку=0; цена поставщика берётся из кандидата")
    оценки = []
    calculation_precision = 3 * MAX_SIGNIFICANT_DIGITS + len(str(требуемое_количество)) + 4
    for candidate in кандидаты:
        if candidate.доступно is not None and candidate.доступно < требуемое_количество:
            continue
        exchange_rate = candidate.курс_к_валюте_продажи
        if candidate.валюта == expected_currency:
            if exchange_rate is not None and exchange_rate != Decimal("1"):
                raise ValueError("Для одинаковой валюты курс должен быть равен 1")
            exchange_rate = Decimal("1")
        elif exchange_rate is None:
            raise ValueError("Для иностранной валюты нужен явный курс к валюте продажи")
        tier = candidate.ступень_для_количества(требуемое_количество)
        supplier_unit_price = tier.цена_единицы if tier is not None else candidate.цена_единицы
        with localcontext() as context:
            context.prec = max(context.prec, calculation_precision)
            unit_price = supplier_unit_price * exchange_rate
            unit_cost = unit_price + unit_price * candidate.ставка_комиссии_поставщика
            стоимость = (другие_расходы.себестоимость + unit_cost) * требуемое_количество
            прибыль = (другие_расходы.прибыль(цена_продажи) - unit_cost) * требуемое_количество
        if not is_within_monetary_range(стоимость) or not is_within_monetary_range(прибыль):
            raise ValueError("Результат сравнения вне поддерживаемого денежного диапазона")
        оценки.append(ОценкаПоставщика(
            candidate, стоимость, прибыль, False,
            supplier_unit_price, tier.минимальное_количество if tier is not None else None,
            exchange_rate,
        ))
    result = []
    for item in оценки:
        dominated = any(
            other is not item and _доминирует(other, item)
            for other in оценки
        )
        result.append(ОценкаПоставщика(
            item.кандидат, item.себестоимость, item.прибыль, dominated,
            item.применённая_цена, item.порог_опта, item.курс_к_валюте_продажи,
        ))
    return tuple(result)


def рекомендовать_поставщиков(
    кандидаты: list[КандидатПоставщика] | tuple[КандидатПоставщика, ...],
    другие_расходы: РасходыТовара,
    цена_продажи: Decimal,
    требуемое_количество: int,
    валюта_продажи: str,
) -> tuple[ОценкаПоставщика, ...]:
    """Вернуть прибыльные Pareto-варианты с подтверждённым остатком для DRY RUN.

    Неизвестный остаток не считается безлимитным для рекомендации. Если
    остались несколько равноценных направлений, возвращаются все: функция
    не задаёт произвольные веса и не запускает закупку.
    """
    if (
        not isinstance(требуемое_количество, int)
        or isinstance(требуемое_количество, bool)
        or требуемое_количество < 1
    ):
        raise ValueError("Требуемое количество должно быть положительным")
    подтверждённые = tuple(
        кандидат for кандидат in кандидаты
        if кандидат.доступность_подтверждена
        and (кандидат.доступно is None or кандидат.доступно >= требуемое_количество)
    )
    оценки = сравнить_поставщиков(
        подтверждённые, другие_расходы, цена_продажи,
        требуемое_количество, валюта_продажи,
    )
    return tuple(оценка for оценка in оценки if not оценка.доминируется and оценка.прибыль > 0)


def _доминирует(left: ОценкаПоставщика, right: ОценкаПоставщика) -> bool:
    a, b = left.кандидат, right.кандидат
    better_or_equal = (
        left.себестоимость <= right.себестоимость
        and a.срок_часов <= b.срок_часов
        and a.успешность >= b.успешность
        and a.возвраты <= b.возвраты
        and a.риск <= b.риск
    )
    strictly_better = (
        left.себестоимость < right.себестоимость
        or a.срок_часов < b.срок_часов
        or a.успешность > b.успешность
        or a.возвраты < b.возвраты
        or a.риск < b.риск
    )
    return better_or_equal and strictly_better

@dataclass(frozen=True)
class СтупеньОптовойЦены:
    """Одна документированная цена LittleFox для порогового количества."""

    минимальное_количество: int
    цена_единицы: Decimal
    валюта: str
    цена_в_копейках: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.минимальное_количество, int)
            or isinstance(self.минимальное_количество, bool)
            or self.минимальное_количество < 1
        ):
            raise ValueError("Порог оптовой цены должен быть положительным целым числом")
        if not isinstance(self.валюта, str) or not self.валюта.strip():
            raise ValueError("Валюта оптовой цены обязательна")
        try:
            price = Decimal(str(self.цена_единицы))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Оптовая цена должна быть числом") from None
        if not is_within_monetary_range(price) or price < 0:
            raise ValueError("Оптовая цена вне поддерживаемого денежного диапазона")
        if (
            not isinstance(self.цена_в_копейках, int)
            or isinstance(self.цена_в_копейках, bool)
            or self.цена_в_копейках < 0
            or not is_within_monetary_range(Decimal(self.цена_в_копейках) / Decimal(100))
        ):
            raise ValueError("Точная оптовая цена в копейках должна быть неотрицательным целым числом")
        currency = self.валюта.strip().upper()
        if currency == "RUB" and price * Decimal(100) != Decimal(self.цена_в_копейках):
            raise ValueError("Оптовая цена в рублях должна совпадать с точной суммой в копейках")
        object.__setattr__(self, "цена_единицы", price)
        object.__setattr__(self, "валюта", currency)


@dataclass(frozen=True)
class ТоварПоставщика:
    """Нормализованная запись каталога поставщика (только чтение)."""

    поставщик: str
    идентификатор_товара: str
    название: str
    цена_единицы: Decimal
    валюта: str
    доступно: int | None
    оптовые_цены: tuple[СтупеньОптовойЦены, ...] = ()
    категория_id: str = ""
    категория_название: str = ""
    описание: str = ""

    def __post_init__(self) -> None:
        import unicodedata

        for name, limit in (("категория_id", 128), ("категория_название", 256), ("описание", 8192)):
            value = getattr(self, name)
            if (not isinstance(value, str) or len(value) > limit or any(
                    unicodedata.category(c) in {"Cc", "Cf", "Cs"} and not (name == "описание" and c in "\n\r\t")
                    for c in value)):
                raise ValueError("Некорректные сведения о категории или описании товара")
            object.__setattr__(self, name, value.strip())
        for name in ("поставщик", "идентификатор_товара", "название", "валюта"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Поставщик, идентификатор, название и валюта должны быть непустыми строками")
            object.__setattr__(self, name, value.strip())
        try:
            price = Decimal(str(self.цена_единицы))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Цена товара должна быть числом") from None
        if not is_within_monetary_range(price) or price < 0:
            raise ValueError("Цена товара не может быть отрицательной или вне денежного диапазона")
        if self.доступно is not None and (
            not isinstance(self.доступно, int) or isinstance(self.доступно, bool) or self.доступно < 0
        ):
            raise ValueError("Наличие товара должно быть null или неотрицательным целым числом")
        try:
            tiers = tuple(self.оптовые_цены)
        except TypeError:
            raise ValueError("Оптовые цены должны быть последовательностью") from None
        if any(not isinstance(tier, СтупеньОптовойЦены) for tier in tiers):
            raise ValueError("Каталог содержит некорректную оптовую цену")
        if any(tier.валюта != self.валюта.strip().upper() for tier in tiers):
            raise ValueError("Валюта оптовой ступени должна совпадать с валютой товара")
        thresholds = [tier.минимальное_количество for tier in tiers]
        if len(thresholds) != len(set(thresholds)):
            raise ValueError("Пороговые количества оптовых цен не должны повторяться")
        object.__setattr__(self, "цена_единицы", price)
        object.__setattr__(self, "валюта", self.валюта.upper())
        object.__setattr__(self, "оптовые_цены", tuple(sorted(tiers, key=lambda tier: tier.минимальное_количество)))

    def цена_для_количества(self, количество: int) -> Decimal:
        """Вернуть цену наибольшего подходящего порога, иначе базовую цену."""
        if not isinstance(количество, int) or isinstance(количество, bool) or количество < 1:
            raise ValueError("Количество должно быть положительным целым числом")
        eligible = [tier for tier in self.оптовые_цены if tier.минимальное_количество <= количество]
        return eligible[-1].цена_единицы if eligible else self.цена_единицы


class ПоставщикТолькоЧтение:
    """Контракт адаптера внешнего поставщика без метода покупки."""

    имя: str

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        raise NotImplementedError

    def найти(self, идентификатор_товара: str) -> tuple[ТоварПоставщика, ...]:
        товар = идентификатор_товара.strip()
        if not товар:
            raise ValueError("Идентификатор товара не может быть пустым")
        return tuple(item for item in self.каталог() if item.идентификатор_товара == товар)


class СостояниеКаталога(StrEnum):
    УСПЕХ = "успех"
    ОШИБКА = "ошибка"


@dataclass(frozen=True)
class РезультатКаталога:
    """Нормализованный результат адаптера; ошибки не маскируются пустым каталогом."""

    состояние: СостояниеКаталога
    товары: tuple[ТоварПоставщика, ...] = ()
    ошибка: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.состояние, СостояниеКаталога):
            raise ValueError("состояние каталога задано некорректно")
        if not isinstance(self.ошибка, str):
            raise ValueError("ошибка каталога должна быть строкой")
        try:
            товары = tuple(self.товары)
        except TypeError:
            raise ValueError("товары каталога должны быть последовательностью") from None
        if any(not isinstance(item, ТоварПоставщика) for item in товары):
            raise ValueError("каталог содержит товар некорректного типа")
        object.__setattr__(self, "товары", товары)
        if self.состояние == СостояниеКаталога.УСПЕХ and self.ошибка:
            raise ValueError("успешный результат не должен содержать ошибку")
        if self.состояние == СостояниеКаталога.ОШИБКА:
            if not self.ошибка.strip():
                raise ValueError("ошибка каталога должна содержать причину")
            if товары:
                raise ValueError("ошибка каталога не должна содержать частичные товары")


def получить_каталог_безопасно(поставщик: ПоставщикТолькоЧтение) -> РезультатКаталога:
    """Вызвать read-only адаптер и вернуть явную ошибку без закупки или повтора."""
    try:
        supplier_name = getattr(поставщик, "имя", None)
        if not isinstance(supplier_name, str) or not supplier_name.strip():
            raise ValueError("supplier identity is invalid")
        supplier_name = supplier_name.strip()
        items = tuple(поставщик.каталог())
        if any(not isinstance(item, ТоварПоставщика) for item in items):
            raise TypeError("supplier returned invalid catalog item")
        if any(item.поставщик != supplier_name for item in items):
            raise ValueError("supplier returned item owned by another supplier")
        identifiers = [item.идентификатор_товара for item in items]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("supplier returned duplicate product IDs")
        return РезультатКаталога(СостояниеКаталога.УСПЕХ, items)
    except Exception as exc:
        return РезультатКаталога(СостояниеКаталога.ОШИБКА, ошибка=type(exc).__name__)


@dataclass(frozen=True)
class КаталогПоставщика(ПоставщикТолькоЧтение):
    """Безсетевой адаптер для тестов и будущих API-коннекторов."""

    имя: str
    товары: tuple[ТоварПоставщика, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.имя, str) or not self.имя.strip():
            raise ValueError("Имя поставщика не может быть пустым")
        object.__setattr__(self, "имя", self.имя.strip())
        товары = tuple(self.товары)
        if any(item.поставщик != self.имя for item in товары):
            raise ValueError("Товар каталога принадлежит другому поставщику")
        ids = [item.идентификатор_товара for item in товары]
        if len(ids) != len(set(ids)):
            raise ValueError("Каталог не может содержать дублирующиеся товары")
        object.__setattr__(self, "товары", товары)

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        return self.товары


def объединить_каталоги(
    поставщики: tuple[ПоставщикТолькоЧтение, ...] | list[ПоставщикТолькоЧтение],
) -> tuple[ТоварПоставщика, ...]:
    """Собрать read-only каталог; дубли не скрываются, а отклоняются."""
    result = tuple(item for supplier in поставщики for item in supplier.каталог())
    keys = [(item.поставщик, item.идентификатор_товара) for item in result]
    if len(keys) != len(set(keys)):
        raise ValueError("Объединённый каталог содержит дублирующиеся записи")
    return result
