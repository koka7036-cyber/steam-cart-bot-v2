"""Агрегированный read-only аудит legacy поставок SQLite."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from services.legacy_migration_audit import аудировать_legacy_поставки


class _БезопасныйРазборщик(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError("Неверные параметры команды")


def main(argv: list[str] | None = None) -> int:
    parser = _БезопасныйРазборщик(
        description="Проверить агрегированное состояние legacy поставок без записи и раскрытия ID."
    )
    parser.add_argument(
        "--sqlite-snapshot", required=True,
        help="Явный путь к закрытой SQLite-копии без WAL/SHM",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError:
        print(json.dumps({"ошибка": "Параметры команды заданы неверно."}, ensure_ascii=False), file=sys.stderr)
        return 2

    report = аудировать_legacy_поставки(args.sqlite_snapshot)
    print(json.dumps(asdict(report), ensure_ascii=False, sort_keys=True, indent=2))
    return 0 if report.проверено else 2


if __name__ == "__main__":
    raise SystemExit(main())
