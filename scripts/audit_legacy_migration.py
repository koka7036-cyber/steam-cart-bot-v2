"""Командная проверка legacy-файлов перед миграцией SQLite без записи."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from services.legacy_migration_audit import (
    ОшибкаИсточникаМиграции,
    проверить_структуры,
    прочитать_json_источник,
)


class ОшибкаАргументовКоманды(ValueError):
    """Введённые параметры CLI нельзя безопасно обработать."""


class _БезопасныйРазборщик(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ОшибкаАргументовКоманды("Неверные параметры команды")


def main() -> int:
    разборщик = _БезопасныйРазборщик(
        description="Проверить структуру FunPay ledger и Steam inventory cache без записи и импорта."
    )
    разборщик.add_argument("--orders", required=True, help="Явный путь к FunPay order ledger JSON")
    разборщик.add_argument("--inventory", required=True, help="Явный путь к Steam inventory cache JSON")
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
    отчет["источники"] = {
        "orders": asdict(метаданные_заказов),
        "inventory": asdict(метаданные_инвентаря),
    }
    print(json.dumps(отчет, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
