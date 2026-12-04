from decimal import Decimal

from automation_pause import КонтекстПаузы
from automation_status import build_automation_status


def context(**changes):
    value = dict(доступный_остаток=10, доступный_бюджет=Decimal("100"), себестоимость_выгодна=True, ошибка_поставщика=False, критическая_ошибка=False)
    value.update(changes)
    return КонтекстПаузы(**value)


def test_status_reports_safe_work_only_after_all_facts():
    text = build_automation_status(context(изменение_рынка_процентов=1, допустимое_изменение_рынка_процентов=5))
    assert "Статус: <code>работа</code>" in text
    assert "рынок" in text


def test_status_reports_unknown_budget_as_pause():
    text = build_automation_status(context(доступный_бюджет=None))
    assert "Статус: <code>пауза</code>" in text
    assert "бюджет_неизвестен" in text


def test_status_reports_unknown_profitability_as_pause():
    text = build_automation_status(context(себестоимость_выгодна=None))
    assert "невыгодная_себестоимость" in text