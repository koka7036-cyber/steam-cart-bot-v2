"""Явный запуск локального планировщика расчётов цен без публикации."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import secrets
import sqlite3
import sys
import time

from platform_pricing_preview import build_platform_pricing_preview, select_pricing_products
from product_catalog import load_catalog
from services.platform_pricing_http import parse_product_filter, parse_query
from services.pricing_rules import PricingRuleStore
from services.pricing_schedule import PricingScheduleStore
from services.pricing_schedule_runner import run_due


def _local_directory(value):
    path = Path(value).expanduser()
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("Требуется локальная папка")
    path = path.resolve(strict=True)
    if not path.is_dir() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Требуется локальная папка")
    return path


def make_local_preview(data_dir, project_dir):
    """Создать функцию чтения каталога, истории рынка и локальных правил."""
    data_dir = _local_directory(data_dir)
    project_dir = _local_directory(project_dir)
    rules = PricingRuleStore(project_dir)

    def preview(query):
        limit, mode, margin, fees, supplier, change = parse_query(query)
        product_id = parse_product_filter(query)
        products = select_pricing_products(load_catalog(data_dir / "products.json", missing_ok=False), product_id)
        return build_platform_pricing_preview(
            products, data_dir / "market_history.json", mode=mode, margin=margin,
            sale_fees=fees, supplier_fee=supplier, max_change_percent=change,
            limit=limit, rules=rules.list(),
        )

    return preview


def main(argv=None):
    parser = argparse.ArgumentParser(description="Локальный планировщик пробных цен. Публикация отключена.")
    parser.add_argument("--project-dir", required=True, help="Каталог проекта для журнала и правил")
    parser.add_argument("--data-dir", required=True, help="Каталог локального каталога и истории рынка")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true", help="Проверить один срок и завершиться")
    mode.add_argument("--loop", action="store_true", help="Проверять сроки до остановки Ctrl+C")
    parser.add_argument("--poll-seconds", type=int, default=10, help="Интервал проверки от 1 до 60 секунд")
    args = parser.parse_args(argv)
    if not 1 <= args.poll_seconds <= 60:
        parser.error("--poll-seconds должен быть от 1 до 60")
    try:
        project = _local_directory(args.project_dir)
        preview = make_local_preview(args.data_dir, project)
        store = PricingScheduleStore(project)
        worker_id = secrets.token_hex(16) if args.loop else None
        warned = False

        def heartbeat(stopped=False):
            nonlocal warned
            if worker_id is not None:
                try:
                    store.worker_heartbeat(worker_id, args.poll_seconds, stopped=stopped)
                except (OSError, ValueError, sqlite3.Error):
                    if not warned:
                        print("Не удалось записать сигнал состояния планировщика.", file=sys.stderr)
                        warned = True

        try:
            while True:
                heartbeat()
                result = run_due(store, preview)
                if result is not None:
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                if args.once:
                    return 0 if result is None or result["status"] == "completed" else 1
                heartbeat()
                time.sleep(args.poll_seconds)
        finally:
            heartbeat(stopped=True)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        print("Планировщик недоступен. Проверьте локальные каталоги и журнал.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
