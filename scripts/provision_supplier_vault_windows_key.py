"""Добавить новую версию ключа Supplier Vault в Windows Credential Manager."""

from __future__ import annotations

import argparse
import sys

from services.supplier_delivery_vault import (
    ОшибкаКонфигурацииКлючей,
    запросить_и_добавить_windows_ключ,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Добавить существующий ключ Supplier Vault в Windows Credential Manager.",
    )
    parser.add_argument("--key-id", required=True, help="Идентификатор новой версии ключа")
    args = parser.parse_args(argv)
    try:
        запросить_и_добавить_windows_ключ(args.key_id)
    except ОшибкаКонфигурацииКлючей as exc:
        print(f"Ошибка настройки Supplier Vault: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print("Ошибка настройки Supplier Vault: не удалось сохранить ключ в системном хранилище", file=sys.stderr)
        return 2

    print(f"Версия ключа «{args.key_id}» сохранена и проверена в Windows Credential Manager.")
    print("Не забудьте отдельно настроить список версий и активный key ID для процесса бота.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
