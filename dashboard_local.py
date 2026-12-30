"""Standalone read-only dashboard backed by an explicit local data directory."""
from __future__ import annotations

import os
import secrets
import time
from pathlib import Path
from importlib.util import find_spec
from types import MappingProxyType

from financial_preview import load_financial_records
from services.financial_delivery_reconciliation import read_financial_delivery_reconciliation
from financial_expenses import load_financial_expenses
from inventory_turnover import load_turnover_inputs
from dashboard_logs import read_local_logs
from market_preview import build_market_dashboard_snapshot
from plugin_manager import прочитать_состояние_модулей
from plugin_preview import load_plugin_manifests
from playerok_orders import list_pending_notifications, load_orders
from pricing_dashboard import build_pricing_dashboard_snapshot
from platform_pricing_preview import build_platform_pricing_preview, select_pricing_products
from product_catalog import load_catalog
from services.digital_binding_editor import DigitalBindingEditor
from services.catalog_activity_editor import CatalogActivityEditor
from services.catalog_product_editor import CatalogProductEditor
from services.catalog_buyer_details_editor import CatalogBuyerDetailsEditor
from services.digital_review_staging import DigitalReviewStaging
from services.digital_order_review import локальная_проверка_цифровых_заказов
from services.playerok_deal_reader import поставщик_сверки_сделки_playerok
from services.funpay_order_reader import (
    поставщик_сверки_заказа_funpay, поставщик_цифровой_проверки_funpay,
)
from buyer_consultant import BuyerKnowledge
from local_ai import local_provider_from_environment
from services.local_ai_settings import LocalAISettings
from listing_snapshots import load_listing_snapshots
from supplier_preview import build_supplier_comparison, load_supplier_candidates, supplier_comparison_report
from steam_accounts import загрузить_аккаунты
from services.steam_account_metadata import SteamAccountMetadataStore, КонфликтМетокSteam, версия_меток_steam
from services.steam_funpay_history import прочитать_журнал_funpay
from services.steam_profile_import import прочитать_профили_для_импорта
from services.steam_profile_drafts import SteamProfileDraftStore
from services.steam_asf_inventory_adapter import (
    summarize_asf_inventory,
)
from services.steam_mapping_preview import прочитать_состояние_карты_steam
from services.steam_set_product_rules import прочитать_сводку_наборов_steam
from services.asf_dashboard_profiles import get_asf_ipc_scope
from services.asf_command_center import AsfCommandCenter
from services.asf_plugin_rollback_lab import rehearse_plugin_rollback
from services.dotnet_runtime_diagnostics import прочитать_состояние_dotnet
from services.asf_installations import read_asf_installations
from services.asf_update_preview import preview_asf_update
from services.panel_update_preview import preview_panel_update
from services.panel_update_download import prepare_panel_update
from services.listing_observations import load_listing_observations, save_listing_observations
from services.listing_draft_journal import read_listing_drafts, save_listing_draft
from services.pricing_rules import PricingRuleStore
from services.pricing_schedule import PricingScheduleStore
from services.pricing_proposal_history import PricingProposalHistory
from services.listing_rules import ListingRuleStore
from services.listing_backup_panel import ListingBackupPanel
from services.store_restore_panel import StoreRestorePanel
from services.plugin_staging import PluginStaging
from services.plugin_subscriptions import PluginSubscriptions
from services.buyer_faq_staging import BuyerFaqStaging
from services.supplier_catalog_staging import ConfiguredSupplierCatalogs, SupplierCatalogStaging
from services.supplier_catalog_report import catalog_supplier_report
from services.supplier_mapping_store import SupplierMappingStore
from services.funpay_reviewed_bindings import FunPayReviewedBindings
from services.playerok_reviewed_quantities import (
    PlayerokReviewedQuantities, повторить_сверку_подтверждённой_сделки_playerok,
)
from services.playerok_listing_quantities import PlayerokListingQuantities
from services.funpay_attestation_review import поставщик_проверки_аттестации_funpay
from services.asf_log_diagnostics import прочитать_сводку_журнала_asf
from local_system_status import (
    компонент_состояния_heartbeat,
    компонент_проверки_восстановления,
    компоненты_локальной_инфраструктуры,
)
from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    ОшибкаЧтенияСводкиОчереди,
    прочитать_остатки_склада,
    прочитать_остаток_товара,
    прочитать_резервы_профилей_steam,
    сверить_резервы_инвентаря_steam,
    прочитать_историю_операций_склада,
    прочитать_последние_действия_ядра,
    прочитать_историю_профиля_steam,
    прочитать_историю_заказа,
    прочитать_заказы_панели,
    прочитать_сводку_заказов,
    прочитать_сводку_склада,
    прочитать_сводку_очереди,
    прочитать_события_на_проверке,
    прочитать_события_очереди,
)
from services.steam_route_advisory import (
    прочитать_legacy_резервы_steam,
    предпросмотреть_маршрут_steam,
)
from services.steam_profile_snapshot_source import (
    прочитать_подтверждённые_снимки_профилей_steam,
)
from system_status import КомпонентСостояния, Состояние, СводкаОчереди, собрать_снимок
from web_dashboard import создать_сервер
from services.funpay_candidate_preview import прочитать_кандидата_funpay
from runtime.process_guards import acquire_store_snapshot_guard
from runtime.emergency_stop import остановка_активна


def прочитать_сводку_последнего_журнала_asf():
    """Read the newest bounded ASF log summary from known local locations."""
    results = [прочитать_сводку_журнала_asf()]
    try:
        installations = read_asf_installations()
    except Exception:
        installations = None
    rows = installations.get("установки") if isinstance(installations, dict) else None
    if isinstance(rows, list):
        for row in rows[:8]:
            if not isinstance(row, dict):
                continue
            directory = row.get("каталог")
            if not isinstance(directory, str) or not directory or len(directory) > 2048:
                continue
            try:
                results.append(
                    прочитать_сводку_журнала_asf(directory, имя_файла="log.txt")
                )
            except Exception:
                continue

    dated = [
        result for result in results
        if isinstance(result, dict)
        and isinstance(result.get("изменен"), str)
        and result.get("состояние") != "журнал_не_найден"
    ]
    if dated:
        return max(dated, key=lambda result: result["изменен"])
    return results[0]


def _manual_stock_dashboard(root, database, products_path, рабочий_профиль=None):
    """Не открывать хранилище и keyring до явного импорта."""
    import os
    from contextlib import contextmanager
    from runtime.process_guards import acquire_store_data_lock
    from services.digital_binding_editor import BindingBusy
    from services.digital_order_event_reader import _plain_database
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.manual_digital_stock import ManualStockDashboard, ManualStockImporter
    from services.supplier_vault_runtime import создать_runtime_vault

    if рабочий_профиль is None and os.environ.get("STEAM_CART_SUPPLIER_VAULT_ENABLED") != "1":
        return None

    @contextmanager
    def guard():
        handle = acquire_store_data_lock(root)
        if handle is None:
            raise BindingBusy("Хранилище занято.")
        try:
            yield
        finally:
            handle.close()

    @contextmanager
    def open_importer(*, only_read=False):
        # Не создавать и не мигрировать рабочую базу из панели.
        if os.environ.get("STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE", "windows_credential_manager") == "azure_key_vault":
            raise ValueError("Для импорта требуется локальный источник ключей.")
        _plain_database(database)
        with SQLiteТорговоеХранилище(database, только_чтение=only_read, без_миграций=True) as store:
            vault = (рабочий_профиль.open_vault(store) if рабочий_профиль is not None else
                     создать_runtime_vault(store, проверить_доступ=lambda *_: False))
            if vault is None:
                raise ValueError("Защищённое хранилище не настроено.")
            yield ManualStockImporter(vault)

    return ManualStockDashboard(lambda: load_catalog(products_path, missing_ok=False), guard, open_importer,
                                lambda: open_importer(only_read=True))


def _digital_order_review(root, read_catalog, read_stock=None):
    """Подключить проверку полного заказа только к явному просмотру."""
    review = локальная_проверка_цифровых_заказов(root, read_catalog)
    review.read_funpay = поставщик_цифровой_проверки_funpay(root, использовать_поле_лота=True)
    review.funpay_candidate_only = True
    review.read_stock = read_stock
    return review


def создать_локальный_сервер(
    каталог_данных: str | Path,
    *,
    порт: int = 8765,
    токен: str | None = None,
    управление_процессом_asf=None,
    каталог_проекта: str | Path | None = None,
    зарегистрировать_пакет=None,
    удалённые_экземпляры_asf=None,
    рабочий_профиль=None,
):
    """Use only documented read-only data files; never import or start bot runtime."""
    root = Path(каталог_данных).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Каталог локальных данных должен быть папкой")
    access_token = токен or secrets.token_urlsafe(32)
    products_path = root / "products.json"
    finance_path = root / "financial_records.json"
    market_path = root / "market_history.json"
    trading_db = root / "trading_core.sqlite3"

    def retry_refund(source, receipt_id):
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        if каталог_проекта is None or not trading_db.is_file():
            return False
        guard = acquire_store_snapshot_guard(root)
        if guard is None:
            raise RuntimeError("Выполняется снимок магазина")
        try:
            with SQLiteТорговоеХранилище(trading_db, без_миграций=True) as store:
                return store.повторить_сверку_возврата(source, receipt_id)
        finally:
            guard.close()

    def retry_playerok(deal, item):
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        if каталог_проекта is None or not trading_db.is_file() or trading_db.is_symlink():
            return False
        guard = acquire_store_snapshot_guard(root)
        if guard is None:
            raise RuntimeError("Выполняется снимок магазина")
        try:
            with SQLiteТорговоеХранилище(trading_db, без_миграций=True) as store:
                return повторить_сверку_подтверждённой_сделки_playerok(
                    root, PlayerokReviewedQuantities(Path(каталог_проекта)), store, deal, item,
                )
        finally:
            guard.close()
    plugin_manifests_path = root / "plugins.json"
    plugin_manager_db = root / "plugin_manager.sqlite3"
    funpay_orders_path = root / "funpay_orders.json"
    vouchers_path = root / "vouchers.json"
    playerok_orders_path = root / "playerok_orders.json"
    steam_accounts_path = root / "steam_accounts.json"
    supplier_candidates_path = root / "supplier_candidates.json"
    from services.gengine_snapshot_library import GEngineSnapshotLibrary
    from services.gengine_sources import GEngineSources
    from services.littlefox_snapshots import LittleFoxSnapshotLibrary, LittleFoxSources
    gengine_sources = (GEngineSources(GEngineSnapshotLibrary(каталог_проекта), каталог_проекта)
                       if каталог_проекта is not None else None)
    littlefox_sources = (LittleFoxSources(LittleFoxSnapshotLibrary(каталог_проекта), каталог_проекта)
                        if каталог_проекта is not None else None)
    supplier_sources = ConfiguredSupplierCatalogs(gengine_sources, littlefox_sources)
    mapping_store = (SupplierMappingStore(Path(каталог_проекта), supplier_sources.names,
                     lambda: load_supplier_candidates(supplier_candidates_path))
                     if каталог_проекта is not None else None)
    remote_asf_store = None
    if каталог_проекта is not None and удалённые_экземпляры_asf is None:
        from services.asf_remote_store import RemoteAsfStore
        remote_asf_store = RemoteAsfStore(Path(каталог_проекта))
        удалённые_экземпляры_asf = remote_asf_store
    client_factory = удалённые_экземпляры_asf.client_for_bot if удалённые_экземпляры_asf is not None else None
    def dashboard_read(reader, *args, **kwargs):
        if client_factory is not None:
            kwargs["client_factory"] = client_factory
        return reader(*args, **kwargs)

    def check_remote_instance(instance_id):
        if удалённые_экземпляры_asf is None:
            raise ValueError("Удалённый ASF не настроен.")
        instance = next((item for item in удалённые_экземпляры_asf.list_public() if item["id"] == instance_id), None)
        if instance is None:
            raise ValueError("Удалённый ASF не настроен.")
        client = удалённые_экземпляры_asf.client_for_bot(instance["боты"][0])
        if client is None:
            raise ValueError("Удалённый ASF изменился.")
        return client.get_instance_status()


    def inspect_remote_profiles(instance_id, bots):
        if удалённые_экземпляры_asf is None:
            raise ValueError("Удалённый ASF не настроен.")
        from services.steam_asf_binding_snapshot import read_binding_snapshot
        from services.steam_asf_binding_resolution import resolve_expected_steam_ids

        accounts = read_binding_snapshot(steam_accounts_path)
        expected, reasons = resolve_expected_steam_ids(accounts, bots)
        result = удалённые_экземпляры_asf.inspect_instance(instance_id, bots, expected_ids=expected)
        return {**result, "профили": [
            {**row, "привязка": reasons.get(row["профиль"])} for row in result["профили"]
        ]}

    def read_buyer_knowledge(product_ids):
        path = root / "buyer_faq.json"
        if not path.exists():
            return None
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400 or not path.is_file():
            raise ValueError("Недопустимый путь базы FAQ")
        return BuyerKnowledge.from_file(path, product_ids)

    def read_steam_mapping_summary():
        return прочитать_состояние_карты_steam(
            root / "inventory_cache.json", root / "steam_product_map.json",
            (product.product_id for product in load_catalog(products_path)),
        )

    def read_steam_set_summary():
        return прочитать_сводку_наборов_steam(
            root / "inventory_cache.json", root / "steam_set_rules.json",
            {product.product_id: product.name for product in load_catalog(products_path)},
            путь_ядра=trading_db,
        )
    steam_account_metadata = SteamAccountMetadataStore(
        root / "steam_account_metadata.json",
    )

    def load_steam_accounts():
        if not steam_accounts_path.is_file():
            return None
        config = загрузить_аккаунты(steam_accounts_path)
        accounts = config.get("accounts")
        if isinstance(accounts, dict):
            normalized_names = {name: str(name).strip() for name in accounts}
            if (
                any(not name for name in normalized_names.values())
                or len(set(normalized_names.values())) != len(normalized_names)
            ):
                raise ValueError("Имена профилей Steam повторяются после нормализации.")
            metadata = steam_account_metadata.read(accounts)
            for account in accounts.values():
                if isinstance(account, dict):
                    account["asf_ipc_scope"] = get_asf_ipc_scope(
                        str(account.get("asf_bot", "")),
                    )
            for name, account in accounts.items():
                if isinstance(account, dict):
                    labels = metadata.get(normalized_names[name], {})
                    account["группа"] = labels.get("группа", "")
                    account["роль"] = labels.get("роль", "")
                    if "старые_метки" in labels:
                        account["старые_метки"] = labels["старые_метки"]
        return config

    def read_profile_binding(profile_name: str):
        config = load_steam_accounts()
        accounts = config.get("accounts") if isinstance(config, dict) else None
        account = accounts.get(profile_name) if isinstance(accounts, dict) else None
        if not isinstance(account, dict):
            raise ValueError("Профиль Steam не найден")
        return MappingProxyType({
            key: account.get(key)
            for key in ("asf_bot", "steam_id", "группа", "display_name")
        })

    def save_steam_account_metadata(
        profile_name: str, group: str, role: str, expected_revision: str,
        accept_legacy: bool = False, *, legacy_name=None, expected_legacy=None,
    ):
        name = profile_name.strip()

        def check_revision():
            config = load_steam_accounts()
            accounts = config["accounts"] if config else {}
            account = next((row for key, row in accounts.items() if key.strip() == name), None)
            if account is None or версия_меток_steam(name, account) != expected_revision:
                raise КонфликтМетокSteam("Профиль или метки изменились. Загрузите профили заново.")
            return {
                key.strip(): {"steam_id": row.get("steam_id"), "asf_bot": row.get("asf_bot")}
                for key, row in accounts.items() if isinstance(row, dict)
            }

        snapshot_guard = acquire_store_snapshot_guard(root)
        if snapshot_guard is None:
            raise RuntimeError("Во время создания резервной копии метки профилей временно недоступны.")
        with snapshot_guard:
            return steam_account_metadata.save(
                name, group, role, check_revision(), accept_legacy=accept_legacy,
                before_replace=check_revision, legacy_name=legacy_name, expected_legacy=expected_legacy,
            )

    def read_steam_inventory(profile_name: str, binding=None):
        # Импорт и сетевой GET происходят только после явного нажатия кнопки.
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_inventory_for_dashboard

        bot_name = str(binding["asf_bot"])
        page = dashboard_read(get_inventory_for_dashboard, bot_name)
        rules = names = None
        try:
            import stat
            from services.steam_set_product_rules import SteamSetProductRules

            rules_path = root / "steam_set_rules.json"
            before = rules_path.lstat()
            if not stat.S_ISREG(before.st_mode) or getattr(before, "st_file_attributes", 0) & 0x400:
                raise ValueError("Недопустимый файл правил")
            names = {product.product_id: product.name for product in load_catalog(products_path)}
            rules = SteamSetProductRules.загрузить(rules_path, names)
            after = rules_path.lstat()
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns
            ):
                raise ValueError("Правила изменились")
        except (OSError, ValueError, UnicodeError, RecursionError):
            rules = names = None
        return summarize_asf_inventory(
            page,
            profile_name=profile_name,
            display_name=str(binding["display_name"]),
            configured_steam_id=str(binding["steam_id"]),
            bot_name=bot_name,
            set_rules=rules,
            product_names=names,
        )

    def reconcile_steam_inventory(profile_name, binding):
        from steam_asf import get_verified_inventory_for_dashboard

        if not trading_db.is_file() or trading_db.is_symlink():
            return None
        snapshot = dashboard_read(get_verified_inventory_for_dashboard, profile_name, binding)
        return сверить_резервы_инвентаря_steam(trading_db, snapshot)

    def load_route_product_rules():
        import stat
        from services.steam_set_product_rules import SteamSetProductRules

        rules_path = root / "steam_set_rules.json"
        before = rules_path.lstat()
        if (
            not stat.S_ISREG(before.st_mode)
            or rules_path.is_symlink()
            or getattr(before, "st_file_attributes", 0) & 0x400
        ):
            raise ValueError("Файл правил наборов Steam недоступен")
        names = {product.product_id: product.name for product in load_catalog(products_path)}
        rules = SteamSetProductRules.загрузить(rules_path, names)
        after = rules_path.lstat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns
        ):
            raise ValueError("Правила наборов Steam изменились во время чтения")
        return rules, names

    def preview_steam_inventory_move(profile_name, binding, recipient):
        from steam_asf import get_verified_inventory_for_dashboard
        from services.steam_move_preview import preview_steam_move, source_signature

        paths = (products_path, root / "steam_set_rules.json")
        before = tuple(map(source_signature, paths))
        rules, _ = load_route_product_rules()
        snapshot = dashboard_read(get_verified_inventory_for_dashboard, profile_name, binding, recipient=recipient)
        result = preview_steam_move(
            snapshot, rules, trading_db, funpay_orders_path, vouchers_path, now=time.time(),
        )
        if before != tuple(map(source_signature, paths)):
            raise ValueError("Каталог или правила наборов изменились")
        return result

    def read_steam_route_products():
        rules, names = load_route_product_rules()
        return tuple(
            {"товар": product_id, "название": names[product_id]}
            for product_id in rules.товары()
        )

    def read_verified_steam_profiles():
        from dataclasses import replace
        from services.steam_asf_inventory_adapter import validate_asf_reconciliation_page
        from services.steam_profile_snapshot_source import подтвердить_владельца_steam
        from steam_asf import check_steam_id_binding_for_dashboard, get_inventory_for_dashboard

        accounts = load_steam_accounts()
        def read_complete(bot):
            page = dashboard_read(get_inventory_for_dashboard, bot)
            validate_asf_reconciliation_page(page)
            return page
        started = time.monotonic()
        profiles = прочитать_подтверждённые_снимки_профилей_steam(
            accounts, lambda *args: dashboard_read(check_steam_id_binding_for_dashboard, *args), read_complete,
        )
        profiles = replace(profiles, получено_монотонно=started)
        for name, owner in zip(profiles.порядок_профилей, profiles.steamid64_по_профилям, strict=True):
            bot = accounts["accounts"][name]["asf_bot"]
            подтвердить_владельца_steam(
                lambda *args: dashboard_read(check_steam_id_binding_for_dashboard, *args), bot, owner,
            )
        return profiles

    def read_steam_listing_sets():
        from services.digital_order_event_reader import _plain_database
        from services.steam_listing_capacity import рассчитать_свободные_наборы_steam
        from services.steam_move_preview import source_signature
        from services.steam_route_advisory import прочитать_legacy_резервы_steam
        from services.sqlite_trading_read_model import прочитать_свободные_единицы_steam

        paths = (products_path, root / "steam_set_rules.json", steam_accounts_path,
                 funpay_orders_path, vouchers_path)
        before = tuple(map(source_signature, paths))
        _plain_database(trading_db)
        rules, _ = load_route_product_rules()
        profiles = read_verified_steam_profiles()
        legacy = прочитать_legacy_резервы_steam(funpay_orders_path, vouchers_path, strict=True)
        result = рассчитать_свободные_наборы_steam(
            profiles, rules, legacy, lambda units: прочитать_свободные_единицы_steam(trading_db, units),
        )
        if before != tuple(map(source_signature, paths)):
            raise ValueError("Исходные данные изменились. Повторите проверку.")
        return result

    def reconcile_steam_stock_import(fingerprint=None):
        from contextlib import nullcontext
        from runtime.process_guards import acquire_store_data_lock
        from services.digital_order_event_reader import _plain_database
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from services.steam_move_preview import source_signature
        from services.steam_route_advisory import прочитать_legacy_резервы_steam
        from services.steam_stock_import_dashboard import SteamStockImportBusy, сверить_импорт_склада_steam

        # Запись разрешена только при остановленном боте и повторной сверке.
        lock = acquire_store_data_lock(root) if fingerprint is not None else nullcontext()
        if lock is None:
            raise SteamStockImportBusy("Остановите бот перед импортом склада.")
        with lock:
            paths = (products_path, root / "steam_set_rules.json", steam_accounts_path,
                     funpay_orders_path, vouchers_path)
            before = tuple(map(source_signature, paths))
            _plain_database(trading_db)
            rules, _ = load_route_product_rules()
            profiles = read_verified_steam_profiles()
            legacy = прочитать_legacy_резервы_steam(funpay_orders_path, vouchers_path, strict=True)
            if before != tuple(map(source_signature, paths)):
                raise ValueError("Исходные данные изменились. Повторите предпросмотр.")
            with SQLiteТорговоеХранилище(
                trading_db, только_чтение=fingerprint is None, без_миграций=True,
            ) as store:
                return сверить_импорт_склада_steam(
                    profiles, rules, store, legacy, ожидаемый_отпечаток=fingerprint,
                )

    def link_funpay_steam(number, fingerprint=None):
        from contextlib import nullcontext
        from threading import RLock
        from runtime.process_guards import acquire_store_data_lock
        from services.digital_order_event_reader import _plain_database
        from services.funpay_steam_link_dashboard import (
            FunPaySteamLinkBusy, FunPaySteamLinkConflict, применить_связь_funpay_steam,
            подготовить_связь_funpay_steam, прочитать_журнал_связи_funpay, сохранить_связь_funpay,
        )
        from services.funpay_reviewed_bindings import FunPayReviewedBindings
        from services.funpay_order_reader import поставщик_цифровой_проверки_funpay
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from services.steam_move_preview import source_signature
        from services.steam_route_advisory import прочитать_legacy_резервы_steam

        if каталог_проекта is None:
            raise ValueError("Каталог проекта для подтверждений FunPay не задан.")
        guard = acquire_store_data_lock(root) if fingerprint is not None else nullcontext()
        if guard is None:
            raise FunPaySteamLinkBusy("Остановите бот перед связью резерва.")
        with guard:
            paths = (products_path, root / "steam_set_rules.json", steam_accounts_path,
                     funpay_orders_path, vouchers_path, root / "funpay_config.json")
            before = tuple(map(source_signature, paths))
            ledger, signature = прочитать_журнал_связи_funpay(funpay_orders_path)
            _plain_database(trading_db)
            bindings = FunPayReviewedBindings(Path(каталог_проекта))
            revision = bindings.status()["revision"]
            verify = поставщик_цифровой_проверки_funpay(root, источник_связи=bindings.lookup)
            proof = verify(number)
            if proof.покупка is None:
                raise ValueError(proof.описание)
            catalog = load_catalog(products_path, missing_ok=False)
            rules, _ = load_route_product_rules()
            profiles = read_verified_steam_profiles()
            _, vouchers, consumed, consumed_by_owner = прочитать_legacy_резервы_steam(
                funpay_orders_path, vouchers_path, strict=True,
            )
            if before != tuple(map(source_signature, paths)) or bindings.status()["revision"] != revision:
                raise FunPaySteamLinkConflict("Исходные данные изменились. Повторите проверку.")
            with SQLiteТорговоеХранилище(
                trading_db, только_чтение=fingerprint is None, без_миграций=True,
            ) as store:
                inputs = dict(number=number, proof=proof, catalog=catalog, rules=rules, snapshots=profiles, store=store,
                              legacy=(vouchers, consumed, consumed_by_owner))
                if fingerprint is None:
                    return подготовить_связь_funpay_steam(ledger=ledger, **inputs)[0]
                return применить_связь_funpay_steam(
                    ожидаемый_отпечаток=fingerprint, **inputs, ledger_lock=RLock(),
                    load_ledger=lambda: прочитать_журнал_связи_funpay(funpay_orders_path)[0],
                    save_ledger=lambda data: сохранить_связь_funpay(funpay_orders_path, data, signature),
                )

    from threading import Lock
    playerok_preview_lock = Lock()

    def preview_playerok_steam(number, fingerprint=None):
        from services.playerok_deal_reader import поставщик_подтверждённого_количества_playerok
        from services.playerok_steam_preview import (
            предпросмотреть_резерв_steam_playerok, подтвердить_резерв_steam_playerok,
        )

        if not playerok_preview_lock.acquire(blocking=False):
            raise RuntimeError("Проверка Playerok уже выполняется")
        try:
            quantity = поставщик_подтверждённого_количества_playerok(
                root, Path(каталог_проекта),
                источник_количества=PlayerokReviewedQuantities(Path(каталог_проекта)).lookup,
            )
            inputs = (root, Path(каталог_проекта), number,
                      lambda: load_catalog(products_path, missing_ok=False), quantity)
            if fingerprint is None:
                return предпросмотреть_резерв_steam_playerok(*inputs)
            return подтвердить_резерв_steam_playerok(*inputs, fingerprint)
        finally:
            playerok_preview_lock.release()

    def read_steam_route_preview(product_id: str, quantity: int):
        from steam_asf import (
            check_steam_id_binding_for_dashboard,
            get_inventory_for_dashboard,
        )

        accounts_config = load_steam_accounts()
        rules, names = load_route_product_rules()
        if product_id not in rules.товары() or product_id not in names:
            raise ValueError("Товар не найден в правилах наборов Steam")
        profiles = прочитать_подтверждённые_снимки_профилей_steam(
            accounts_config,
            lambda *args: dashboard_read(check_steam_id_binding_for_dashboard, *args),
            lambda *args: dashboard_read(get_inventory_for_dashboard, *args),
        )
        orders, vouchers, consumed, consumed_by_owner = прочитать_legacy_резервы_steam(
            funpay_orders_path, vouchers_path,
        )

        result = предпросмотреть_маршрут_steam(
            profiles.снимки,
            profiles.steamid64_по_профилям,
            rules,
            product_id,
            quantity,
            trading_db,
            заказы=orders,
            ваучеры=vouchers,
            проданные_asset_id=consumed,
            проданные_asset_id_по_владельцам=consumed_by_owner,
            сейчас=time.time(),
        )
        selected_name = None
        if result.steamid64 is not None:
            selected_name = profiles.имя_профиля_по_steamid64.get(result.steamid64)
            if selected_name is None:
                raise ValueError("Результат маршрута не совпадает с подтверждённым профилем")
        return {
            "товар": names[product_id],
            "профиль": selected_name,
            "доступно_наборов": result.доступно_наборов,
            "запрошено_наборов": result.запрошено_наборов,
            "доступно_карт": result.доступно_карт,
            "требуется_карт": result.требуется_карт,
            "резерв_создан": False,
        }

    def read_asf_status(profile_name: str, binding=None):
        # Команда ASF status выполняется только по отдельному явному запросу панели.
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_bot_status_for_dashboard

        return dashboard_read(get_bot_status_for_dashboard, str(binding["asf_bot"]))

    def check_asf_steam_identity(profile_name: str, binding=None):
        # Реальный GET выполняется только по отдельному явному запросу панели.
        account = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import check_steam_id_binding_for_dashboard

        return dashboard_read(check_steam_id_binding_for_dashboard,
            str(account["asf_bot"]), str(account["steam_id"]),
        )

    def read_asf_farming_status(profile_name: str, binding=None):
        # Структурированное read-only GET выполняется только по явному запросу панели.
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_farming_status_for_dashboard

        return dashboard_read(get_farming_status_for_dashboard, str(binding["asf_bot"]))

    def read_asf_farming_queue(profile_name: str, binding=None):
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_farming_queue_for_dashboard

        return dashboard_read(get_farming_queue_for_dashboard, str(binding["asf_bot"]))

    def read_asf_instance_status(profile_name: str, binding=None):
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_instance_status_for_dashboard

        return dashboard_read(get_instance_status_for_dashboard, str(binding["asf_bot"]))

    def read_asf_plugins(profile_name: str, binding=None):
        # Список загруженных плагинов читается через IPC только по явному запросу панели.
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_plugins_for_dashboard

        return dashboard_read(get_plugins_for_dashboard, str(binding["asf_bot"]))

    def read_freepackages_version(profile_name: str, binding=None):
        # Единственная команда плагина в центре ASF — документированный read-only запрос версии.
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_freepackages_version_for_dashboard

        return dashboard_read(get_freepackages_version_for_dashboard, str(binding["asf_bot"]))

    def read_freepackages_queue(profile_name: str, binding=None):
        # Очередь читается только для выбранного ASF-бота; IPC-команды изменения не разрешены.
        binding = binding if binding is not None else read_profile_binding(profile_name)
        from steam_asf import get_freepackages_queue_status_for_dashboard

        return dashboard_read(get_freepackages_queue_status_for_dashboard, str(binding["asf_bot"]))

    def read_funpay_chat_index():
        from services.funpay_inbox_index import прочитать_индекс_чатов_funpay

        return прочитать_индекс_чатов_funpay(funpay_orders_path)

    def read_funpay_chat(chat_id: str):
        # Сеть и чтение ключа доступны только по явному запросу панели.
        from services.funpay_chat_reader import читать_чат_funpay

        return читать_чат_funpay(chat_id, каталог_данных=root)

    from services.funpay_sales_history import поставщик_истории_продаж_funpay

    read_funpay_sales = поставщик_истории_продаж_funpay(root)

    from services.playerok_deal_history import поставщик_истории_продаж_playerok

    # Блокировка сохраняется на весь срок работы панели. Сеть и токен нужны только при вызове.
    read_playerok_sales = поставщик_истории_продаж_playerok(каталог_проекта=root)

    def read_playerok_inbox(view: str, chat_id: str | None = None):
        # Импорт SDK и сетевой GET происходят только после явного запроса панели.
        from services.playerok_chat_reader import поставщик_чата_playerok

        return поставщик_чата_playerok(
            view,
            chat_id,
            каталог_данных=root,
        )

    def read_playerok_listings(ids: tuple[str, ...]):
        from services.playerok_listing_reader import поставщик_чтения_лотов_playerok

        return поставщик_чтения_лотов_playerok(ids, каталог_данных=root)

    def read_funpay_listings(ids: tuple[str, ...]):
        from services.funpay_listing_reader import читать_лоты_funpay

        return читать_лоты_funpay(ids, каталог_данных=root)

    def load_dashboard_orders(limit: int, platform: str | None, state: str | None, order_id: str | None = None):
        return прочитать_заказы_панели(
            trading_db, funpay_orders_path, playerok_orders_path,
            лимит=limit,
            площадка=platform,
            состояние=state,
            заказ_id=order_id,
        )

    def load_delivery_plan(platform: str, order_id: str):
        from services.delivery_plan_read_model import прочитать_план_выдачи

        if not trading_db.is_file():
            return None
        products = load_catalog(products_path, missing_ok=False)
        rules = None
        rules_path = root / "steam_set_rules.json"
        if rules_path.is_file() and not rules_path.is_symlink():
            try:
                import stat
                info = rules_path.lstat()
                if stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
                    from services.steam_set_product_rules import SteamSetProductRules
                    rules = SteamSetProductRules.загрузить(rules_path, (p.product_id for p in products))
            except (OSError, ValueError):
                rules = None
        return прочитать_план_выдачи(trading_db, platform, order_id, products, rules)

    def read_playerok_notification_summary():
        """Read notification states without migration, mutation, or exposing payloads."""
        if not playerok_orders_path.is_file() or playerok_orders_path.is_symlink():
            return None
        try:
            ledger = load_orders(playerok_orders_path, migrate=False)
            notifications = list_pending_notifications(ledger)
        except (OSError, ValueError, TypeError):
            return None
        counts = {"ожидают_отправки": 0, "отправляются": 0, "ручная_проверка": 0}
        state_fields = {
            "pending": "ожидают_отправки",
            "sending": "отправляются",
            "manual_review": "ручная_проверка",
        }
        for item in notifications:
            counts[state_fields[item["delivery_state"]]] += 1
        return counts

    restore_panel = StoreRestorePanel(
        os.getenv("SCM_LIVE_BACKUP_DIRECTORY") or os.getenv("CARDBOT_BACKUP_DIR"), каталог_проекта, root,
    ) if каталог_проекта is not None else None

    def snapshot():
        backup_component, update_component = компоненты_локальной_инфраструктуры(
            backup_directory=os.getenv("SCM_LIVE_BACKUP_DIRECTORY") or os.getenv("CARDBOT_BACKUP_DIR"),
            update_recovery_marker=os.getenv("CARDBOT_UPDATE_RECOVERY_MARKER"),
        )
        try:
            warehouse = прочитать_сводку_склада(trading_db)
            warehouse_error = False
        except ОшибкаЧтенияСводкиСклада:
            warehouse = None
            warehouse_error = True
        try:
            queue_counts = прочитать_сводку_очереди(trading_db, "Playerok", включить_аренды=True)
            queue_error = False
        except ОшибкаЧтенияСводкиОчереди:
            queue_counts = None
            queue_error = True
        try:
            funpay_queue_counts = прочитать_сводку_очереди(trading_db, "FunPay", включить_аренды=True)
            funpay_queue_error = False
        except ОшибкаЧтенияСводкиОчереди:
            funpay_queue_counts = None
            funpay_queue_error = True
        components = [
            КомпонентСостояния(
                "Режим панели", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                подробности="Standalone read-only. Торговые службы и площадки не запускаются.",
            ),
            компонент_состояния_heartbeat(root / "bot_heartbeat.json"),
            КомпонентСостояния(
                "FunPay / Playerok", Состояние.НЕИЗВЕСТНО,
                подробности="Сетевые запросы не выполняются.",
            ),
            КомпонентСостояния(
                "Каталог", Состояние.ОК if products_path.is_file() else Состояние.НЕИЗВЕСТНО,
                подробности="Источник: products.json; чтение без сохранения.",
            ),
            КомпонентСостояния(
                "Финансовые записи", Состояние.ОК if finance_path.is_file() else Состояние.НЕИЗВЕСТНО,
                подробности="Источник: financial_records.json; только подтверждённые записи.",
            ),
            КомпонентСостояния(
                "SQLite торгового ядра", Состояние.ОК if trading_db.is_file() else Состояние.НЕИЗВЕСТНО,
                подробности="При наличии используется штатный read-only reader.",
            ),
            КомпонентСостояния(
                "Склад торгового ядра",
                Состояние.ОШИБКА if warehouse_error else (
                    Состояние.ОК if warehouse is not None else Состояние.НЕИЗВЕСТНО
                ),
                ошибка="Read-only сводка склада недоступна." if warehouse_error else "",
                подробности="Агрегированные остатки; идентификаторы складских единиц не показываются.",
            ),
            КомпонентСостояния(
                "Очередь событий Playerok",
                Состояние.ОШИБКА if queue_error else (
                    Состояние.ПРЕДУПРЕЖДЕНИЕ
                    if queue_counts is not None and queue_counts["ручная_проверка"] > 0
                    else Состояние.ОК if queue_counts is not None else Состояние.НЕИЗВЕСТНО
                ),
                ошибка="Сводка очереди только для чтения недоступна." if queue_error else "",
                подробности=(
                    "Агрегаты SQLite; идентификаторы и содержимое событий не показываются."
                ),
            ),
            КомпонентСостояния(
                "Очередь событий FunPay",
                Состояние.ОШИБКА if funpay_queue_error else (
                    Состояние.ПРЕДУПРЕЖДЕНИЕ
                    if funpay_queue_counts is not None and funpay_queue_counts["ручная_проверка"] > 0
                    else Состояние.ОК if funpay_queue_counts is not None else Состояние.НЕИЗВЕСТНО
                ),
                ошибка="Read-only сводка очереди FunPay недоступна." if funpay_queue_error else "",
                подробности="Агрегаты SQLite без идентификаторов и содержимого событий.",
            ),
            КомпонентСостояния(
                "Сверка очереди FunPay", Состояние.НЕИЗВЕСТНО,
                подробности="Отдельная панель не проверяет поток бота и не запускает сверку.",
            ),
            backup_component,
            компонент_проверки_восстановления(restore_panel.status() if restore_panel else {}),
            update_component,
        ]
        queue_summary = СводкаОчереди(**queue_counts) if queue_counts is not None else None
        return собрать_снимок(
            components,
            сводка_склада_ядра=warehouse,
            сводка_очереди=queue_summary,
            сводка_очереди_funpay=(
                СводкаОчереди(**funpay_queue_counts) if funpay_queue_counts is not None else None
            ),
        )

    def подготовить_пакет_панели(version, sha):
        результат = prepare_panel_update(
            Path(каталог_проекта), "playerok" if find_spec("PyPlayerokAPI") else "standard", version, sha,
        )
        if зарегистрировать_пакет is not None:
            зарегистрировать_пакет(результат)
        return результат

    if каталог_проекта is not None:
        from services.desktop_runtime_paths import project_runtime_profile
        history_path = project_runtime_profile(Path(каталог_проекта), True) / "asf-command-history.sqlite3"
    else:
        history_path = (Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
                        / "SteamCartManager" / "asf-command-history.sqlite3")
    command_center = AsfCommandCenter(
        load_steam_accounts,
        {"status": read_asf_status, "farming": read_asf_farming_status, "farming_queue": read_asf_farming_queue,
         "inventory": read_steam_inventory, "instance": read_asf_instance_status,
         "plugins": read_asf_plugins, "freepackages": read_freepackages_version,
         "freepackages_queue": read_freepackages_queue},
        history_path,
    )
    staging_factory = (lambda: PluginStaging(Path(каталог_проекта), trading_db=trading_db)) if каталог_проекта is not None else None
    subscriptions = PluginSubscriptions(staging_factory) if staging_factory is not None else None
    pricing_rules = PricingRuleStore(Path(каталог_проекта)) if каталог_проекта is not None else None
    server = создать_сервер(
        snapshot,
        access_token,
        библиотека_gengine=gengine_sources.library if gengine_sources is not None else None,
        хранилище_источников_gengine=gengine_sources,
        библиотека_littlefox=littlefox_sources.library if littlefox_sources is not None else None,
        хранилище_источников_littlefox=littlefox_sources,
        поставщик_заказов=load_dashboard_orders,
        поставщик_сводки_заказов=lambda: прочитать_сводку_заказов(trading_db),
        поставщик_плана_выдачи=load_delivery_plan,
        поставщик_истории_заказа=lambda platform, order_id, limit: прочитать_историю_заказа(
            trading_db, platform, order_id, лимит=limit
        ),
        ручной_склад=_manual_stock_dashboard(root, trading_db, products_path, рабочий_профиль),
        поставщик_каталога=lambda: load_catalog(products_path, missing_ok=рабочий_профиль is not None),
        поставщик_сверки_funpay=поставщик_сверки_заказа_funpay(root),
        сверка_связи_funpay_steam=link_funpay_steam if каталог_проекта is not None else None,
        предпросмотр_steam_playerok=preview_playerok_steam if каталог_проекта is not None else None,
        поставщик_проверки_аттестации_funpay=(поставщик_проверки_аттестации_funpay(
            root, FunPayReviewedBindings(Path(каталог_проекта))) if каталог_проекта is not None else None),
        поставщик_сверки_playerok=(
            поставщик_сверки_сделки_playerok(root, Path(каталог_проекта))
            if каталог_проекта is not None else None
        ),
        поставщик_цифровой_проверки=_digital_order_review(
            root, lambda: load_catalog(products_path, missing_ok=False),
            lambda product_id: прочитать_остаток_товара(trading_db, product_id)
        ).preview,
        хранилище_ручной_сверки=(
            DigitalReviewStaging(project=Path(каталог_проекта), root=root,
                                 read_catalog=lambda: load_catalog(products_path, missing_ok=False),
                                 read_stock=lambda product_id: прочитать_остаток_товара(trading_db, product_id),
                                 read_funpay=поставщик_сверки_заказа_funpay(root),
                                 read_playerok=(поставщик_сверки_сделки_playerok(root, Path(каталог_проекта))
                                                if каталог_проекта is not None else None))
            if каталог_проекта is not None else None
        ),
        редактор_товара_каталога=(
            CatalogProductEditor(products_path, Path(каталог_проекта) / "var" / "digital-binding-history")
            if каталог_проекта is not None else None
        ),
        редактор_сведений_товара=(
            CatalogBuyerDetailsEditor(products_path, Path(каталог_проекта) / "var" / "digital-binding-history")
            if каталог_проекта is not None else None
        ),
        редактор_активности_каталога=(
            CatalogActivityEditor(products_path, Path(каталог_проекта) / "var" / "digital-binding-history")
            if каталог_проекта is not None else None
        ),
        редактор_цифровых_привязок=(
            DigitalBindingEditor(products_path, Path(каталог_проекта) / "var" / "digital-binding-history")
            if каталог_проекта is not None else None
        ),
        поставщик_каталога_помощника=lambda: load_catalog(products_path) if products_path.is_file() else None,
        поставщик_базы_ответов=read_buyer_knowledge,
        поставщик_событий_проверки=lambda source, before: прочитать_события_на_проверке(trading_db, source, before),
        поставщик_событий_очереди=lambda source, before, state: прочитать_события_очереди(trading_db, source, before, state),
        поставщик_повтора_возврата=retry_refund if каталог_проекта is not None else None,
        поставщик_остановки=lambda: остановка_активна(root),
        поставщик_кандидата_funpay=lambda number: прочитать_кандидата_funpay(
            root, number, load_catalog(products_path)
        ),
        хранилище_faq=BuyerFaqStaging(каталог_проекта) if каталог_проекта is not None else None,
        поставщик_снимков_лотов=lambda: load_listing_snapshots(root / "listing_snapshots.json"),
        поставщик_лотов_playerok=read_playerok_listings,
        поставщик_наблюдений_лотов=(lambda keys: load_listing_observations(Path(каталог_проекта), keys)) if каталог_проекта is not None else None,
        сохранитель_наблюдений_лотов=(lambda snapshot, ids: save_listing_observations(Path(каталог_проекта), snapshot, ids)) if каталог_проекта is not None else None,
        поставщик_журнала_черновиков=(lambda identity: read_listing_drafts(Path(каталог_проекта), identity)) if каталог_проекта is not None else None,
        сохранитель_черновиков=(lambda preview, revision: save_listing_draft(Path(каталог_проекта), preview, revision)) if каталог_проекта is not None else None,
        хранилище_правил_цен=pricing_rules,
        хранилище_расписаний_цен=PricingScheduleStore(Path(каталог_проекта)) if каталог_проекта is not None else None,
        хранилище_предложений_цен=PricingProposalHistory(Path(каталог_проекта)) if каталог_проекта is not None else None,
        хранилище_правил_лотов=ListingRuleStore(Path(каталог_проекта)) if каталог_проекта is not None else None,
        резервирование_лотов=ListingBackupPanel(Path(каталог_проекта)) if каталог_проекта is not None else None,
        проверка_восстановления_магазина=restore_panel,
        хранилище_поставщиков=SupplierCatalogStaging(
            Path(каталог_проекта), supplier_sources.read, lambda: load_catalog(products_path),
            supplier_sources.names, supplier_sources.balance, supplier_sources.balance_names, supplier_sources.history,
            littlefox_sources=supplier_sources.littlefox_names
        ) if каталог_проекта is not None else None,
        поставщик_лотов_funpay=read_funpay_listings,
        локальный_ии=local_provider_from_environment(),
        хранилище_локального_ии=(
            LocalAISettings(Path(каталог_проекта))
            if каталог_проекта is not None and (Path(каталог_проекта) / "bot.py").is_file() else None
        ),
        поставщик_остатков_склада=lambda limit: прочитать_остатки_склада(
            trading_db, лимит=limit
        ),
        поставщик_действий_ядра=lambda limit: прочитать_последние_действия_ядра(trading_db, лимит=limit),
        поставщик_финансовой_сверки=lambda: read_financial_delivery_reconciliation(
            trading_db, load_financial_records(finance_path, missing_is_error=True)),
        поставщик_истории_склада=lambda limit: прочитать_историю_операций_склада(
            trading_db, лимит=limit
        ),
        поставщик_финансовых_записей=lambda: load_financial_records(finance_path),
        поставщик_расходов_магазина=lambda: load_financial_expenses(root / "financial_expenses.json"),
        поставщик_данных_оборачиваемости=lambda: load_turnover_inputs(root),
        поставщик_рынка=lambda limit: build_market_dashboard_snapshot(
            load_catalog(products_path), market_path, limit=limit
        ),
        поставщик_сравнения_цен=lambda limit, mode, margin, fees, supplier, change, product_id=None: build_platform_pricing_preview(
            select_pricing_products(load_catalog(products_path), product_id), market_path, mode=mode, margin=margin, sale_fees=fees,
            supplier_fee=supplier, max_change_percent=change, limit=limit,
            rules=pricing_rules.list() if pricing_rules else (),
        ),
        поставщик_предпросмотра_цен=lambda limit, mode, margin, sale_fee, supplier_fee, max_change: build_pricing_dashboard_snapshot(
            load_catalog(products_path),
            market_path,
            mode=mode,
            margin=margin,
            sale_fee=sale_fee,
            supplier_fee=supplier_fee,
            max_change_percent=max_change,
            limit=limit,
        ),
        поставщик_сравнения=lambda: build_supplier_comparison(
            load_supplier_candidates(supplier_candidates_path)
        ),
        поставщик_отчёта_поставщиков=lambda quantity: supplier_comparison_report(
            load_supplier_candidates(supplier_candidates_path), quantity
        ),
        поставщик_каталогового_отчёта=lambda quantity: catalog_supplier_report(
            mapping_store.effective(lambda: load_supplier_candidates(supplier_candidates_path)) if mapping_store else
            load_supplier_candidates(supplier_candidates_path), supplier_sources.read, quantity
        ),
        хранилище_сопоставлений=mapping_store,
        хранилище_аттестаций_funpay=FunPayReviewedBindings(Path(каталог_проекта)) if каталог_проекта is not None else None,
        хранилище_подтверждений_playerok=PlayerokReviewedQuantities(Path(каталог_проекта)) if каталог_проекта is not None else None,
        хранилище_количеств_лотов_playerok=PlayerokListingQuantities(Path(каталог_проекта)) if каталог_проекта is not None else None,
        поставщик_повтора_playerok=retry_playerok if каталог_проекта is not None else None,
        поставщик_журналов=lambda: read_local_logs(root),
        поставщик_аккаунтов_steam=load_steam_accounts,
        поставщик_исходных_профилей_steam=lambda: прочитать_профили_для_импорта(steam_accounts_path),
        хранилище_черновиков_steam=SteamProfileDraftStore(Path(каталог_проекта)) if каталог_проекта is not None else None,
        поставщик_привязки_steam=read_profile_binding,
        поставщик_резервов_steam=lambda owners: прочитать_резервы_профилей_steam(trading_db, owners),
        сохранитель_метаданных_аккаунта_steam=save_steam_account_metadata,
        поставщик_старых_меток_steam=steam_account_metadata.read_legacy,
        поставщик_инвентаря_steam=read_steam_inventory,
        поставщик_сверки_инвентаря_steam=reconcile_steam_inventory,
        поставщик_журнала_funpay_steam=lambda _name, binding: прочитать_журнал_funpay(
            funpay_orders_path, trading_db, binding["steam_id"],
        ),
        поставщик_истории_профиля_steam=lambda _name, binding, limit, before, review, attempts: прочитать_историю_профиля_steam(
            trading_db, binding["steam_id"], лимит=limit, до=before, только_проверка=review, попытки=attempts,
        ),
        поставщик_предпросмотра_перемещения_steam=preview_steam_inventory_move,
        поставщик_товаров_маршрута_steam=read_steam_route_products,
        сверка_импорта_склада_steam=reconcile_steam_stock_import,
        поставщик_свободных_наборов_steam=read_steam_listing_sets,
        поставщик_предпросмотра_маршрута_steam=read_steam_route_preview,
        поставщик_карты_steam=read_steam_mapping_summary,
        поставщик_наборов_steam=read_steam_set_summary,
        поставщик_статуса_asf=read_asf_status,
        поставщик_проверки_steamid_asf=check_asf_steam_identity,
        поставщик_сводки_фарма_asf=read_asf_farming_status,
        поставщик_экземпляра_asf=read_asf_instance_status,
        поставщик_удалённых_asf=удалённые_экземпляры_asf.list_public if удалённые_экземпляры_asf is not None else None,
        проверка_удалённого_asf=check_remote_instance if удалённые_экземпляры_asf is not None else None,
        проверка_профилей_удалённого_asf=(inspect_remote_profiles
            if callable(getattr(удалённые_экземпляры_asf, "inspect_instance", None)) else None),
        хранилище_удалённых_asf=remote_asf_store,
        поставщик_среды_dotnet=прочитать_состояние_dotnet,
        поставщик_установок_asf=read_asf_installations,
        поставщик_обновления_панели=lambda: preview_panel_update("playerok" if find_spec("PyPlayerokAPI") else "standard"),
        подготовщик_обновления_панели=(
            (lambda version, sha: подготовить_пакет_панели(version, sha))
            if каталог_проекта is not None else None
        ),
        поставщик_предпросмотра_asf=preview_asf_update,
        поставщик_сводки_журнала_asf=прочитать_сводку_последнего_журнала_asf,
        поставщик_плагинов_asf=read_asf_plugins,
        центр_команд_asf=command_center,
        проверка_отката_asf=(lambda reference, backup, name, version: {
            **rehearse_plugin_rollback(reference, backup, name, version, Path(каталог_проекта)),
            "режим": "изолированная папка",
        }) if каталог_проекта is not None else None,
        поставщик_индекса_чатов_funpay=read_funpay_chat_index,
        поставщик_чата_funpay=read_funpay_chat,
        поставщик_истории_продаж_funpay=read_funpay_sales,
        поставщик_истории_продаж_playerok=read_playerok_sales,
        поставщик_чата_playerok=read_playerok_inbox,
        поставщик_уведомлений_playerok=read_playerok_notification_summary,
        поставщик_манифестов=lambda: load_plugin_manifests(plugin_manifests_path),
        поставщик_установленных_модулей=lambda: прочитать_состояние_модулей(
            plugin_manager_db
        ),
        хранилище_модулей=staging_factory,
        подписки_модулей=subscriptions,
        режим_панели="local_read_only",
        рабочий_профиль=рабочий_профиль,
        управление_процессом_asf=управление_процессом_asf,
        порт=порт,
    )
    return server, access_token
