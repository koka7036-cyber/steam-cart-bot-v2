"""Ручной backup/verify Supplier Vault keyring; по умолчанию ничего не запускает."""

from __future__ import annotations

import argparse
import getpass
import os
import stat
import sys
import warnings
from pathlib import Path

from services.supplier_delivery_vault import (
    ОшибкаКонфигурацииКлючей,
    настройка_keyring_из_windows_credential_manager,
    восстановить_windows_keyring,
    _создать_windows_credential_backend,
)
from services.supplier_keyring_backup import (
    МАКС_РАЗМЕР_АРХИВА,
    ОшибкаАрхиваKeyring,
    расшифровать_keyring,
    зашифровать_keyring,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Вручную создать, проверить или восстановить зашифрованный keyring поставщика.",
    )
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--backup", type=Path, metavar="ФАЙЛ", help="создать новый архив без перезаписи")
    actions.add_argument("--verify", type=Path, metavar="ФАЙЛ", help="проверить архив без записи credentials")
    actions.add_argument("--restore", type=Path, metavar="ФАЙЛ", help="восстановить отсутствующие версии ключей из архива")
    return parser


def _get_hidden_passphrase(prompt: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except getpass.GetPassWarning:
            raise ОшибкаАрхиваKeyring(
                "Безопасный скрытый ввод парольной фразы недоступен"
            ) from None


def _read_archive(path: Path) -> bytes:
    try:
        if path.is_symlink():
            raise ОшибкаАрхиваKeyring("Архив не должен быть символической ссылкой")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except ОшибкаАрхиваKeyring:
        raise
    except OSError:
        raise ОшибкаАрхиваKeyring("Не удалось открыть выбранный архив") from None

    try:
        with os.fdopen(descriptor, "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise ОшибкаАрхиваKeyring("Архив должен быть обычным файлом")
            if metadata.st_size > МАКС_РАЗМЕР_АРХИВА:
                raise ОшибкаАрхиваKeyring("Размер архива превышает допустимый")
            archive = source.read(МАКС_РАЗМЕР_АРХИВА + 1)
    except ОшибкаАрхиваKeyring:
        raise
    except OSError:
        raise ОшибкаАрхиваKeyring("Не удалось прочитать выбранный архив") from None
    if len(archive) > МАКС_РАЗМЕР_АРХИВА:
        raise ОшибкаАрхиваKeyring("Размер архива превышает допустимый")
    return archive


def _write_new_archive(path: Path, archive: bytes) -> None:
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ОшибкаАрхиваKeyring("Файл уже существует; перезапись запрещена") from None
    except OSError:
        raise ОшибкаАрхиваKeyring("Не удалось создать файл резервной копии") from None

    try:
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(archive)
            destination.flush()
            os.fsync(destination.fileno())
    except OSError:
        try:
            path.unlink()
        except OSError:
            pass
        raise ОшибкаАрхиваKeyring("Не удалось завершить запись зашифрованной копии") from None


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.backup is not None:
            if args.backup.exists() or args.backup.is_symlink():
                raise ОшибкаАрхиваKeyring("Файл уже существует; перезапись запрещена")
            keyring = настройка_keyring_из_windows_credential_manager()
            first = _get_hidden_passphrase("Введите парольную фразу backup (минимум 16 символов): ")
            second = _get_hidden_passphrase("Введите парольную фразу ещё раз: ")
            if first != second:
                raise ОшибкаАрхиваKeyring("Парольные фразы не совпадают")
            archive = зашифровать_keyring(keyring, first)
            _write_new_archive(args.backup, archive)
            print(f"Зашифрованная резервная копия создана; версий ключа: {len(keyring.ключи)}.")
            print("Храните файл и парольную фразу отдельно.")
            return 0

        archive = _read_archive(args.verify or args.restore)
        phrase = _get_hidden_passphrase("Введите парольную фразу архивной копии: ")
        keyring = расшифровать_keyring(archive, phrase)
        if args.restore is not None:
            backend = _создать_windows_credential_backend()
            report = восстановить_windows_keyring(keyring, backend=backend)
            print(
                "Восстановление завершено; добавлено версий ключа: "
                f"{report.добавлено}; уже существовало: {report.уже_существовало}."
            )
            return 0
        print(f"Архив проверен; версий ключа: {len(keyring.ключи)}.")
        print("Проверка не записывала credentials и не меняла окружение.")
        return 0
    except (ОшибкаАрхиваKeyring, ОшибкаКонфигурацииКлючей) as exc:
        print(f"Ошибка backup keyring: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print("Ошибка backup keyring: действие не завершено; подробности скрыты.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
