"""Standalone read-only dashboard backed by an explicit local data directory."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from financial_preview import load_financial_records
from dashboard_logs import read_local_logs
from market_preview import build_market_dashboard_snapshot
from pricing_dashboard import build_pricing_dashboard_snapshot
from product_catalog import load_catalog
from local_system_status import компоненты_локальной_инфраструктуры
from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    прочитать_остатки_склада,
    прочитать_снимки_заказов,
    прочитать_сводку_склада,
)
from system_status import КомпонентСостояния, Состояние, собрать_снимок
from web_dashboard import создать_сервер


def создать_локальный_сервер(
    каталог_данных: str | Path,
    *,
    порт: int = 8765,
    токен: str | None = None,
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

    def snapshot():
        backup_component, _ = компоненты_локальной_инфраструктуры(
            backup_directory=os.getenv("CARDBOT_BACKUP_DIR"),
            update_recovery_marker=None,
        )
        try:
            warehouse = прочитать_сводку_склада(trading_db)
            warehouse_error = False
        except ОшибкаЧтенияСводкиСклада:
            warehouse = None
            warehouse_error = True
        components = [
            КомпонентСостояния(
                "Режим панели", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                подробности="Standalone read-only. Торговые службы и площадки не запускаются.",
            ),
            КомпонентСостояния(
                "Telegram-бот", Состояние.НЕИЗВЕСТНО,
                подробности="Панель не запускает и не проверяет процесс бота.",
            ),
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
            backup_component,
        ]
        return собрать_снимок(components, сводка_склада_ядра=warehouse)

    server = создать_сервер(
        snapshot,
        access_token,
        поставщик_заказов=lambda limit, platform, state: прочитать_снимки_заказов(
            trading_db, лимит=limit, площадка=platform, состояние=state
        ),
        поставщик_каталога=lambda: load_catalog(products_path),
        поставщик_остатков_склада=lambda limit: прочитать_остатки_склада(
            trading_db, лимит=limit
        ),
        поставщик_финансовых_записей=lambda: load_financial_records(finance_path),
        поставщик_рынка=lambda limit: build_market_dashboard_snapshot(
            load_catalog(products_path), market_path, limit=limit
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
        поставщик_журналов=lambda: read_local_logs(root),
        режим_панели="local_read_only",
        порт=порт,
    )
    return server, access_token
