"""Командная проверка legacy-файлов перед миграцией SQLite без записи."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from services.legacy_migration_audit import (
    ОшибкаИсточникаМиграции,
    проверить_структуры,
    прочитать_json_источник,
    сверить_склад_со_sqlite_snapshot,
)
from services.legacy_migration_rehearsal import репетировать_миграцию


class ОшибкаАргументовКоманды(ValueError):
    """Введённые параметры CLI нельзя безопасно обработать."""


class _БезопасныйРазборщик(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ОшибкаАргументовКоманды("Неверные параметры команды")


def _пути_совпадают(first: str, second: str) -> bool:
    try:
        return Path(first).expanduser().resolve(strict=False) == Path(second).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, TypeError, ValueError):
        return True


def main() -> int:
    разборщик = _БезопасныйРазборщик(
        description="Проверить структуру FunPay ledger и Steam inventory cache без записи и импорта."
    )
    разборщик.add_argument("--orders", required=True, help="Явный путь к FunPay order ledger JSON")
    разборщик.add_argument("--inventory", required=True, help="Явный путь к Steam inventory cache JSON")
    разборщик.add_argument(
        "--sqlite-snapshot", help="Закрытая SQLite-копия без WAL/SHM для read-only сверки",
    )
    разборщик.add_argument(
        "--asset-unit-map", help="JSON с явной картой asset_to_unit для read-only сверки",
    )
    разборщик.add_argument(
        "--migration-map", help="JSON с полными явными связями для временной SQLite-репетиции",
    )
    разборщик.add_argument(
        "--staging-output", help="Новый SQLite staging-файл (требует явного подтверждения)",
    )
    разборщик.add_argument(
        "--staging-confirmed", action="store_true",
        help="Подтвердить сохранение проверенной базы в новый staging-файл",
    )
    try:
        аргументы = разборщик.parse_args()
    except ОшибкаАргументовКоманды:
        print(
            json.dumps({"ошибка": "Параметры команды заданы неверно."}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2

    if bool(аргументы.sqlite_snapshot) != bool(аргументы.asset_unit_map):
        print(
            json.dumps(
                {"ошибка": "--sqlite-snapshot и --asset-unit-map нужно задавать вместе."},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2

    has_staging_output = аргументы.staging_output is not None
    if has_staging_output != аргументы.staging_confirmed:
        print(
            json.dumps(
                {"ошибка": "--staging-output и --staging-confirmed нужно задавать вместе."},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    if has_staging_output and not аргументы.migration_map:
        print(
            json.dumps(
                {"ошибка": "--staging-output требует явную --migration-map."},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    if has_staging_output:
        input_paths = (
            аргументы.orders,
            аргументы.inventory,
            аргументы.sqlite_snapshot,
            аргументы.asset_unit_map,
            аргументы.migration_map,
        )
        if any(
            input_path is not None
            and _пути_совпадают(аргументы.staging_output, input_path)
            for input_path in input_paths
        ):
            print(
                json.dumps(
                    {"ошибка": "Путь staging-файла не может совпадать с путем источника."},
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 2

    try:
        заказы, метаданные_заказов = прочитать_json_источник(аргументы.orders, "orders")
        инвентарь, метаданные_инвентаря = прочитать_json_источник(аргументы.inventory, "inventory")
        if аргументы.asset_unit_map:
            карта, метаданные_карты = прочитать_json_источник(
                аргументы.asset_unit_map, "asset_unit_map",
            )
        else:
            карта = None
            метаданные_карты = None
        if аргументы.migration_map:
            карта_миграции, метаданные_карты_миграции = прочитать_json_источник(
                аргументы.migration_map, "migration_map",
            )
        else:
            карта_миграции = None
            метаданные_карты_миграции = None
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
    if карта is not None:
        отчет["сверка_sqlite"] = asdict(сверить_склад_со_sqlite_snapshot(
            заказы, инвентарь, карта, аргументы.sqlite_snapshot,
        ))
        отчет["источники"]["asset_unit_map"] = asdict(метаданные_карты)
    if карта_миграции is not None:
        if has_staging_output:
            rehearsal_report = репетировать_миграцию(
                заказы, инвентарь, карта_миграции,
                staging_output=аргументы.staging_output,
                staging_confirmed=True,
            )
        else:
            rehearsal_report = репетировать_миграцию(заказы, инвентарь, карта_миграции)
        отчет["репетиция_sqlite"] = asdict(rehearsal_report)
        отчет["источники"]["migration_map"] = asdict(метаданные_карты_миграции)
    print(json.dumps(отчет, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
