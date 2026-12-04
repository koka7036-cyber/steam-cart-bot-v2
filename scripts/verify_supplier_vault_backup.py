"""Read-only preflight зашифрованного snapshot поставок."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

from services.sqlite_trading_store import (
    ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ,
    SQLiteТорговоеХранилище,
)
from services.supplier_delivery_vault import (
    ЗашифрованноеХранилищеВыдачи,
    настройка_keyring_из_окружения,
)


_МАКС_РАЗМЕР_SNAPSHOT = 128 * 1024 * 1024


class _БезопасныйРазборщик(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError("Неверные параметры команды")


class _ОшибкаПроверки(RuntimeError):
    pass


def _проверить_файл(path: Path) -> Path:
    if path.is_symlink() or not path.is_file():
        raise _ОшибкаПроверки("Не удалось прочитать закрытый снимок SQLite.")
    resolved = path.resolve(strict=True)
    if resolved.stat().st_size <= 0 or resolved.stat().st_size > _МАКС_РАЗМЕР_SNAPSHOT:
        raise _ОшибкаПроверки("Размер снимка SQLite вне допустимого диапазона.")
    if any(Path(f"{resolved}{suffix}").exists() for suffix in ("-wal", "-shm", "-journal")):
        raise _ОшибкаПроверки("Снимок должен быть закрытым и без WAL/SHM/journal.")
    return resolved


def _проверить_структуру_snapshot(path: Path) -> None:
    uri = f"{path.as_uri()}?mode=ro&immutable=1"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise _ОшибкаПроверки(
                    "Поддерживается только текущая версия схемы SQLite.",
                )
            integrity = connection.execute("PRAGMA integrity_check").fetchall()
            if len(integrity) != 1 or integrity[0][0] != "ok":
                raise _ОшибкаПроверки("Проверка целостности SQLite не пройдена.")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise _ОшибкаПроверки("Проверка ссылок SQLite не пройдена.")
    except _ОшибкаПроверки:
        raise
    except Exception:
        raise _ОшибкаПроверки("Не удалось проверить структуру снимка SQLite.") from None


def main(argv: list[str] | None = None) -> int:
    parser = _БезопасныйРазборщик(
        description="Проверить резервную копию зашифрованных поставок без раскрытия кодов.",
    )
    parser.add_argument(
        "--sqlite-snapshot", required=True,
        help="Явный путь к закрытой копии SQLite schema v11 без WAL/SHM/journal",
    )
    try:
        args = parser.parse_args(argv)
    except ValueError:
        print(json.dumps({
            "проверено": False,
            "ошибка": "Параметры команды заданы неверно.",
        }, ensure_ascii=False), file=sys.stderr)
        return 2

    try:
        snapshot = _проверить_файл(Path(args.sqlite_snapshot).expanduser())
        keyring = настройка_keyring_из_окружения(os.environ)
        with tempfile.TemporaryDirectory(prefix="supplier-vault-check-") as temporary:
            working_copy = Path(temporary) / "snapshot.sqlite3"
            shutil.copyfile(snapshot, working_copy)
            _проверить_структуру_snapshot(working_copy)
            store = SQLiteТорговоеХранилище(working_copy)
            if not store.проверить_целостность().здорово:
                raise _ОшибкаПроверки("Структурная целостность торгового склада не подтверждена.")
            vault = ЗашифрованноеХранилищеВыдачи(
                store,
                keyring=keyring.ключи,
                текущий_ключ_id=keyring.текущий_ключ_id,
                проверить_доступ=lambda *_args: False,
            )
            if not vault.проверить_ключи_для_восстановления().готово:
                raise _ОшибкаПроверки("Не все необходимые версии ключей доступны.")
            checked = vault.проверить_целостность_всех_поставок()
            print(json.dumps({
                "проверено": True,
                "зашифрованных_поставок": checked,
                "проверено_поставок": checked,
                "ошибок": 0,
            }, ensure_ascii=False, sort_keys=True))
            return 0
    except _ОшибкаПроверки as exc:
        message = str(exc)
    except Exception:
        message = "Криптографическая целостность не подтверждена."

    print(json.dumps({
        "проверено": False,
        "ошибка": message,
    }, ensure_ascii=False, sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
