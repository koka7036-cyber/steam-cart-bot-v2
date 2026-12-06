"""Изолированные синтетические данные для демонстрации Web Dashboard."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from dashboard_logs import synthetic_demo_logs
from product_model import Product
from services.sqlite_trading_read_model import (
    СводкаСкладаЯдра,
    ОстаткиТовараЯдра,
    ЗаписьИсторииСклада,
    ЗаписьИсторииЗаказа,
    ЗаписьСнимкаЗаказа,
)
from services.trading_core import СостояниеЗаказа
from system_status import КомпонентСостояния, Состояние, СводкаОчереди, собрать_снимок
from web_dashboard import создать_сервер


_ДЕМО_ТОКЕН = "demo-token-local-only-do-not-use-in-store-0001"


def создать_демо_сервер(*, порт: int = 0):
    """Создать loopback сервер с фиктивными записями без чтения runtime-файлов."""
    продукт = Product(
        product_id="DEMO-CARD-001", category="Steam", name="ДЕМО: набор карточек",
        source="Демонстрационный поставщик", source_product_id="DEMO-SUP-001",
        purchase_price=Decimal("70.00"), sale_price=Decimal("100.00"),
        currency="RUB", quantity=12, delivery_method="Демонстрация",
        risk_level="низкий", funpay_lot_id="900001", funpay_sets_per_item=1,
        playerok_item_id="demo-item-001", playerok_sets_per_item=1,
    )
    orders = (
        ЗаписьСнимкаЗаказа("FunPay (демо)", "DEMO-FP-1001", продукт.product_id, 1,
                            СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value, 1,
                            причина="Получатель Steam не подтверждён"),
        ЗаписьСнимкаЗаказа("Playerok (демо)", "DEMO-PO-2001", продукт.product_id, 1,
                            СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value, 1),
    )
    snapshot = собрать_снимок(
        [
            КомпонентСостояния("Демо режим", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                              подробности="Все данные синтетические; внешние подключения отключены."),
            КомпонентСостояния("FunPay (демо)", Состояние.ОК, задержка_мс=42),
            КомпонентСостояния("Playerok (демо)", Состояние.ОК, задержка_мс=58),
            КомпонентСостояния("Steam / ASF (демо)", Состояние.НЕИЗВЕСТНО,
                              подробности="Внешняя служба не запускалась."),
        ],
        очередь=2,
        ошибки=0,
        сводка_очереди=СводкаОчереди(готово=1, отложено=0, обрабатывается=0,
                                    ручная_проверка=1, завершено=3),
        доступные_сеты=12,
        записи_заказов_funpay=1,
        сводка_склада_ядра=СводкаСкладаЯдра(
            доступно=8, зарезервировано=2, использовано=1, ручная_проверка=1,
        ),
    )
    финансовые_записи = ({
        "confirmed": True, "revenue": "100.00", "cost": "70.00",
        "commission": "5.00", "currency": "RUB", "supplier": "ДЕМО",
        "product": "ДЕМО: набор карточек", "platform": "FunPay (демо)",
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    },)
    return создать_сервер(
        lambda: snapshot,
        _ДЕМО_ТОКЕН,
        поставщик_заказов=lambda limit, _platform, _state: orders[:limit],
        поставщик_сводки_заказов=lambda: {
            "в_работе": sum(order.состояние in {
                СостояниеЗаказа.ОПЛАЧЕН.value,
                СостояниеЗаказа.В_ОБРАБОТКЕ.value,
                СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value,
                СостояниеЗаказа.ВЫДАЁТСЯ.value,
            } for order in orders),
            "ручная_проверка": sum(order.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value for order in orders),
            "выдача_не_подтверждена": sum(order.состояние == СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value for order in orders),
        },
        поставщик_истории_заказа=lambda _platform, order_id, _limit: (
            (ЗаписьИсторииЗаказа("2026-12-05T00:00:00Z", "Результат выдачи не подтверждён"),)
            if order_id == "DEMO-FP-1001" else ()
        ),
        поставщик_каталога=lambda: (продукт,),
        поставщик_остатков_склада=lambda limit: (
            ОстаткиТовараЯдра(продукт.product_id, 8, 2, 1, 1),
        )[:limit],
        поставщик_истории_склада=lambda limit: (
            ЗаписьИсторииСклада(
                "2026-12-06T00:00:00Z", "Поступление на склад", продукт.product_id, 3,
            ),
        )[:limit],
        поставщик_финансовых_записей=lambda: финансовые_записи,
        поставщик_сравнения=lambda: "ДЕМО: поставщик А — 70 RUB; закупка отключена.",
        поставщик_журналов=synthetic_demo_logs,
        поставщик_аккаунтов_steam=lambda: {
            "active": "demo-primary",
            "accounts": {
                "demo-primary": {
                    "display_name": "ДЕМО: Основной профиль",
                    "steam_id": "DEMO-STEAM-001",
                    "asf_bot": "DemoPrimary",
                },
                "demo-secondary": {
                    "display_name": "ДЕМО: Резервный профиль",
                    "steam_id": "DEMO-STEAM-002",
                    "asf_bot": "DemoSecondary",
                },
            },
        },
        поставщик_инвентаря_steam=lambda profile: {
            "профиль": profile,
            "отображаемое_имя": "ДЕМО: Основной профиль" if profile == "demo-primary" else "ДЕМО: Резервный профиль",
            "steam_id_из_конфигурации": "76561198000000001" if profile == "demo-primary" else "76561198000000002",
            "профиль_asf": "DemoPrimary" if profile == "demo-primary" else "DemoSecondary",
            "связь_steamid64": "не подтверждена",
            "количество_карточек": 2,
            "полные_наборы": None,
            "доступность_наборов": "не подтверждена",
            "список_обрезан": False,
            "карточки": [{"игра": "ДЕМО: Test Game", "карточка": "ДЕМО: Trading Card", "количество": 2}],
        },
        поставщик_статуса_asf=lambda profile: (
            True,
            "ДЕМО: " + ("DemoPrimary" if profile == "demo-primary" else "DemoSecondary") + " работает (синтетический ответ).",
        ),
        поставщик_проверки_steamid_asf=lambda _profile: {
            "состояние": "демо", "подключено": False, "совпадает": None,
        },
        автозагрузка_демо=True,
        режим_панели="demo",
        адрес="127.0.0.1",
        порт=порт,
    )
