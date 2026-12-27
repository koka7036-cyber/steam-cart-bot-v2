import pytest

from system_status import (
    КомпонентСостояния,
    СводкаОчереди,
    Состояние,
    собрать_снимок,
    собрать_снимок_магазина,
)
from services.sqlite_trading_read_model import СводкаСкладаЯдра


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


def test_store_status_builder_keeps_unverified_inventory_orders_and_apis_unknown():
    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=True,
    )

    states = {item.имя: item.состояние for item in snapshot.компоненты}
    assert states == {
        "FunPay": Состояние.НЕИЗВЕСТНО,
        "Playerok": Состояние.НЕИЗВЕСТНО,
        "Steam": Состояние.ОК,
        "Telegram": Состояние.ОК,
        "склад": Состояние.НЕИЗВЕСТНО,
        "Общее торговое ядро": Состояние.НЕИЗВЕСТНО,
        "заказы": Состояние.НЕИЗВЕСТНО,
        "внешние API": Состояние.НЕИЗВЕСТНО,
        "API поставщиков": Состояние.НЕИЗВЕСТНО,
        "Резервная копия": Состояние.НЕИЗВЕСТНО,
        "Восстановление обновления": Состояние.НЕИЗВЕСТНО,
    }


def test_store_status_builder_uses_playerok_monitor_state_without_raw_error_details():
    listening = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        playerok_state={"state": "listening", "last_error": "private diagnostic"},
    )
    failed = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        playerok_state={"state": "error", "last_error": "synthetic secret-bearing error"},
    )

    listening_component = next(item for item in listening.компоненты if item.имя == "Playerok")
    failed_component = next(item for item in failed.компоненты if item.имя == "Playerok")
    assert listening_component.состояние is Состояние.ОК
    assert failed_component.состояние is Состояние.ОШИБКА
    assert failed_component.ошибка == "Слушатель Playerok остановлен или недоступен."
    assert "secret" not in failed_component.ошибка


def test_store_status_builder_leaves_external_api_unknown_without_live_probe():
    snapshot = собрать_снимок_магазина(
        funpay_online=True,
        steam_session_valid=False,
        очередь=3,
    )

    states = {item.имя: item.состояние for item in snapshot.компоненты}
    assert states["FunPay"] is Состояние.ОК
    assert states["Steam"] is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert states["внешние API"] is Состояние.НЕИЗВЕСТНО
    assert states["API поставщиков"] is Состояние.НЕИЗВЕСТНО
    assert snapshot.очередь == 3


def test_store_status_builder_includes_each_provider_component_in_shared_snapshot():
    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        компоненты_api_поставщиков=(
            КомпонентСостояния("API поставщика 1", Состояние.ОК),
            КомпонентСостояния("API поставщика 2", Состояние.ПРЕДУПРЕЖДЕНИЕ),
        ),
    )

    states = {item.имя: item.состояние for item in snapshot.компоненты}
    assert states["API поставщика 1"] is Состояние.ОК
    assert states["API поставщика 2"] is Состояние.ПРЕДУПРЕЖДЕНИЕ
    assert "API поставщиков" not in states


def test_store_status_builder_does_not_claim_unmeasured_queue_or_error_counts_are_zero():
    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
    )

    assert snapshot.очередь is None
    assert snapshot.ошибки is None


def test_store_status_builder_keeps_measured_queue_breakdown_and_total():
    queue = СводкаОчереди(готово=2, отложено=1, обрабатывается=3, ручная_проверка=4, завершено=5)

    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        сводка_очереди=queue,
    )

    assert snapshot.очередь == 10
    assert snapshot.сводка_очереди == queue


def test_store_status_keeps_funpay_queue_separate_from_playerok_total():
    funpay = СводкаОчереди(готово=3, отложено=1, обрабатывается=0, ручная_проверка=2)
    snapshot = собрать_снимок_магазина(
        funpay_online=False, steam_session_valid=False, сводка_очереди_funpay=funpay,
    )
    assert snapshot.сводка_очереди_funpay == funpay
    assert snapshot.очередь is None
    with pytest.raises(ValueError, match="сводка очереди FunPay"):
        собрать_снимок_магазина(
            funpay_online=False, steam_session_valid=False, сводка_очереди_funpay={},
        )


def test_queue_breakdown_rejects_negative_and_boolean_counts():
    with pytest.raises(ValueError):
        СводкаОчереди(готово=0, отложено=-1, обрабатывается=0, ручная_проверка=0)
    with pytest.raises(ValueError):
        СводкаОчереди(готово=True, отложено=0, обрабатывается=0, ручная_проверка=0)


@pytest.mark.parametrize("value", [-1, True, 1.5])
def test_store_status_rejects_invalid_verified_aggregates(value):
    with pytest.raises(ValueError, match="счётчики магазина"):
        собрать_снимок_магазина(
            funpay_online=False,
            steam_session_valid=False,
            доступные_сеты=value,
        )


def test_store_status_accepts_explicitly_verified_inventory_and_funpay_ledger_counts():
    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        доступные_сеты=5,
        записи_заказов_funpay=12,
    )

    assert snapshot.доступные_сеты == 5
    assert snapshot.записи_заказов_funpay == 12


def test_core_warehouse_summary_changes_only_local_core_component():
    summary = СводкаСкладаЯдра(доступно=3, зарезервировано=2, использовано=1, ручная_проверка=0)
    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        сводка_склада_ядра=summary,
    )
    states = {item.имя: item.состояние for item in snapshot.компоненты}

    assert snapshot.сводка_склада_ядра == summary
    assert states["Общее торговое ядро"] is Состояние.ОК
    assert states["склад"] is Состояние.НЕИЗВЕСТНО


def test_core_warehouse_read_error_is_generic_and_fail_closed():
    snapshot = собрать_снимок_магазина(
        funpay_online=False,
        steam_session_valid=False,
        ошибка_склада_ядра=True,
    )
    component = next(item for item in snapshot.компоненты if item.имя == "Общее торговое ядро")

    assert component.состояние is Состояние.ОШИБКА
    assert component.ошибка == "Локальная база торгового ядра недоступна или повреждена."


@pytest.mark.parametrize("value", [-1, True, 1.5])
def test_core_warehouse_summary_rejects_invalid_counts(value):
    with pytest.raises(ValueError):
        СводкаСкладаЯдра(доступно=value, зарезервировано=0, использовано=0, ручная_проверка=0)
