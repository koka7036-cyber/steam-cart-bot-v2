import pytest

from system_status import КомпонентСостояния, Состояние, собрать_снимок


def test_snapshot_aggregates_required_components():
    snapshot = собрать_снимок(
        [
            КомпонентСостояния("FunPay", Состояние.ОК, 120),
            КомпонентСостояния("Steam", Состояние.ОК, 90),
            КомпонентСостояния("Telegram", Состояние.ПРЕДУПРЕЖДЕНИЕ),
            КомпонентСостояния("склад", Состояние.ОК),
            КомпонентСостояния("заказы", Состояние.ОК),
            КомпонентСостояния("внешние API", Состояние.ОК),
        ],
        очередь=2,
    )
    assert snapshot.состояние == Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert snapshot.очередь == 2


def test_error_is_fail_closed_and_requires_reason():
    with pytest.raises(ValueError):
        КомпонентСостояния("Steam", Состояние.ОШИБКА)
    snapshot = собрать_снимок([КомпонентСостояния("Steam", Состояние.ОШИБКА, ошибка="offline")])
    assert snapshot.состояние == Состояние.ОШИБКА


def test_duplicate_components_are_rejected():
    component = КомпонентСостояния("FunPay", Состояние.ОК)
    with pytest.raises(ValueError):
        собрать_снимок([component, component])
