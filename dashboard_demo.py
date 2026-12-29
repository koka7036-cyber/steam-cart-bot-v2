"""Изолированные синтетические данные для демонстрации Web Dashboard."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import count
import json
from threading import RLock
from pathlib import Path
import secrets

from dashboard_logs import synthetic_demo_logs
from services.financial_delivery_reconciliation import reconcile_financial_deliveries
from buyer_consultant import BuyerKnowledge
from services.buyer_faq_staging import BuyerFaqStaging
from services.digital_binding_editor import DemoDigitalBindingEditor
from services.catalog_activity_editor import DemoCatalogActivityEditor
from services.catalog_product_editor import DemoCatalogProductEditor
from services.catalog_buyer_details_editor import DemoCatalogBuyerDetailsEditor
from services.digital_review_staging import DigitalReviewStaging
from services.digital_order_demo import демонстрационная_проверка_цифровых_заказов
from listing_snapshots import ListingSnapshot, parse_listing_snapshots
from pricing_dashboard import build_pricing_dashboard_snapshot
from platform_pricing_preview import build_platform_pricing_preview, select_pricing_products
from market_history import ЗаписьИсторииРынка
from market_model import РыночноеПредложение, собрать_снимок_рынка
from product_model import Product
from services.asf_lifecycle import AsfControlRegistry, AsfControlSession, AsfLifecycle, AsfSnapshot, ProcessIdentity
from services.asf_command_center import AsfCommandCenter
from services.supplier_catalog_staging import DemoSupplierCatalogStaging
from services.pricing_rules import DemoPricingRuleStore
from services.pricing_schedule import PricingScheduleStore
from services.pricing_proposal_history import DemoPricingProposalHistory
from services.listing_rules import DemoListingRuleStore
from services.listing_backup_panel import DemoListingBackupPanel
from services.store_restore_panel import DemoStoreRestorePanel
from local_system_status import компонент_проверки_восстановления
from supplier_model import ТоварПоставщика, СтупеньОптовойЦены
from supplier_preview import supplier_comparison_report
from services.supplier_catalog_report import catalog_supplier_report
from services.supplier_mapping_store import SupplierMappingStore
from services.funpay_reviewed_bindings import FunPayReviewedBindings
from services.playerok_reviewed_quantities import PlayerokReviewedQuantities
from services.playerok_listing_quantities import PlayerokListingQuantities
from services.funpay_attestation_review import проверить_аттестацию_funpay
from services.steam_funpay_history import ЗаписьЖурналаFunPay, СнимокЖурналаFunPay
from services.steam_profile_import import метки_для_демо, предпросмотр_импорта_steam
from services.sqlite_trading_read_model import (
    СводкаСкладаЯдра,
    ОстаткиТовараЯдра,
    ЗаписьИсторииСклада,
    ЗаписьДействияЯдра,
    ЗаписьИсторииПрофиляSteam,
    ЗаписьИсторииЗаказа,
    ЗаписьСнимкаЗаказа,
)
from services.trading_core import (
    СостояниеЗаказа, СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ, ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ,
)
from system_status import КомпонентСостояния, Состояние, СводкаОчереди, собрать_снимок
from web_dashboard import создать_сервер


_ДЕМО_ТОКЕН = "demo-token-local-only-do-not-use-in-store-0001"
_ДЕМО_МАНИФЕСТЫ = (
    {
        "название": "ДЕМО: пример модуля",
        "версия": "1.0.0",
        "автор_источник": "Синтетические данные Steam Cart Manager",
        "контрольная_сумма": "0" * 64,
        "совместимая_версия_проекта": ">=3.0",
        "права": [],
        "зависимости": [],
    },
)


class _DemoAsfHost:
    def __init__(self):
        self._ids = count(1)
        self._process = None

    def inspect(self):
        return AsfSnapshot("demo-asf", self._process)

    def start(self, binary_id):
        self._process = ProcessIdentity(pid=next(self._ids), created_at=0)

    def stop(self, expected):
        self._process = None


@contextmanager
def _demo_maintenance():
    yield True


def demo_asf_rollback_rehearsal(reference, backup, name, version):
    """Восстановить проверенный комплект в памяти без файлов проекта."""
    import hashlib
    import io
    import zipfile
    from services.asf_plugin_bundle_review import compare_plugin_backup, _manifest

    comparison = compare_plugin_backup(reference, backup, name, version)
    if not comparison["совпадает"]:
        raise ValueError("Резервный комплект не совпадает с релизом")
    manifest, _ = _manifest(backup)
    with zipfile.ZipFile(io.BytesIO(backup)) as archive:
        restored = {path: archive.read(path) for path in manifest}
    if any(hashlib.sha256(data).digest() != manifest[path][1] for path, data in restored.items()):
        raise ValueError("Контрольная сумма восстановленного файла не совпадает")
    return {"название": comparison["название"], "версия": version, "файлов_восстановлено": len(restored),
            "байт_восстановлено": sum(map(len, restored.values())), "sha256_подтверждены": True,
            "разрешено_исполнение": False, "режим": "демо в памяти"}


def demo_supplier_sources():
    return {
        "Учебный поставщик А": ("70", 8, "2", "0.98", "0.03"),
        "Учебный поставщик Б": ("65", 2, "6", "0.90", "0.10"),
    }


def demo_supplier_mappings():
    return [
        dict(product_id="demo-product", catalog_source=name, external_id="demo-item", sale_price="100",
             sale_currency="RUB", sale_fee_rate="0.10", supplier_fee_rate="0.05",
             lead_hours=hours, success=success, returns="0.02", risk=risk)
        for name, (_, _, hours, success, risk) in demo_supplier_sources().items()
    ]


def demo_catalog_supplier_report(quantity=None, mappings=None, gengine=None, littlefox=None):
    """Каталоги в памяти для демонстрации, без сетевых обращений."""
    sources = demo_supplier_sources()
    candidates = demo_supplier_mappings() if mappings is None else mappings
    def read(name):
        if gengine is not None and name in gengine.names():
            return gengine.read(name)
        if littlefox is not None and name in littlefox.names():
            return littlefox.read(name)
        price, stock, *_ = sources[name]
        return (ТоварПоставщика(name, "demo-item", "Учебный товар", Decimal(price), "RUB", stock),)
    return catalog_supplier_report(candidates, read, quantity)


def создать_демо_сервер(*, порт: int = 0):
    """Создать loopback сервер с фиктивными записями без чтения runtime-файлов."""
    from services.gengine_snapshot_library import DemoGEngineSnapshotLibrary
    from services.gengine_sources import GEngineSources
    from services.littlefox_snapshots import DemoLittleFoxSnapshotLibrary, LittleFoxSources
    gengine_sources = GEngineSources(DemoGEngineSnapshotLibrary())
    littlefox_sources = LittleFoxSources(DemoLittleFoxSnapshotLibrary())
    mapping_store = SupplierMappingStore(sources=lambda: tuple(demo_supplier_sources()) + tuple(gengine_sources.names()) + tuple(littlefox_sources.names()),
                                         initial=demo_supplier_mappings)
    demo_accounts = {"accounts": {
        "demo-primary": {"группа": "ДЕМО: Основные", "asf_bot": "DemoPrimary"},
        "demo-secondary": {"группа": "ДЕМО: Резервные", "asf_bot": "DemoSecondary"},
    }}
    def reconcile_demo_inventory(profile, binding):
        if profile not in demo_accounts["accounts"] or binding is not None:
            raise ValueError("Демонстрационный профиль не найден")
        primary = profile == "demo-primary"
        return {
            "карт_в_снимке": 2, "в_резерве": 2 if primary else 0, "на_проверке": 0 if primary else 1,
            "не_найдено_в_резерве": 0, "не_найдено_на_проверке": 0 if primary else 1,
        }

    def demo_funpay_history(profile, binding):
        if profile not in demo_accounts["accounts"] or binding is not None:
            raise ValueError("Демонстрационный профиль не найден")
        # Отдельный снимок старого журнала. Совпадение не добавляет попытку в торговое ядро.
        primary = profile == "demo-primary"
        rows = (ЗаписьЖурналаFunPay(1796557140, "Завершено", 1, "Есть в ядре",
                                     отметка="Ручная сверка", проверено=1796557320),) if primary else (
            ЗаписьЖурналаFunPay(1796558520, "Исход неизвестен", 1, "Нужна проверка",
                                ("Получатель не подтверждён", "Ядро ожидает сверки"),
                                "Отмечено принятие", 1796558820),
            ЗаписьЖурналаFunPay(1796551860, "Ожидает подтверждения", 5, "Нет совпадения",
                                ("Нет подтверждения ASF", "Условия оплаты расходятся"), "До этой попытки"),
            ЗаписьЖурналаFunPay(1796473200, "Завершено", 3, "Нет совпадения"),
            ЗаписьЖурналаFunPay(None, "Отменено", 2, "Нет совпадения"),
        )
        return СнимокЖурналаFunPay("готов", 1796569200, "доступно", not primary, rows)

    def demo_profile_history(profile, binding, limit, before, review, attempts):
        if profile not in demo_accounts["accounts"] or binding is not None:
            raise ValueError("Демонстрационный профиль не найден")
        if profile == "demo-primary":
            events = (
                ("12:05", "Товар зарезервирован", 2, "В резерве"),
                ("11:42", "Выдача подтверждена после сверки", 1, "Выдано"),
                ("11:40", "Результат выдачи не подтверждён", 1, "Выдано"),
                ("11:39", "Началась выдача", 1, "Выдано"),
                ("11:38", "Товар зарезервирован", 1, "Выдано"),
            )
        else:
            # Двадцать пять закрытых резервов отделяют спорную выдачу от первой страницы.
            recent = tuple(
                (f"{14 - i // 30:02d}:{59 - (i % 30) * 2:02d}",
                 "Товар зарезервирован" if i % 2 else "Резерв освобождён", i // 2 % 5 + 1, "Резерв снят")
                for i in range(50)
            )
            events = recent + (
                ("12:07", "Неопределённая выдача обнаружена при восстановлении", 1, "Нет подтверждения"),
                ("12:02", "Началась выдача", 1, "Нет подтверждения"),
                ("12:01", "Товар зарезервирован", 1, "Нет подтверждения"),
                ("11:15", "Резерв освобождён", 2, "Резерв снят"),
                ("11:12", "Товар зарезервирован", 2, "Резерв снят"),
            )
        link = "Есть привязка" if profile == "demo-primary" else "Нет привязки"
        return tuple(
            ЗаписьИсторииПрофиляSteam(f"2026-12-06T{stamp}:00Z", action, count, state,
                                     позиция=len(events) - i, обмен=link if attempts else None)
            for i, (stamp, action, count, state) in enumerate(events)
            if (before is None or len(events) - i < before)
            and (not attempts or action == "Началась выдача")
            and (not review or state in ("На проверке", "Нет подтверждения"))
        )[:limit]

    def preview_demo_move(profile, binding, recipient):
        if (profile not in demo_accounts["accounts"] or binding["asf_bot"] == recipient["asf_bot"]
                or recipient["asf_bot"] not in {item["asf_bot"] for item in demo_accounts["accounts"].values()}
                or binding["asf_bot"] != demo_accounts["accounts"][profile]["asf_bot"]):
            raise ValueError("Нужны два демонстрационных профиля")
        primary = profile == "demo-primary"
        return {
            "всего": 2, "кандидаты": 0 if primary else 1, "резерв": 2 if primary else 0,
            "проверка": 0, "ограничение": 0, "нет_метки": 0 if primary else 1,
            "не_учтены": 0, "исключены": 0,
        }

    command_center = AsfCommandCenter(
        lambda: demo_accounts,
        {
            "status": lambda profile, _binding: (True, f"ДЕМО: {profile}"),
            "farming_queue": lambda _profile, _binding: {"подключено": True, "игр_в_очереди": 3,
                                                            "app_ids": [10, 20, 30], "неполная": False},
            "farming": lambda _profile, _binding: {"подключено": False, "состояние_фарма": "демо", "игр_сейчас": 1, "игр_в_очереди": 2},
            "inventory": lambda _profile, _binding: {"количество_карточек": 2, "список_обрезан": False},
            "instance": lambda _profile, _binding: {"состояние": "демо", "версия": "7.0.1.0"},
            "plugins": lambda _profile, _binding: [{"название": "DemoPlugin", "версия": "1.0"}],
            "freepackages": lambda _profile, _binding: (True, "FreePackages 1.7.2.4"),
            "freepackages_queue": lambda _profile, binding: (
                True,
                f"<{binding['asf_bot']}> Бесплатных пакетов в очереди: 2. Активаций использовано: 1/25.",
            ),
        },
        ":memory:",
    )
    продукт = Product(
        product_id="DEMO-CARD-001", category="Steam", name="ДЕМО: набор карточек",
        source="Демонстрационный поставщик", source_product_id="DEMO-SUP-001",
        purchase_price=Decimal("70.00"), sale_price=Decimal("100.00"),
        currency="RUB", quantity=12, delivery_method="Демонстрация",
        risk_level="низкий", funpay_lot_id="900001", funpay_sets_per_item=1,
        playerok_item_id="demo-item-001", playerok_sets_per_item=1,
        catalog_active=True,
    )
    каталог = (
        продукт,
        Product("DEMO-GIFT-002", "Подарочные карты", "ДЕМО: электронный сертификат",
                "ДЕМО", "gift", 420, 500, "RUB", 7, "Цифровой код", "низкий", catalog_active=False),
        Product("DEMO-KEY-003", "Игры", "ДЕМО: ключ для игры",
                "ДЕМО", "key", 1100, 1490, "RUB", 0, "Цифровой ключ", "низкий", catalog_active=True),
        Product("DEMO-KEY-004", "Игры", "ДЕМО: дополнение к игре",
                "ДЕМО", "addon", 140, 229, "RUB", 8, "key", "низкий",
                funpay_lot_id="900004", funpay_units_per_item=3,
                playerok_item_id="demo-item-004", playerok_units_per_item=3, catalog_active=True),
        Product("DEMO-SUB-005", "Подписки", "ДЕМО: подписка на месяц",
                "ДЕМО", "monthly", 280, 399, "RUB", 2, "Вручную", "низкий"),
    )
    binding_editor = DemoDigitalBindingEditor(каталог)
    digital_review = демонстрационная_проверка_цифровых_заказов(binding_editor.products)
    orders = (
        ЗаписьСнимкаЗаказа("FunPay (демо)", "DEMO1001", продукт.product_id, 1,
                            СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value, 1,
                            обновлено=int(datetime.now(timezone.utc).timestamp()),
                            причина="Получатель Steam не подтверждён",
                            проверка_получателя="unverified"),
        ЗаписьСнимкаЗаказа("Playerok (демо)", "DEMO-PO-2001", продукт.product_id, 1,
                            СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value, 1),
        ЗаписьСнимкаЗаказа("Playerok (демо)", "DEMO-READY-3001", "DEMO-KEY-004", 1,
                            СостояниеЗаказа.РЕЗЕРВ_СОЗДАН.value, 1),
    )
    restore_panel = DemoStoreRestorePanel()
    snapshot = собрать_снимок(
        [
            КомпонентСостояния("Демо режим", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                              подробности="Все данные синтетические; внешние подключения отключены."),
            КомпонентСостояния("FunPay (демо)", Состояние.ОК, задержка_мс=42),
            КомпонентСостояния("Сверка очереди FunPay", Состояние.ОК,
                              подробности="Демо: фоновая сверка выключена, выдача не подключена."),
            КомпонентСостояния("Playerok (демо)", Состояние.ОК, задержка_мс=58),
            КомпонентСостояния("Steam / ASF (демо)", Состояние.НЕИЗВЕСТНО,
                              подробности="Внешняя служба не запускалась."),
            КомпонентСостояния("API поставщиков (демо)", Состояние.НЕИЗВЕСТНО,
                              подробности="Внешние подключения выключены."),
            КомпонентСостояния("Резервная копия", Состояние.НЕИЗВЕСТНО,
                              подробности="Демо: последний архив не проверялся."),
            КомпонентСостояния("Восстановление обновления", Состояние.НЕИЗВЕСТНО,
                              подробности="Демо: маркер восстановления не проверялся."),
        ],
        очередь=2,
        ошибки=0,
        сводка_очереди=СводкаОчереди(готово=1, отложено=0, обрабатывается=0,
                                    ручная_проверка=1, завершено=3, аренда_истекла=0, аренда_неизвестна=0),
        сводка_очереди_funpay=СводкаОчереди(готово=2, отложено=1, обрабатывается=2,
                                           ручная_проверка=0, завершено=4, аренда_истекла=1, аренда_неизвестна=1),
        доступные_сеты=12,
        записи_заказов_funpay=1,
        сводка_склада_ядра=СводкаСкладаЯдра(
            доступно=20, зарезервировано=2, использовано=1, ручная_проверка=1,
        ),
    )
    сегодняшняя_дата = datetime.now(timezone.utc).date()
    ежедневные_итоги = (
        ("10.00", "7.00", "0.50"), ("12.00", "8.00", "0.60"),
        ("14.00", "10.00", "0.70"), ("16.00", "11.00", "0.80"),
        ("18.00", "12.00", "0.90"), ("15.00", "10.00", "0.75"),
        ("15.00", "12.00", "0.75"),
    )
    финансовые_записи = tuple(
        {
            "confirmed": True, "revenue": выручка, "cost": себестоимость,
            "commission": комиссия, "currency": "RUB", "supplier": "ДЕМО",
            "product": "ДЕМО: набор карточек", "platform": "FunPay (демо)", "order_id": f"DEMO-FINANCE-{смещение}",
            "category": "ДЕМО: цифровые товары",
            "refunds": "1.00" if смещение == 0 else "0",
            "expenses": "0.50" if смещение == 0 else "0",
            "occurred_at": datetime(
                (сегодняшняя_дата - timedelta(days=6 - смещение)).year,
                (сегодняшняя_дата - timedelta(days=6 - смещение)).month,
                (сегодняшняя_дата - timedelta(days=6 - смещение)).day,
                0, tzinfo=timezone.utc,
            ).isoformat(),
        }
        for смещение, (выручка, себестоимость, комиссия) in enumerate(ежедневные_итоги)
    )

    def demo_funpay_chat_index():
        return {"источник": "локальный_журнал", "чаты": [{
            "чат_id": "123456789", "заказы": ["DEMO1234"], "число_заказов": 1,
            "изменено": None,
        }]}

    def demo_funpay_chat(chat_id: str):
        if chat_id != "123456789":
            raise ValueError("В демо доступен только синтетический чат")
        return {"чат_id": chat_id, "сообщения": [
            {"сообщение_id": "1", "отправитель": "ДЕМО: Покупатель",
             "текст": "Здравствуйте, подскажите по товару.", "дата": ""},
            {"сообщение_id": "2", "отправитель": "ДЕМО: Магазин",
             "текст": "Это синтетический пример.", "дата": ""},
            {"сообщение_id": "3", "отправитель": "ДЕМО: Покупатель",
             "текст": "Как получить товар?", "дата": ""},
        ]}

    def demo_playerok_inbox(view: str, chat_id: str | None = None):
        if view == "чаты" and chat_id is None:
            return {"чаты": [{
                "чат_id": "DEMO-CHAT-001",
                "заголовок": "ДЕМО: Покупатель",
                "предпросмотр": "Как получить товар?",
                "непрочитано": 1,
                "дата": "2026-12-08 10:15",
            }]}
        if view == "сообщения" and chat_id == "DEMO-CHAT-001":
            return {"сообщения": [
                {
                    "сообщение_id": "DEMO-MESSAGE-001",
                    "отправитель": "ДЕМО: Покупатель",
                    "текст": "Как получить товар?",
                    "дата": "2026-12-08 10:14",
                },
                {
                    "сообщение_id": "DEMO-MESSAGE-002",
                    "отправитель": "ДЕМО: Магазин",
                    "текст": "Это синтетический пример; ответ не отправлялся.",
                    "дата": "2026-12-08 10:15",
                },
            ]}
        raise ValueError("В демо доступен только синтетический диалог")

    def план_выдачи_демо(platform: str, order_id: str):
        from services.delivery_plan import составить_план_выдачи
        from services.trading_core import Заказ, Резерв, СнимокЗаказа

        if (platform, order_id) != ("Playerok (демо)", "DEMO-READY-3001"):
            return None
        order = Заказ(platform, order_id, "DEMO-KEY-004", 1,
                      СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, "demo-order-key")
        snapshot = СнимокЗаказа(replace(order, состояние=СостояниеЗаказа.ОПЛАЧЕН), 1)
        reserve = Резерв("demo-reserve", f"{platform}:{order_id}", order.товар_id, ("demo-unit",))
        product = next(p for p in binding_editor.products() if p.product_id == order.товар_id)
        plan = составить_план_выдачи(product, order, reserve, snapshot)
        return {"способ": plan.способ.value, "требует_оператора": plan.требует_оператора,
                "ревизия_снимка": plan.ревизия_снимка, "количество": plan.количество,
                "единиц_на_товар": plan.единиц_на_товар}

    def получить_заказы_демо(limit: int, platform: str | None, state: str | None, order_id: str | None = None):
        def platform_id(value: str) -> str:
            return value.strip().removesuffix(" (демо)").casefold()

        filtered = tuple(
            order for order in orders
            if (platform is None or platform_id(order.площадка) == platform_id(platform))
            and (state is None or order.состояние == state
                 or (state == ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ and order.состояние in СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ))
            and (order_id is None or order.заказ_id == order_id)
        )
        return filtered[:limit]

    def сравнение_цен_демо(limit, mode, margin, fees, supplier, change, product_id=None):
        products = select_pricing_products(binding_editor.products(), product_id)
        records = tuple(
            ЗаписьИсторииРынка(
                datetime(2026, 12, 25, 12, tzinfo=timezone.utc).timestamp(),
                собрать_снимок_рынка(product.product_id, (
                    РыночноеПредложение("FunPay", "demo-funpay", product.product_id,
                                        product.sale_price * Decimal("0.95"), product.currency),
                    РыночноеПредложение("Playerok", "demo-playerok", product.product_id,
                                        product.sale_price * Decimal("1.05"), product.currency),
                )),
            ) for product in products
        )
        return build_platform_pricing_preview(
            products, "unused", mode=mode, margin=margin, sale_fees=fees, supplier_fee=supplier,
            max_change_percent=change, limit=limit, history_records=records, rules=pricing_rules.list(),
        )

    def предпросмотр_цен_демо(limit, mode, margin, sale_fee, supplier_fee, max_change):
        history_path = (
            Path(__file__).parent / "var" / "dashboard-demo"
            / f"market-{secrets.token_hex(16)}.json"
        )
        return build_pricing_dashboard_snapshot(
            binding_editor.products(),
            history_path,
            mode=mode,
            margin=margin,
            sale_fee=sale_fee,
            supplier_fee=supplier_fee,
            max_change_percent=max_change,
            limit=limit,
        )

    asf_process_controls = AsfControlRegistry((
        (
            "demo-primary",
            "ДЕМО: Основной экземпляр",
            AsfControlSession(AsfLifecycle(_DemoAsfHost(), _demo_maintenance), "ДЕМО: Основной экземпляр"),
        ),
        (
            "demo-reserve",
            "ДЕМО: Резервный экземпляр",
            AsfControlSession(AsfLifecycle(_DemoAsfHost(), _demo_maintenance), "ДЕМО: Резервный экземпляр"),
        ),
    ))
    def кандидат_funpay(номер):
        if номер != "DEMO1001":
            return {"статус": "не_подтверждено", "причина": "ledger_missing"}
        return {"статус": "кандидат", "товар_id": продукт.product_id, "наборов": 1}

    def исходные_профили():
        return {
            "active": "demo-primary",
            "accounts": {
                "demo-primary": {
                    "display_name": "ДЕМО: Основной профиль",
                    "steam_id": "DEMO-STEAM-001",
                    "asf_bot": "DemoPrimary",
                    "asf_ipc_scope": "demo",
                    "группа": "ДЕМО: Основные",
                    "роль": "ДЕМО: Фарм",
                },
                "demo-secondary": {
                    "display_name": "ДЕМО: Резервный профиль",
                    "steam_id": "DEMO-STEAM-002",
                    "asf_bot": "DemoSecondary",
                    "asf_ipc_scope": "demo",
                    "группа": "ДЕМО: Резервные",
                    "роль": "ДЕМО: Запас",
                },
            },
        }

    # Эта пара существует только в памяти текущего сервера и не участвует в работе ASF.
    пробные = {
        "demo-storage": {"display_name": "ДЕМО: Хранилище", "steam_id": "DEMO-STEAM-003", "asf_bot": "DemoStorage"},
        "demo-showcase": {"display_name": "ДЕМО: Витрина", "steam_id": "DEMO-STEAM-004", "asf_bot": "DemoShowcase"},
    }
    блокировка = RLock()
    версия = secrets.token_hex(16)
    добавлены = False
    пробные_метки = {}

    def профили_демо():
        with блокировка:
            profiles = исходные_профили()
            if добавлены:
                profiles["версия_импорта"] = версия
                for name, row in пробные.items():
                    profiles["accounts"][name] = {
                        **row, "asf_ipc_scope": "not-configured",
                        **пробные_метки.get(name, {"группа": "ДЕМО: Пробный импорт"}),
                    }
            return profiles

    def профили_для_сравнения():
        profiles = профили_демо()
        return {
            "active": profiles["active"],
            "accounts": {
                key: {field: account[field] for field in ("steam_id", "asf_bot", "display_name")}
                for key, account in profiles["accounts"].items()
            },
        }

    def пробный_импорт(request):
        nonlocal версия, добавлены
        действие = request["действие"]
        профиль = request.get("профиль")
        if действие in {"изменить_метки", "сбросить_метки"} and (
            not isinstance(профиль, str) or профиль not in пробные
        ):
            raise ValueError("Можно менять только пробные профили")
        with блокировка:
            if действие != "сравнить" and (request["версия"] != версия or (действие == "добавить") == добавлены):
                return None
            if not добавлены:
                packet = json.dumps({"accounts": пробные}).encode()
                rows = предпросмотр_импорта_steam(packet, профили_для_сравнения(), демо=True)
                if len(rows) != len(пробные) or any(rows):
                    return None
            if действие == "изменить_метки":
                метки = метки_для_демо(request["группа"], request["роль"])
                версия = secrets.token_hex(16)
                пробные_метки[профиль] = метки
            elif действие == "сбросить_метки":
                версия = secrets.token_hex(16)
                пробные_метки.pop(профиль, None)
            elif действие in {"отменить", "добавить"}:
                версия = secrets.token_hex(16)
                пробные_метки.clear()
                добавлены = действие == "добавить"
            return {
                "состояние": "добавлено" if добавлены else "готово",
                "версия": версия,
                "профили": [row["display_name"] for row in пробные.values()],
            }

    def с_данными_демо(provider):
        def read(profile):
            if profile not in demo_accounts["accounts"]:
                raise ValueError("Нет демонстрационного снимка этого профиля")
            return provider(profile)
        return read

    # Отдельная SQLite в памяти и синтетический ключ. Рабочие файлы не открываются.
    from contextlib import contextmanager
    from services.manual_digital_stock import ManualStockDashboard, ManualStockImporter
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи

    demo_stock_store = SQLiteТорговоеХранилище(":memory:")
    # Только синтетические ID для проверки распределения цифровых лотов.
    demo_stock_store.добавить_единицы("DEMO-KEY-004", (f"demo-stock-key-{i:03d}" for i in range(1, 13)))
    from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
    from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
    from services.steam_set_product_rules import SteamSetProductRules
    from services.steam_stock_import_dashboard import сверить_импорт_склада_steam

    demo_owner = "76561198000000001"
    demo_rules = SteamSetProductRules({"version": 1, "products": {"DEMO-CARD-001": [["100", "0"]]}},
                                      ["DEMO-CARD-001"])
    def demo_stock_import(fingerprint=None):
        cards = tuple(SteamInventoryCard(f"steam-card:v1:{demo_owner}:{i}", str(i), "ДЕМО", f"Карта {i}",
                                         "100", "0", i != 3) for i in (1, 2, 3))
        batch = ПодтверждённыеСнимкиПрофилейSteam(("demo",), (SteamAccountInventorySnapshot(demo_owner, cards),),
                                               (demo_owner,), {demo_owner: "ДЕМО"})
        return сверить_импорт_склада_steam(batch, demo_rules, demo_stock_store, ({}, {}, [], {}),
                                          ожидаемый_отпечаток=fingerprint)

    def demo_listing_sets():
        from services.steam_listing_capacity import рассчитать_свободные_наборы_steam
        cards = tuple(SteamInventoryCard(f"steam-card:v1:{demo_owner}:{i}", str(i), "ДЕМО",
                                         f"Карта {i}", "100", "0", True) for i in range(1, 9))
        batch = ПодтверждённыеСнимкиПрофилейSteam(
            ("demo",), (SteamAccountInventorySnapshot(demo_owner, cards),), (demo_owner,), {demo_owner: "ДЕМО"},
        )
        return рассчитать_свободные_наборы_steam(batch, demo_rules, ({}, {}, [], {}), lambda units: set(units))

    from dataclasses import replace
    from copy import deepcopy
    from services.digital_marketplace_binding import ПодтверждённаяПокупка
    from services.funpay_verified_digital import РезультатПроверкиFunPay
    from services.funpay_steam_link_dashboard import (
        применить_связь_funpay_steam, подготовить_связь_funpay_steam,
    )
    link_store = SQLiteТорговоеХранилище(":memory:")
    link_store.добавить_единицы("DEMO-CARD-001", [f"steam-card:v1:{demo_owner}:900"])
    link_product = replace(продукт, delivery_method="steam_trade")
    link_lock = RLock()
    link_ledger = {"orders": {"fp-order-DEMOFP01": {
        "key": "fp-order-DEMOFP01", "funpay_order_number": "DEMOFP01", "status": "reserved",
        "quantity": 1, "sets_per_item": 1, "sets_total": 1,
        "reservation": {"steamid64": demo_owner, "asset_ids": ["900"]},
    }}}
    def demo_link_funpay(number, fingerprint=None):
        nonlocal link_ledger
        if number != "DEMOFP01":
            raise ValueError("Нет такого демонстрационного заказа.")
        card = SteamInventoryCard(f"steam-card:v1:{demo_owner}:900", "900", "ДЕМО", "Карта", "100", "0", True)
        batch = ПодтверждённыеСнимкиПрофилейSteam(("demo",), (SteamAccountInventorySnapshot(demo_owner, (card,)),),
                                               (demo_owner,), {demo_owner: "ДЕМО"})
        inputs = dict(number=number, proof=РезультатПроверкиFunPay(
            ПодтверждённаяПокупка("FunPay", number, "900001", 1, True), None),
            catalog=(link_product,), rules=demo_rules, snapshots=batch, store=link_store, legacy=({}, (), {}))
        def save(data):
            nonlocal link_ledger
            link_ledger = deepcopy(data)
        with link_lock:
            if fingerprint is None:
                return подготовить_связь_funpay_steam(ledger=link_ledger, **inputs)[0]
            return применить_связь_funpay_steam(
                ожидаемый_отпечаток=fingerprint, load_ledger=lambda: deepcopy(link_ledger),
                save_ledger=save, ledger_lock=link_lock, **inputs,
            )

    demo_playerok_store = SQLiteТорговоеХранилище(":memory:")
    demo_playerok_store.добавить_единицы("DEMO-CARD-001", [f"steam-card:v1:{demo_owner}:900"])

    def demo_preview_playerok_steam(number, fingerprint=None):
        from services.playerok_event_adapter import нормализовать_playerok_событие
        from services.playerok_steam_reservation import спланировать_резерв_steam_playerok
        from services.playerok_steam_preview import отпечаток_плана_playerok, PlayerokSteamPreviewConflict
        from services.playerok_inbox_consumer import PlayerokInboxConsumer
        from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok

        if number != "DEMO-STEAM-01":
            raise ValueError("Нет такого демонстрационного заказа.")
        record = {"deal_id": number, "item_id": "demo-steam-item", "platform_status": "paid",
                  "fulfillment_status": "needs_review", "sets": None}
        event = нормализовать_playerok_событие({"deal_id": number, "item_id": "demo-steam-item",
                                               "event_type": "ITEM_PAID", "status": "paid", "sets": None})
        card = SteamInventoryCard(f"steam-card:v1:{demo_owner}:900", "900", "ДЕМО", "Карта", "100", "0", True)
        batch = ПодтверждённыеСнимкиПрофилейSteam(("demo",), (SteamAccountInventorySnapshot(demo_owner, (card,)),),
                                               (demo_owner,), {demo_owner: "ДЕМО"})
        product = replace(link_product, playerok_item_id="demo-steam-item", playerok_sets_per_item=1)
        quantity = ПодтверждённоеКоличествоPlayerok(number, "demo-steam-item", 1)
        with link_lock:
            demo_playerok_store.принять_событие(event)
            plan = спланировать_резерв_steam_playerok(
                record=record, event=event, quantity=quantity, catalog=(product,), rules=demo_rules,
                snapshots=batch, store=demo_playerok_store, legacy=({}, {}, (), {}),
            )
            existing = demo_playerok_store.получить_резерв_заказа("Playerok", number)
            snapshot = demo_playerok_store.получить_снимок_заказа("Playerok", number)
            digest = отпечаток_плана_playerok(plan, event, quantity, existing, snapshot)
            if fingerprint is not None:
                if fingerprint != digest:
                    raise PlayerokSteamPreviewConflict("План изменился")
                demo_playerok_store.подтвердить_локальный_steam_резерв_playerok(
                    plan.заказ, event, plan.единицы, PlayerokInboxConsumer._paid_reservation_id(plan.заказ),
                    ожидаемая_ревизия=snapshot.ревизия if snapshot else None,
                )
            return {"заказ": number, "товар": plan.заказ.товар_id, "наборов": plan.заказ.количество,
                    "карт": len(plan.единицы), "есть_резерв": existing is not None or fingerprint is not None,
                    "резерв_создан": fingerprint is not None and existing is None, "отпечаток": digest}
    from services.funpay_inbox_consumer import событие_возврата_funpay
    from services.playerok_event_adapter import нормализовать_playerok_событие
    from services.sqlite_task_queue import SQLiteОчередьЗадач
    for source, event in (
        ("FunPay", событие_возврата_funpay("DEMOREFUNDFP")),
        ("Playerok", нормализовать_playerok_событие({"deal_id": "DEMO-REFUND-PO", "item_id": "demo-item-001",
                                                    "event_type": "DEAL_ROLLED_BACK", "status": "rolled_back"})),
    ):
        queue = SQLiteОчередьЗадач(demo_stock_store, namespace=source)
        queue.поставить(event)
        queue.отправить_на_проверку(queue.забрать(1)[0], причина="refund_unconfirmed")

    def demo_refund_rows(source):
        with demo_stock_store._транзакция() as db:
            return tuple(dict(row) for row in db.execute(
                "SELECT receipt_id, order_id, event_type, attempt_count, state FROM marketplace_events WHERE source=?",
                (source,),
            ))

    def demo_review_events(source, before):
        base = {"номер": 1001, "заказ": "DEMO1001" if source == "FunPay" else "DEMO-READY-3001",
                "тип": "paid" if source == "FunPay" else "item_paid:paid",
                "попытки": 8 if source == "FunPay" else 2,
                "причина": "retry_exhausted" if source == "FunPay" else "identity_mismatch"}
        rows = [base] + [{"номер": r["receipt_id"], "заказ": r["order_id"], "тип": r["event_type"],
                          "попытки": r["attempt_count"], "причина": "refund_unconfirmed"}
                         for r in demo_refund_rows(source) if r["state"] == "manual_review"]
        rows.sort(key=lambda row: row["номер"], reverse=True)
        return {"события": [row for row in rows if before is None or row["номер"] < before], "до": None}
    demo_vault = ЗашифрованноеХранилищеВыдачи(
        demo_stock_store, keyring={"demo-v1": b"D" * 32}, текущий_ключ_id="demo-v1",
        проверить_доступ=lambda *_: False,
    )
    manual_stock_history = []
    class DemoImporter(ManualStockImporter):
        def apply(self, product_id, batch_id, keys, *, confirmed=False):
            if not isinstance(keys, tuple) or any(not isinstance(k, str) or not k.startswith("DEMO-") for k in keys):
                from services.manual_digital_stock import ManualStockError
                raise ManualStockError("В деморежиме разрешены только значения DEMO-.")
            result = super().apply(product_id, batch_id, keys, confirmed=confirmed)
            if result.created:
                manual_stock_history.insert(0, ЗаписьИсторииСклада(
                    datetime.now(timezone.utc).isoformat(), "Поступление на склад", product_id, result.quantity,
                ))
            return result

    @contextmanager
    def demo_importer():
        yield DemoImporter(demo_vault)

    def demo_guard():
        return binding_editor._mutex

    manual_stock = ManualStockDashboard(binding_editor.products, demo_guard, demo_importer)

    def demo_stock_summary(limit):
        with binding_editor._mutex:
            rows = [ОстаткиТовараЯдра(продукт.product_id, 8, 2, 1, 1)]
            for item in binding_editor.products():
                count = len(demo_stock_store.свободные_единицы(item.product_id))
                if count:
                    rows.append(ОстаткиТовараЯдра(item.product_id, count, 0, 0, 0))
            return tuple(rows[:limit])

    def demo_stock_history(limit):
        with binding_editor._mutex:
            return tuple((manual_stock_history + [
                ЗаписьИсторииСклада("2026-12-06T00:00:00Z", "Поступление на склад", продукт.product_id, 3)
            ])[:limit])
    def demo_core_activity(limit):
        with binding_editor._mutex:
            stock = [ЗаписьДействияЯдра(item.дата_время, item.действие, "Склад")
                     for item in demo_stock_history(50)]
            orders = [ЗаписьДействияЯдра("2026-12-05T00:00:00Z", "Заказ принят торговым ядром", "Заказы")]
            return tuple(sorted(stock + orders, key=lambda item: item.дата_время, reverse=True)[:limit])

    pricing_rules = DemoPricingRuleStore()
    def demo_queue_events(source, before, state):
        order_id = "DEMO1001" if source == "FunPay" else "DEMO-READY-3001"
        kind = "order_paid" if source == "FunPay" else "item_paid:paid"
        rows = [
            {"номер": 100 + index, "заказ": order_id, "тип": kind, "попытки": index - 1,
             "причина": "retry_exhausted" if status == "manual_review" else None,
             "состояние": status, "аренда": lease}
            for index, (status, lease) in enumerate((
                ("ready", None), ("delayed", None), ("processing", "active"), ("manual_review", None),
                ("processed", None), ("processing", "expired"), ("processing", "unknown_lease"),
            ), 1)
            if (state == "all" or state == status or state == lease) and (before is None or 100 + index < before)
        ]
        if state in ("all", "ready"):
            rows.extend({"номер": r["receipt_id"], "заказ": r["order_id"], "тип": r["event_type"],
                         "попытки": r["attempt_count"], "причина": None, "состояние": "ready", "аренда": None}
                        for r in demo_refund_rows(source) if r["state"] == "pending"
                        and (before is None or r["receipt_id"] < before))
        return {"события": sorted(rows, key=lambda row: row["номер"], reverse=True), "до": None}

    demo_attestations = FunPayReviewedBindings()
    def review_demo_attestation(number):
        if number != "DEMODIGITAL1":
            return None
        payload = {"status": "SUCCESS", "data": {number: {
            "order_uid": number, "seller": {"user_id": 42}, "status": "paid", "type_data": {"amount": 2}
        }}}
        return проверить_аттестацию_funpay(payload, number, 42, demo_attestations)

    demo_listing_captured_at = datetime.now(timezone.utc)
    server = создать_сервер(
        lambda: replace(snapshot, компоненты=snapshot.компоненты + (
            компонент_проверки_восстановления(restore_panel.status()),
        )),
        _ДЕМО_ТОКЕН,
        библиотека_gengine=gengine_sources.library,
        хранилище_источников_gengine=gengine_sources,
        библиотека_littlefox=littlefox_sources.library,
        хранилище_источников_littlefox=littlefox_sources,
        поставщик_заказов=получить_заказы_демо,
        поставщик_плана_выдачи=план_выдачи_демо,
        поставщик_сводки_заказов=lambda: {
            "всего": len(orders),
            "в_работе": sum(order.состояние in СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ for order in orders),
            "ручная_проверка": sum(order.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value for order in orders),
            "выдача_не_подтверждена": sum(order.состояние == СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value for order in orders),
        },
        поставщик_истории_заказа=lambda _platform, order_id, _limit: (
            (ЗаписьИсторииЗаказа("2026-12-05T00:00:00Z", "Результат выдачи не подтверждён"),)
            if order_id == "DEMO1001" else ()
        ),
        поставщик_каталога=binding_editor.products,
        поставщик_цифровой_проверки=digital_review.preview,
        хранилище_ручной_сверки=DigitalReviewStaging(read_record=digital_review.read_record, read_catalog=binding_editor.products,
            read_funpay=lambda number: {"оплата": number == "DEMODIGITAL1", "продаж": 2},
            read_playerok=lambda number: {"подтверждено": number == "DEMO-DIGITAL-2"},
            read_stock=lambda product_id: ОстаткиТовараЯдра(product_id, 8, 2, 1, 1)
            if product_id == "DEMO-KEY-004" else None),
        поставщик_сверки_funpay=lambda number: (
            {"оплата": True, "продаж": 2, "статус": "ДЕМО: оплата и число продаж подтверждены. Связь с лотом не подтверждена."}
            if number == "DEMODIGITAL1" else
            {"оплата": False, "продаж": None, "статус": "Заказ не найден в демонстрационном журнале."}
        ),
        поставщик_сверки_playerok=lambda deal_id: (
            {"статус": "ДЕМО: оплата и объявление подтверждены. Число продаж требует отдельной проверки.", "подтверждено": True}
            if deal_id == "DEMO-DIGITAL-2" else
            {"статус": "Заказ не найден в демонстрационном журнале.", "подтверждено": False}
        ),
        редактор_активности_каталога=DemoCatalogActivityEditor(binding_editor),
        редактор_товара_каталога=DemoCatalogProductEditor(binding_editor),
        редактор_сведений_товара=DemoCatalogBuyerDetailsEditor(binding_editor),
        редактор_цифровых_привязок=binding_editor,
        поставщик_кандидата_funpay=кандидат_funpay,
        поставщик_остановки=lambda: False,
        поставщик_лотов_funpay=lambda ids: ListingSnapshot(
            "FunPay", datetime.now(timezone.utc), False,
            tuple({"id": identity, "title": продукт.name, "category": "demo-fp", "description": None,
                   "localized": {"ru": {"title": продукт.name, "description": "ДЕМО: описание"},
                                 "en": {"title": "DEMO cards", "description": "Demo description"}},
                   "price": None, "currency": None, "quantity": None}
                  for identity in ids if identity == "900001")),
        поставщик_лотов_playerok=lambda ids: ListingSnapshot(
            "Playerok", datetime.now(timezone.utc), False,
            tuple({"id": identity, "title": продукт.name, "category": "demo-po",
                   "description": "ДЕМО: описание", "price": None, "currency": None, "quantity": None}
                  for identity in ids if identity == "demo-item-001")),
        поставщик_снимков_лотов=lambda: parse_listing_snapshots({"version": 1, "platforms": [
            {"platform": platform, "captured_at": demo_listing_captured_at.isoformat(), "complete": True,
             "listings": [{"id": identity, "title": продукт.name, "category": category,
                           "description": "ДЕМО: описание", "price": str(продукт.sale_price),
                           "currency": продукт.currency, "quantity": 1}]}
            for platform, identity, category in (("FunPay", "900001", "demo-fp"),
                                                  ("Playerok", "demo-item-001", "demo-po"))
        ]}),
        поставщик_базы_ответов=lambda ids: BuyerKnowledge({"version": 1, "entries": [{
            "id": "demo-delivery", "product_id": продукт.product_id, "approved": True,
            "questions": {"ru": ["Как получить товар?"], "en": ["How do I receive the item?"]},
            "answers": {"ru": "ДЕМО: способ получения указан в описании товара.",
                        "en": "DEMO: the delivery method is shown in the product description."},
        }]}, ids),
        хранилище_faq=BuyerFaqStaging(),
        поставщик_событий_проверки=demo_review_events,
        поставщик_событий_очереди=demo_queue_events,
        поставщик_повтора_возврата=demo_stock_store.повторить_сверку_возврата,
        поставщик_предпросмотра_цен=предпросмотр_цен_демо,
        поставщик_сравнения_цен=сравнение_цен_демо,
        поставщик_остатков_склада=demo_stock_summary,
        поставщик_истории_склада=demo_stock_history,
        поставщик_действий_ядра=demo_core_activity,
        поставщик_финансовых_записей=lambda: финансовые_записи,
        поставщик_финансовой_сверки=lambda: reconcile_financial_deliveries(
            [("FunPay (демо)", f"DEMO-FINANCE-{i}") for i in (0, 1, 7)], финансовые_записи),
        поставщик_расходов_магазина=lambda: {
            "version": 1, "scope": "unallocated", "complete": True, "currency": "RUB",
            "entries": [{"id": "demo-expense", "confirmed": True, "amount": "2",
                         "occurred_at": datetime.now(timezone.utc).isoformat()}],
        },
        поставщик_данных_оборачиваемости=lambda: (финансовые_записи, {
            "version": 1, "scope": "store", "valuation": "cost", "sales_complete": True, "currency": "RUB",
            "coverage_start": (сегодняшняя_дата - timedelta(days=90)).isoformat(),
            "coverage_end": (сегодняшняя_дата - timedelta(days=1)).isoformat(),
            "values": [{"date": (сегодняшняя_дата - timedelta(days=day)).isoformat(),
                        "confirmed": True, "amount": "80"} for day in range(1, 91)],
        }),
        поставщик_сравнения=lambda: "ДЕМО: поставщик А — 70 ₽; закупка отключена.",
        поставщик_отчёта_поставщиков=lambda quantity: supplier_comparison_report([
            dict(supplier=name, price=price, available=stock, currency="RUB", sale_price="100",
                 sale_currency="RUB", sale_fee_rate="0.10", supplier_fee_rate="0.05",
                 availability_confirmed=True, lead_hours=hours, success=success, returns="0.02", risk=risk)
            for name, price, stock, hours, success, risk in (
                ("Учебный поставщик А", "70", 8, "2", "0.98", "0.03"),
                ("Учебный поставщик Б", "65", 2, "6", "0.90", "0.10"),
            )
        ], quantity),
        поставщик_каталогового_отчёта=lambda quantity: demo_catalog_supplier_report(quantity, mapping_store.effective(demo_supplier_mappings), gengine_sources, littlefox_sources),
        хранилище_сопоставлений=mapping_store,
        хранилище_аттестаций_funpay=demo_attestations,
        хранилище_подтверждений_playerok=PlayerokReviewedQuantities(),
        хранилище_количеств_лотов_playerok=PlayerokListingQuantities(),
        поставщик_проверки_аттестации_funpay=review_demo_attestation,
        резервирование_лотов=DemoListingBackupPanel(),
        проверка_восстановления_магазина=restore_panel,
        хранилище_правил_цен=pricing_rules,
        хранилище_расписаний_цен=PricingScheduleStore(None),
        хранилище_предложений_цен=DemoPricingProposalHistory(),
        хранилище_правил_лотов=DemoListingRuleStore({
            "source_category": "Подписки", "platform": platform, "category": "ДЕМО: Подписки",
            "templates": {"ru": {"title": "{name}", "description": "Категория: {category}. Выдача: {delivery}."},
                          "en": {"title": "{name}", "description": "Category: {category}. Delivery: {delivery}."}}
        } for platform in ("FunPay", "Playerok")),
        хранилище_поставщиков=DemoSupplierCatalogStaging((
            ТоварПоставщика("ДЕМО: поставщик", "demo-subscription", "ДЕМО: Подписка", Decimal("70"), "RUB", 4,
                            категория_id="demo-3", категория_название="Подписки",
                            описание="ДЕМО: цифровая подписка на один месяц."),
            ТоварПоставщика("ДЕМО: поставщик", "demo-key", "ДЕМО: Цифровой ключ", Decimal("120"), "RUB", None),
            ТоварПоставщика("ДЕМО: LittleFox", "42", "ДЕМО: товар LittleFox", Decimal("120"), "RUB", 25,
                            (СтупеньОптовойЦены(5, Decimal("110"), "RUB", 11000),)),
        ), littlefox_source="ДЕМО: LittleFox"),
        поставщик_манифестов=lambda: _ДЕМО_МАНИФЕСТЫ,
        поставщик_журналов=synthetic_demo_logs,
        поставщик_аккаунтов_steam=профили_демо,
        пробный_импорт_steam=пробный_импорт,
        поставщик_исходных_профилей_steam=профили_для_сравнения,
        поставщик_резервов_steam=lambda _owners: {
            "DEMO-STEAM-001": {"резервов": 1, "карточек": 2, "на_проверке": 0, "неизвестных_выдач": 0},
            "DEMO-STEAM-002": {"резервов": 0, "карточек": 0, "на_проверке": 1, "неизвестных_выдач": 1},
        },
        поставщик_сверки_инвентаря_steam=reconcile_demo_inventory,
        поставщик_истории_профиля_steam=demo_profile_history,
        поставщик_журнала_funpay_steam=demo_funpay_history,
        поставщик_предпросмотра_перемещения_steam=preview_demo_move,
        сверка_импорта_склада_steam=demo_stock_import,
        поставщик_свободных_наборов_steam=demo_listing_sets,
        сверка_связи_funpay_steam=demo_link_funpay,
        предпросмотр_steam_playerok=demo_preview_playerok_steam,
        поставщик_инвентаря_steam=с_данными_демо(lambda profile: {
            "профиль": profile,
            "отображаемое_имя": "ДЕМО: Основной профиль" if profile == "demo-primary" else "ДЕМО: Резервный профиль",
            "steam_id_из_конфигурации": "76561198000000001" if profile == "demo-primary" else "76561198000000002",
            "профиль_asf": "DemoPrimary" if profile == "demo-primary" else "DemoSecondary",
            "связь_steamid64": "не подтверждена",
            "количество_карточек": 2,
            "полные_наборы": None,
            "доступность_наборов": "не подтверждена",
            "наборы_по_правилам": {"строки": [{"название": "ДЕМО: набор", "наборов": 2}], "обрезано": False},
            "список_обрезан": False,
            "метки_обмена": {"обмениваемые": 1, "необмениваемые": int(profile == "demo-primary"),
                             "нет_данных": int(profile != "demo-primary")},
            "карточки": [
                {"игра": "ДЕМО: Test Game", "карточка": "ДЕМО: Trading Card", "количество": 1,
                 "обменивается": True},
                ({"игра": "ДЕМО: Test Game", "карточка": "ДЕМО: Trading Card", "количество": 1,
                  "обменивается": False} if profile == "demo-primary" else
                 {"игра": "ДЕМО: Лунная база", "карточка": "ДЕМО: Горизонт", "количество": 1}),
            ],
        }),
        поставщик_статуса_asf=с_данными_демо(lambda profile: (
            True,
            "ДЕМО: " + ("DemoPrimary" if profile == "demo-primary" else "DemoSecondary") + " работает (синтетический ответ).",
        )),
        поставщик_проверки_steamid_asf=с_данными_демо(lambda _profile: {
            "состояние": "демо", "подключено": False, "совпадает": None,
        }),
        поставщик_карты_steam=lambda: {
            "состояние": "готово", "карточек": 5, "привязано": 3,
            "без_привязки": 2, "вне_снимка": 0,
        },
        поставщик_наборов_steam=lambda: {
            "состояние": "готово", "товары": [{"название": "Демо-набор карточек", "наборов": 2}],
            "сверка": {"состояние": "готово", "новых": 6, "свободных": 5, "заблокированных": 1},
        },
        поставщик_сводки_фарма_asf=с_данными_демо(lambda profile: {
            "профиль_asf": "DemoPrimary" if profile == "demo-primary" else "DemoSecondary",
            "подключено": False,
            "состояние_фарма": "демо",
            "игр_сейчас": 1,
            "игр_в_очереди": 2,
            "текущие_игры": [{"app_id": 440, "название": "Демонстрационная игра"}],
        }),
        поставщик_удалённых_asf=lambda: [{"id": "demo", "название": "Демонстрационный ASF",
                                         "боты": ["DemoPrimary", "DemoSecondary"]}],
        проверка_удалённого_asf=lambda _id: {"состояние": "доступен", "версия": "7.0.1.0"},
        проверка_профилей_удалённого_asf=lambda identifier, bots: {
            "id": identifier, "состояние": "доступен", "версия": "7.0.1.0",
            "профили": [{"профиль": bot,
                         "состояние": "подтверждено" if bot == "DemoPrimary" else "не_совпадает",
                         "совпадает": bot == "DemoPrimary"} for bot in bots],
        },
        поставщик_экземпляра_asf=с_данными_демо(lambda _profile: {"состояние": "демо", "версия": "7.0.1.0"}),
        поставщик_обновления_панели=lambda: {
            "установлено": "3.0.0", "версия": None, "состояние": "нет пакета", "пакет": None, "sha256": None,
        },
        поставщик_предпросмотра_asf=lambda version: {
            "установлено": version, "стабильная": "7.0.0.11", "состояние": "новее стабильной",
            "пакет": "ASF-win-x64.zip", "sha256": None,
        },
        поставщик_установок_asf=lambda _path: {
            "проверено": True, "установки": [
                {"каталог": "Демонстрационная установка", "версия": "7.0.1.0", "состояние": "остановлен",
                 "требования_dotnet": {"состояние": "кандидаты найдены", "требования": [
                     {"среда": "Microsoft.NETCore.App", "требуется": "11.0.0", "кандидаты": ["11.0.1"]},
                     {"среда": "Microsoft.AspNetCore.App", "требуется": "11.0.0", "кандидаты": ["11.0.1"]},
                 ]}},
            ],
        },
        поставщик_среды_dotnet=lambda: {
            "проверено": True,
            "версии": ["11.0.0"],
            "net_11_установлен": True,
            "версии_aspnet": ["11.0.0"],
            "пара_11_найдена": True,
        },
        поставщик_сводки_журнала_asf=lambda: {
            "состояние": "демо_недоступно",
            "изменен": None,
            "версия_asf": None,
            "этап": "Не определён",
            "ошибки": [],
            "плагины": [],
            "сводка": "В демо режиме системные файлы не читаются.",
        },
        поставщик_плагинов_asf=с_данными_демо(lambda _profile: [
            {"название": "ДЕМО ASFEnhance", "версия": "3.0.0.4"},
            {"название": "ДЕМО ItemsMatcher", "версия": "7.0.1.0"},
            {"название": "ASFEnhance", "версия": "3.0.0.6"},
            {"название": "ASFFreeGames", "версия": "1.9.0.0"},
        ]),
        центр_команд_asf=command_center,
        проверка_отката_asf=demo_asf_rollback_rehearsal,
        поставщик_индекса_чатов_funpay=demo_funpay_chat_index,
        поставщик_чата_funpay=demo_funpay_chat,
        поставщик_чата_playerok=demo_playerok_inbox,
        поставщик_уведомлений_playerok=lambda: {
            "ожидают_отправки": 2,
            "отправляются": 0,
            "ручная_проверка": 1,
        },
        автозагрузка_демо=True,
        режим_панели="demo",
        ручной_склад=manual_stock,
        управление_процессом_asf=asf_process_controls,
        адрес="127.0.0.1",
        порт=порт,
    )
    close_server = getattr(server, "server_close", None)
    if callable(close_server):
        def close_demo_server():
            try:
                close_server()
            finally:
                demo_stock_store.закрыть()
        server.server_close = close_demo_server
    else:
        demo_stock_store.закрыть()
    return server
