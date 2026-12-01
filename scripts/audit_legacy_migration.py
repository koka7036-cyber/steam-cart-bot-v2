"""Командная проверка legacy-файлов перед миграцией SQLite без записи."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from services.legacy_migration_audit import (
    ОшибкаИсточникаМиграции,
    проверить_playerok_структуру,
    проверить_структуры,
    прочитать_json_источник,
    сверить_со_sqlite_snapshot,
)


class ОшибкаАргументовКоманды(ValueError):
    """Введённые параметры CLI нельзя безопасно обработать."""


class _БезопасныйРазборщик(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ОшибкаАргументовКоманды("Неверные параметры команды")


def main() -> int:
    разборщик = _БезопасныйРазборщик(
        description="Проверить legacy ledger и Steam inventory cache без записи и импорта."
    )
    разборщик.add_argument("--orders", required=True, help="Явный путь к FunPay order ledger JSON")
    разборщик.add_argument("--inventory", required=True, help="Явный путь к Steam inventory cache JSON")
    разборщик.add_argument(
        "--playerok-orders", help="Дополнительный явный путь к Playerok order ledger JSON",
    )
    разборщик.add_argument(
        "--sqlite-snapshot", help="Явный путь к закрытой checkpointed SQLite-копии для read-only сверки",
    )
    try:
        аргументы = разборщик.parse_args()
    except ОшибкаАргументовКоманды:
        print(
            json.dumps({"ошибка": "Параметры команды заданы неверно."}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2

    try:
        заказы, метаданные_заказов = прочитать_json_источник(аргументы.orders, "orders")
        инвентарь, метаданные_инвентаря = прочитать_json_источник(аргументы.inventory, "inventory")
        if аргументы.playerok_orders is not None:
            playerok, метаданные_playerok = прочитать_json_источник(
                аргументы.playerok_orders, "playerok_orders",
            )
        else:
            playerok = None
            метаданные_playerok = None
    except ОшибкаИсточникаМиграции:
        print(
            json.dumps(
                {"ошибка": "Источник недоступен, повреждён или не прошёл безопасную проверку."},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2

    отчет = asdict(проверить_структуры(заказы, инвентарь))
    отчет["playerok"] = asdict(проверить_playerok_структуру(playerok)) if playerok is not None else {
        "готово_к_импорту": False,
        "всего_заказов": 0,
        "ожидающих_receipt": 0,
        "препятствия": ["источник_playerok_ledger_не_передан", "импорт_в_sqlite_не_реализован"],
    }
    отчет["источники"] = {
        "orders": asdict(метаданные_заказов),
        "inventory": asdict(метаданные_инвентаря),
    }
    if метаданные_playerok is not None:
        отчет["источники"]["playerok_orders"] = asdict(метаданные_playerok)
    if аргументы.sqlite_snapshot is not None:
        отчет["sqlite_snapshot"] = asdict(сверить_со_sqlite_snapshot(заказы, аргументы.sqlite_snapshot))
    print(json.dumps(отчет, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
