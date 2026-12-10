from decimal import Decimal, localcontext

import pytest

from profit_model import РасходыТовара
from supplier_model import (
    КаталогПоставщика,
    КандидатПоставщика,
    РезультатКаталога,
    ТоварПоставщика,
    СостояниеКаталога,
    СтупеньОптовойЦены,
    объединить_каталоги,
    получить_каталог_безопасно,
    рекомендовать_поставщиков,
    сравнить_поставщиков,
)


def candidate(name, price, available=10, speed="1", success="1", returns="0", risk="0", wholesale_tiers=(), availability_confirmed=None):
    return КандидатПоставщика(name, Decimal(price), available, Decimal(speed), Decimal(success), Decimal(returns), Decimal(risk), "RUB", wholesale_tiers, availability_confirmed)


@pytest.mark.parametrize("name", [None, 7])
def test_имя_поставщика_должно_быть_строкой(name):
    with pytest.raises(ValueError, match="Имя поставщика"):
        candidate(name, "10")


def test_сравнение_проверяет_курс_только_при_достаточном_остатке():
    foreign = КандидатПоставщика("foreign", "10", 1, "1", "1", "0", "0", "USD")
    local = candidate("local", "10", available=2)

    result = сравнить_поставщиков([foreign, local], РасходыТовара(0), Decimal(20), 2, "RUB")

    assert [evaluation.кандидат for evaluation in result] == [local]


def test_сравнение_исключает_недоступного_поставщика_и_помечает_доминируемого():
    candidates = [candidate("cheap", "10", speed="2"), candidate("fast", "12", speed="1"), candidate("none", "1", available=0)]
    result = сравнить_поставщиков(candidates, РасходыТовара(0), Decimal(20), 1, "RUB")
    assert [x.кандидат.имя for x in result] == ["cheap", "fast"]
    assert all(not x.доминируется for x in result)


def test_рекомендация_не_считает_неизвестный_остаток_доступным():
    candidates = [
        candidate("подтверждённый", "12", available=2),
        candidate("остаток_неизвестен", "1", available=None),
    ]

    result = рекомендовать_поставщиков(
        candidates, РасходыТовара(0), Decimal("20"), 2, "RUB",
    )

    assert [item.кандидат.имя for item in result] == ["подтверждённый"]


def test_рекомендация_принимает_явно_подтверждённый_безлимитный_остаток():
    candidates = [candidate("безлимит", "10", available=None, availability_confirmed=True)]

    result = рекомендовать_поставщиков(
        candidates, РасходыТовара(0), Decimal("20"), 500, "RUB",
    )

    assert [item.кандидат.имя for item in result] == ["безлимит"]


def test_рекомендация_исключает_убыток_и_нулевую_прибыль():
    candidates = [
        candidate("убыток", "11", available=2),
        candidate("без прибыли", "10", available=2),
        candidate("с прибылью", "9", available=2),
    ]
    result = рекомендовать_поставщиков(
        candidates, РасходыТовара(0, комиссия_продажи="0.2"), Decimal("12.5"), 2, "RUB",
    )
    assert [item.кандидат.имя for item in result] == ["с прибылью"]


def test_рекомендация_возвращает_все_недоминируемые_варианты():
    candidates = [
        candidate("дешевле", "10", available=2, success="0.8"),
        candidate("надёжнее", "12", available=2, success="1"),
        candidate("хуже", "13", available=2, success="0.7", speed="2"),
    ]

    result = рекомендовать_поставщиков(
        candidates, РасходыТовара(0), Decimal("20"), 2, "RUB",
    )

    assert [item.кандидат.имя for item in result] == ["дешевле", "надёжнее"]
    assert all(not item.доминируется for item in result)


def test_явно_худший_поставщик_помечается_доминируемым():
    candidates = [candidate("better", "10", speed="1"), candidate("worse", "12", speed="2")]
    result = сравнить_поставщиков(candidates, РасходыТовара(0), Decimal(20), 1, "RUB")
    assert result[0].доминируется is False
    assert result[1].доминируется is True


def test_сравнение_считает_прибыль_по_фактической_цене_поставщика():
    result = сравнить_поставщиков([candidate("seller", "10")], РасходыТовара(0), Decimal(20), 2, "RUB")
    assert result[0].себестоимость == Decimal(20)
    assert result[0].прибыль == Decimal(20)


def test_сравнение_применяет_оптовую_ступень_для_требуемого_количества():
    tier = СтупеньОптовойЦены(5, "15", "RUB", 1500)
    result = сравнить_поставщиков(
        [candidate("seller", "20", wholesale_tiers=(tier,))],
        РасходыТовара(0), Decimal("25"), 5, "RUB",
    )

    assert result[0].себестоимость == Decimal("75")
    assert result[0].прибыль == Decimal("50")
    assert result[0].применённая_цена == Decimal("15")
    assert result[0].порог_опта == 5

    below_tier = сравнить_поставщиков(
        [candidate("seller", "20", wholesale_tiers=(tier,))],
        РасходыТовара(0), Decimal("25"), 4, "RUB",
    )
    assert below_tier[0].себестоимость == Decimal("80")
    assert below_tier[0].применённая_цена == Decimal("20")
    assert below_tier[0].порог_опта is None


def test_supplier_comparison_is_independent_of_callers_decimal_precision():
    candidates = [candidate("seller", "7.25", available=2)]
    expenses = РасходыТовара(
        0,
        комиссия_продажи="0.125",
        дополнительные_расходы="0.25",
    )
    expected = сравнить_поставщиков(candidates, expenses, Decimal("20"), 2, "RUB")
    assert expected[0].себестоимость == Decimal("15.00")
    assert expected[0].прибыль == Decimal("20.00")
    with localcontext() as context:
        context.prec = 6
        actual = сравнить_поставщиков(candidates, expenses, Decimal("20"), 2, "RUB")

    assert actual == expected


def test_unlimited_supplier_candidate_is_eligible_for_any_requested_quantity():
    result = сравнить_поставщиков(
        [candidate("безлимит", "3.25", available=None)],
        РасходыТовара(0), Decimal("10"), 500, "RUB",
    )

    assert len(result) == 1
    assert result[0].кандидат.доступно is None
    assert result[0].себестоимость == Decimal("1625.00")


@pytest.mark.parametrize("quantity", [True, 1.5, 0, -1])
def test_сравнение_отклоняет_некорректное_требуемое_количество(quantity):
    with pytest.raises(ValueError, match="количество должно быть положительным"):
        сравнить_поставщиков([candidate("seller", "10")], РасходыТовара(0), Decimal(20), quantity, "RUB")


def test_кандидат_отклоняет_цену_за_пределами_общего_денежного_диапазона():
    with pytest.raises(ValueError, match="вне денежного диапазона"):
        candidate("seller", "1e1001")


def test_сравнение_отклоняет_итоговую_сумму_за_пределами_денежного_диапазона():
    with pytest.raises(ValueError, match="денежного диапазона"):
        сравнить_поставщиков([candidate("seller", "1", available=10**1001)], РасходыТовара(0), Decimal(2), 10**1001, "RUB")


def test_supplier_comparison_rejects_precision_that_default_decimal_context_would_round():
    supplier = candidate(
        "seller",
        "0.9234567890123456789012345678",
        available=2,
    )

    with pytest.raises(ValueError, match="денежного диапазона"):
        сравнить_поставщиков(
            [supplier],
            РасходыТовара(0),
            Decimal("1"),
            2,
            "RUB",
        )


def test_кандидат_нормализует_числа_и_отклоняет_bool_количество():
    item = КандидатПоставщика("seller", "10.5", 2, "1.0", "0.9", "0.1", "0.2", "RUB")
    assert item.цена_единицы == Decimal("10.5")
    assert item.успешность == Decimal("0.9")
    import pytest
    with pytest.raises(ValueError):
        КандидатПоставщика("seller", 10, True, 1, 1, 0, 0, "RUB")


def test_сравнение_запрещает_дублирование_закупочной_цены():
    import pytest
    with pytest.raises(ValueError):
        сравнить_поставщиков([candidate("seller", "10")], РасходыТовара(1), Decimal(20), 1, "RUB")


def test_supplier_comparison_blocks_mixed_currency_candidates():
    usd = КандидатПоставщика(
        "usd", "1", 10, "1", "1", "0", "0", "USD",
        курс_к_валюте_продажи="90",
    )
    result = сравнить_поставщиков(
        [candidate("rub", "95"), usd], РасходыТовара(0), Decimal(100), 1, "RUB",
    )

    assert [item.себестоимость for item in result] == [Decimal("95"), Decimal("90")]
    assert result[1].прибыль == Decimal("10")
    assert result[1].курс_к_валюте_продажи == Decimal("90")
    assert result[0].доминируется is True
    assert result[1].доминируется is False


@pytest.mark.parametrize("rate", [None, "0", "-1", "NaN", "Infinity", True])
def test_сравнение_иностранной_валюты_требует_корректный_явный_курс(rate):
    with pytest.raises(ValueError):
        supplier = КандидатПоставщика(
            "usd", "1", 10, "1", "1", "0", "0", "USD",
            курс_к_валюте_продажи=rate,
        )
        сравнить_поставщиков([supplier], РасходыТовара(0), Decimal(100), 1, "RUB")


def test_same_currency_supplier_rejects_an_unnecessary_non_unit_exchange_rate():
    supplier = КандидатПоставщика(
        "rub", "1", 10, "1", "1", "0", "0", "RUB",
        курс_к_валюте_продажи="90",
    )
    with pytest.raises(ValueError, match="курс"):
        сравнить_поставщиков([supplier], РасходыТовара(0), Decimal(100), 1, "RUB")

def test_read_only_каталог_нормализует_валюту_и_ищет_товар():
    item = ТоварПоставщика("api-a", "product-1", "Card set", "10.50", "rub", 3)
    catalog = КаталогПоставщика("api-a", (item,))
    assert catalog.каталог()[0].валюта == "RUB"
    assert catalog.найти("product-1") == (item,)
    assert catalog.найти("missing") == ()


def test_supplier_catalog_allows_explicit_unlimited_availability():
    item = ТоварПоставщика("api-a", "product-1", "Card set", "10.50", "RUB", None)

    assert item.доступно is None


def test_supplier_catalog_selects_the_best_eligible_wholesale_tier():
    item = ТоварПоставщика(
        "api", "p1", "Card", "20", "RUB", 20,
        оптовые_цены=(
            СтупеньОптовойЦены(5, "18", "rub", 1800),
            СтупеньОптовойЦены(10, "15", "RUB", 1500),
        ),
    )

    assert [tier.минимальное_количество for tier in item.оптовые_цены] == [5, 10]
    assert item.цена_для_количества(4) == Decimal("20")
    assert item.цена_для_количества(7) == Decimal("18")
    assert item.цена_для_количества(10) == Decimal("15")


def test_supplier_catalog_rejects_duplicate_wholesale_thresholds_and_mixed_currencies():
    first = СтупеньОптовойЦены(5, "18", "RUB", 1800)
    with pytest.raises(ValueError, match="Порог"):
        ТоварПоставщика("api", "p1", "Card", "20", "RUB", 20, (first, СтупеньОптовойЦены(5, "17", "RUB", 1700)))
    with pytest.raises(ValueError, match="Валюта"):
        ТоварПоставщика("api", "p1", "Card", "20", "RUB", 20, (СтупеньОптовойЦены(5, "18", "USD", 1800),))


@pytest.mark.parametrize("quantity", [True, 0, -1, 1.5])
def test_supplier_catalog_rejects_invalid_quantity_for_wholesale_price(quantity):
    item = ТоварПоставщика("api", "p1", "Card", "20", "RUB", 20)

    with pytest.raises(ValueError, match="Количество"):
        item.цена_для_количества(quantity)


def test_wholesale_tier_rejects_boolean_exact_price():
    with pytest.raises(ValueError, match="копейках"):
        СтупеньОптовойЦены(5, "18", "RUB", True)


def test_rub_wholesale_tier_requires_display_price_to_match_exact_kopeks():
    with pytest.raises(ValueError, match="совпадать"):
        СтупеньОптовойЦены(5, "18.01", "RUB", 1800)


def test_supplier_candidate_rejects_duplicate_wholesale_thresholds_and_mixed_currencies():
    rub_tier = СтупеньОптовойЦены(5, "18", "RUB", 1800)
    with pytest.raises(ValueError, match="Пороговые количества"):
        candidate("seller", "20", wholesale_tiers=(rub_tier, rub_tier))
    usd_tier = СтупеньОптовойЦены(5, "1.8", "USD", 1800)
    with pytest.raises(ValueError, match="Валюта оптовой ступени"):
        candidate("seller", "20", wholesale_tiers=(usd_tier,))


@pytest.mark.parametrize(
    "price",
    ("1e1001", "1e-1001", "12345678901234567890123456789"),
)
def test_supplier_catalog_item_rejects_price_outside_shared_monetary_range(price):
    with pytest.raises(ValueError, match="вне денежного диапазона"):
        ТоварПоставщика("api-a", "product-1", "Card set", price, "RUB", 3)


def test_товар_каталога_нормализует_идентификаторы_до_поиска_и_дедупликации():
    import pytest

    item = ТоварПоставщика(" api-a ", " product-1 ", " Card set ", "10", " rub ", 3)
    catalog = КаталогПоставщика(" api-a ", (item,))

    assert catalog.найти("product-1") == (item,)
    assert item.поставщик == "api-a"
    assert item.идентификатор_товара == "product-1"
    assert item.валюта == "RUB"
    with pytest.raises(ValueError, match="дублирующиеся товары"):
        КаталогПоставщика("api-a", (item, ТоварПоставщика("api-a", "product-1 ", "Other", 11, "RUB", 1)))


def test_read_only_каталог_отклоняет_дубли():
    import pytest
    item = ТоварПоставщика("api-a", "product-1", "Card set", 10, "RUB", 1)
    with pytest.raises(ValueError):
        КаталогПоставщика("api-a", (item, item))


def test_объединение_каталогов_не_скрывает_дубли():
    import pytest
    first = ТоварПоставщика("a", "same", "A", 10, "RUB", 1)
    second = ТоварПоставщика("b", "same", "B", 11, "RUB", 1)
    assert len(объединить_каталоги([КаталогПоставщика("a", (first,)), КаталогПоставщика("b", (second,))])) == 2
    with pytest.raises(ValueError):
        объединить_каталоги([КаталогПоставщика("a", (first,)), КаталогПоставщика("a", (first,))])


def test_адаптер_возвращает_явную_ошибку_а_не_пустой_каталог():
    class Broken:
        имя = "api"

        def каталог(self):
            raise TimeoutError("Authorization: Bearer PRIVATE_SECRET")

    result = получить_каталог_безопасно(Broken())
    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert "TimeoutError" in result.ошибка
    assert "PRIVATE_SECRET" not in result.ошибка
    assert "Bearer" not in result.ошибка


def test_адаптер_отклоняет_результат_неправильного_типа():
    class Invalid:
        имя = "api"

        def каталог(self):
            return (object(),)

    result = получить_каталог_безопасно(Invalid())

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "TypeError"


@pytest.mark.parametrize(
    "supplier_name,items",
    [
        ("api", (ТоварПоставщика("other", "p1", "Card", 1, "RUB", 1),)),
        ("api", (
            ТоварПоставщика("api", "p1", "Card", 1, "RUB", 1),
            ТоварПоставщика("api", "p1", "Card duplicate", 2, "RUB", 1),
        )),
    ],
)
def test_адаптер_отклоняет_чужие_и_дублирующиеся_позиции(supplier_name, items):
    class Invalid:
        имя = supplier_name

        def каталог(self):
            return items

    result = получить_каталог_безопасно(Invalid())

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"


def test_результат_каталога_не_разрешает_частичные_данные_или_ошибочный_тип():
    item = ТоварПоставщика("api", "p1", "Card", 1, "RUB", 1)
    with pytest.raises(ValueError, match="частичные товары"):
        РезультатКаталога(СостояниеКаталога.ОШИБКА, (item,), "RuntimeError")
    with pytest.raises(ValueError, match="некорректного типа"):
        РезультатКаталога(СостояниеКаталога.УСПЕХ, (object(),))
    with pytest.raises(ValueError, match="состояние каталога"):
        РезультатКаталога("success")
