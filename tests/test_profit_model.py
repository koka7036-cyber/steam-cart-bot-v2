from decimal import Decimal

import pytest

from profit_model import РасходыТовара


def test_себестоимость_и_прибыль_учитывают_все_расходы():
    расходы = РасходыТовара(
        закупка=Decimal("100"),
        комиссия_поставщика=Decimal("5"),
        конвертация=Decimal("2"),
        дополнительные_расходы=Decimal("3"),
        резерв_риска=Decimal("10"),
        фиксированная_комиссия_продажи=Decimal("4"),
        комиссия_продажи=Decimal("0.10"),
    )

    assert расходы.себестоимость == Decimal("120")
    assert расходы.прибыль(Decimal("150")) == Decimal("11")


def test_минимальная_цена_учитывает_целевую_прибыль_и_комиссию():
    расходы = РасходыТовара(закупка=Decimal("100"), комиссия_продажи=Decimal("0.10"))

    assert расходы.минимальная_цена() == Decimal("111.1111111111111111111111111")
    assert расходы.минимальная_цена(Decimal("18")) == Decimal("131.1111111111111111111111111")


@pytest.mark.parametrize("field", ["закупка", "резерв_риска"])
def test_отрицательные_расходы_запрещены(field):
    values = {"закупка": Decimal("0")}
    values[field] = Decimal("-1")
    with pytest.raises(ValueError):
        РасходыТовара(**values)


def test_комиссия_не_может_съесть_всю_цену():
    with pytest.raises(ValueError, match="меньше 1"):
        РасходыТовара(закупка=1, комиссия_продажи=1)
