from decimal import Decimal
from financial_analytics import построить_финансовый_отчёт


def row(revenue="100", cost="60", commission="10", supplier="s1"):
    return {"confirmed": True, "revenue": revenue, "cost": cost, "commission": commission, "supplier": supplier}


def test_финансовый_отчёт_считает_прибыль_маржу_и_средний_чек():
    report = построить_финансовый_отчёт([row(), row("200", "100", "20", "s2")])
    assert report.заказы == 2
    assert report.выручка == Decimal("300")
    assert report.себестоимость == Decimal("160")
    assert report.комиссии == Decimal("30")
    assert report.прибыль == Decimal("110")
    assert report.маржа == Decimal("110") / Decimal("300")
    assert report.средний_чек == Decimal("150")


def test_финансовый_отчёт_агрегирует_поставщиков():
    report = построить_финансовый_отчёт([row(), row(supplier="s1")])
    assert report.по_поставщикам["s1"]["orders"] == 2
    assert report.по_поставщикам["s1"]["profit"] == Decimal("60")


def test_неполные_финансовые_поля_не_выдумываются():
    report = построить_финансовый_отчёт([row(), {"confirmed": True, "revenue": 100}])
    assert report.прибыль is None
    assert report.маржа is None
    assert report.причина_неполноты == "отсутствуют_явные_финансовые_поля"


def test_неподтверждённые_записи_не_учитываются():
    report = построить_финансовый_отчёт([{**row(), "confirmed": False}])
    assert report.заказы == 0
    assert report.прибыль == Decimal("0")
