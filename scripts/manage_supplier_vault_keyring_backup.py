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
from services.supplier_systemd_credentials import настройка_keyring_из_systemd_credentials
from services.supplier_systemd_recovery import (
    ОшибкаSystemdRecovery,
    создать_зашифрованный_systemd_credential,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Вручную создать, проверить или восстановить зашифрованный keyring поставщика.",
    )
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--backup", type=Path, metavar="ФАЙЛ", help="создать новый архив без перезаписи")
    actions.add_argument("--verify", type=Path, metavar="ФАЙЛ", help="проверить архив без записи credentials")
    actions.add_argument("--restore", type=Path, metavar="ФАЙЛ", help="восстановить отсутствующие версии ключей из архива")
    actions.add_argument("--restore-systemd", type=Path, metavar="ФАЙЛ", help="подготовить новый зашифрованный systemd credential")
    parser.add_argument("--backup-source", choices=("windows", "systemd"), help="источник ключей для --backup, по умолчанию windows")
    parser.add_argument("--credential-output", type=Path, help="новый файл credential вне проекта")
    parser.add_argument("--systemd-scope", choices=("system", "user"), help="область credential")
    parser.add_argument("--systemd-key", choices=("host", "host+tpm2"), help="способ защиты ключом системы")
    return parser


def _systemd_available() -> bool:
    return sys.platform == "linux"


def _validate_systemd_output(path: Path) -> None:
    from runtime.backup_recovery_proof import _plain_path

    try:
        _plain_path(path)
        project = Path(__file__).resolve().parents[1]
        if path == project or project in path.parents:
            raise ОшибкаSystemdRecovery("Файл credential должен находиться вне проекта.")
        if path.exists() or path.is_symlink():
            raise ОшибкаSystemdRecovery("Файл уже существует; перезапись запрещена.")
        parent = path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise ОшибкаSystemdRecovery("Нужна приватная папка владельца без записи для других.")
    except ОшибкаSystemdRecovery:
        raise
    except (OSError, ValueError, AttributeError):
        raise ОшибкаSystemdRecovery("Путь credential должен быть абсолютным и без ссылок.") from None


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
    parser = _parser()
    args = parser.parse_args(argv)
    if args.backup_source is not None and args.backup is None:
        parser.error("--backup-source требует --backup")
    systemd_options = (args.credential_output, args.systemd_scope, args.systemd_key)
    if args.restore_systemd is not None:
        if any(value is None for value in systemd_options):
            parser.error("--restore-systemd требует --credential-output, --systemd-scope и --systemd-key")
    elif any(value is not None for value in systemd_options):
        parser.error("Параметры credential требуют --restore-systemd")
    try:
        if (args.backup_source == "systemd" or args.restore_systemd is not None) and not _systemd_available():
            raise ОшибкаSystemdRecovery("Источник и восстановление systemd доступны только на Linux.")
        if args.backup is not None:
            if args.backup.exists() or args.backup.is_symlink():
                raise ОшибкаАрхиваKeyring("Файл уже существует; перезапись запрещена")
            keyring = (настройка_keyring_из_systemd_credentials() if args.backup_source == "systemd"
                       else настройка_keyring_из_windows_credential_manager())
            first = _get_hidden_passphrase("Введите парольную фразу backup (минимум 16 символов): ")
            second = _get_hidden_passphrase("Введите парольную фразу ещё раз: ")
            if first != second:
                raise ОшибкаАрхиваKeyring("Парольные фразы не совпадают")
            archive = зашифровать_keyring(keyring, first)
            _write_new_archive(args.backup, archive)
            print(f"Зашифрованная резервная копия создана; версий ключа: {len(keyring.ключи)}.")
            print("Храните файл и парольную фразу отдельно.")
            return 0

        if args.restore_systemd is not None:
            _validate_systemd_output(args.credential_output)
        archive = _read_archive(args.verify or args.restore or args.restore_systemd)
        phrase = _get_hidden_passphrase("Введите парольную фразу архивной копии: ")
        keyring = расшифровать_keyring(archive, phrase)
        if args.restore_systemd is not None:
            encrypted = создать_зашифрованный_systemd_credential(
                keyring, scope=args.systemd_scope, key_policy=args.systemd_key,
            )
            _write_new_archive(args.credential_output, encrypted)
            print(f"Зашифрованный credential подготовлен и проверен; версий ключа: {len(keyring.ключи)}.")
            print("Службы и окружение не изменялись.")
            return 0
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
    except (ОшибкаАрхиваKeyring, ОшибкаКонфигурацииКлючей, ОшибкаSystemdRecovery) as exc:
        print(f"Ошибка backup keyring: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print("Ошибка backup keyring: действие не завершено; подробности скрыты.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
