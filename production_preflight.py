"""Read-only deployment and runtime preflight; never imports the bot or SDKs."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Callable, Mapping

from delivery_reconciliation import RECONCILIATION_REQUIRED_STATUSES, requires_order_reconciliation
from offline_recovery import diagnose_data_directory
from shared_storage_lock import InterProcessFileLock, SharedDataLockError
from steam_accounts import normalize_accounts_state, account_session_path, cookie_steam_id


REQUIRED_RUNTIME_FILES = (
    "admin_migration.py",
    "bot.py",
    "asset_release.py",
    "asset_release_transactions.py",
    "delivery_lifecycle.py",
    "delivery_reconciliation.py",
    "funpay_orders.py",
    "gengine_supplier.py",
    "littlefox_supplier.py",
    "offline_recovery.py",
    "operation_guard.py",
    "order_parser.py",
    "playerok_monitor.py",
    "playerok_orders.py",
    "production_preflight.py",
    "runtime_paths.py",
    "sales_analytics.py",
    "shared_storage_lock.py",
    "steam_guard.py",
    "steam_accounts.py",
    "steam_inventory.py",
    "requirements.txt",
    "requirements-playerok.txt",
    "start.bat",
    "run_bot.ps1",
    "update_bot.ps1",
)
REQUIRED_PACKAGES = {
    "requests": "requests",
    "rsa": "rsa",
    "pyTelegramBotAPI": "telebot",
}
SECRET_ENV_VARS = (
    "TG_TOKEN", "STEAM_PASSWORD", "PLAYEROK_TOKEN", "LITTLEFOX_API_KEY", "GENGINE_API_KEY"
)
PRODUCTION_ENV_VARS = (
    "TG_TOKEN",
    "TG_ADMIN_ID",
    "STEAM_ID",
    "STEAM_LOGIN",
)
UNRESOLVED_VOUCHER_STATES = RECONCILIATION_REQUIRED_STATUSES | {"sent", "unknown"}
_STATUSES = ("PASS", "WARN", "FAIL")


def _check(
    name: str,
    status: str,
    observed: str,
    why: str,
    fix: str,
    *,
    manual_intervention: bool = False,
) -> dict[str, object]:
    if status not in _STATUSES:
        raise ValueError(f"Unknown preflight status: {status}")
    return {
        "check": name,
        "status": status,
        "observed": observed,
        "why": why,
        "fix": fix,
        "manual_intervention": manual_intervention,
    }


def _safe_dependency_check(
    module_name: str, finder: Callable[[str], object]
) -> bool:
    try:
        return finder(module_name) is not None
    except (ImportError, ValueError, OSError):
        return False


def _read_json_object(path: Path) -> dict | None:
    if path.is_symlink():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _pending_delivery_summary(data_dir: Path) -> tuple[int, dict[str, int]] | None:
    ledger = _read_json_object(data_dir / "funpay_orders.json")
    database = _read_json_object(data_dir / "vouchers.json")
    if ledger is None or database is None:
        return None
    orders = ledger.get("orders")
    vouchers = database.get("vouchers")
    if not isinstance(orders, dict) or not isinstance(vouchers, dict):
        return None
    by_kind: dict[str, int] = {}
    for record in orders.values():
        if isinstance(record, dict) and requires_order_reconciliation(record):
            status = str(record.get("status") or "unknown")
            by_kind[status] = by_kind.get(status, 0) + 1
    for voucher in vouchers.values():
        if isinstance(voucher, dict):
            state = str(voucher.get("delivery_state") or "unknown").lower()
            if state in UNRESOLVED_VOUCHER_STATES:
                key = f"voucher:{state}"
                by_kind[key] = by_kind.get(key, 0) + 1
    return sum(by_kind.values()), by_kind


def _pending_delivery_count(data_dir: Path) -> int | None:
    summary = _pending_delivery_summary(data_dir)
    return None if summary is None else summary[0]


def run_preflight(
    project_root: str | os.PathLike[str],
    data_dir: str | os.PathLike[str],
    *,
    profile: str,
    environ: Mapping[str, str] | None = None,
    dependency_finder: Callable[[str], object] = importlib.util.find_spec,
    python_version: tuple[int, int] | None = None,
) -> dict[str, object]:
    """Return sanitized PASS/WARN/FAIL checks without network access or writes."""
    env = os.environ if environ is None else environ
    root = Path(project_root).expanduser().resolve()
    runtime_input = Path(data_dir).expanduser()
    runtime_is_link = runtime_input.is_symlink()
    runtime = runtime_input.resolve()
    version = sys.version_info[:2] if python_version is None else python_version
    checks: list[dict[str, object]] = []

    checks.append(
        _check(
            "python_version",
            "PASS" if version >= (3, 11) else "FAIL",
            f"{version[0]}.{version[1]}",
            "Проект и CI используют Python 3.11 или новее.",
            "Установить Python 3.11+ и повторить диагностику.",
            manual_intervention=version < (3, 11),
        )
    )

    missing_files = [name for name in REQUIRED_RUNTIME_FILES if not (root / name).is_file()]
    checks.append(
        _check(
            "runtime_files",
            "FAIL" if missing_files else "PASS",
            "Отсутствуют обязательные файлы." if missing_files else "Все обязательные runtime-файлы присутствуют.",
            "Отсутствующие компоненты могут нарушить запуск и восстановление.",
            "Восстановить файлы из проверенной поставки; не копировать файлы поверх локальных изменений.",
            manual_intervention=bool(missing_files),
        )
    )

    missing_packages = [
        package
        for package, module in REQUIRED_PACKAGES.items()
        if not _safe_dependency_check(module, dependency_finder)
    ]
    checks.append(
        _check(
            "required_dependencies",
            "FAIL" if missing_packages else "PASS",
            (
                "Не найдены: " + ", ".join(missing_packages)
                if missing_packages
                else "Обязательные Python-зависимости найдены."
            ),
            "Без обязательных библиотек runtime не может работать штатно.",
            "Установить зависимости из requirements.txt вручную в целевом окружении.",
            manual_intervention=bool(missing_packages),
        )
    )
    playerok_available = _safe_dependency_check("PyPlayerokAPI", dependency_finder)
    checks.append(
        _check(
            "optional_playerok_dependency",
            "PASS" if playerok_available else "WARN",
            (
                "Optional Playerok SDK найден."
                if playerok_available
                else "Optional Playerok SDK отсутствует."
            ),
            "SDK нужен только при отдельном opt-in для Playerok monitor.",
            "Для использования Playerok вручную установить requirements-playerok.txt; иначе оставить отсутствующим.",
        )
    )

    raw_mode = env.get("CARD_BOT_MODE")
    valid_mode = raw_mode in {"test", "production"}
    checks.append(
        _check(
            "operation_mode",
            "PASS" if valid_mode and raw_mode == profile else "FAIL",
            (
                f"Настроенный профиль соответствует выбранному: {profile}."
                if valid_mode and raw_mode == profile
                else "Профиль отсутствует, некорректен или не совпадает с выбранным."
            ),
            "Внешние действия разрешает только точное значение production; ошибка конфигурации fail-closed.",
            f"Явно задать CARD_BOT_MODE={profile} только после проверки целевого окружения.",
            manual_intervention=not (valid_mode and raw_mode == profile),
        )
    )
    admin_raw = env.get("TG_ADMIN_ID", "")
    admin_valid = isinstance(admin_raw, str) and re.fullmatch(r"[1-9][0-9]*", admin_raw) is not None
    checks.append(
        _check(
            "telegram_admin_configuration",
            "PASS" if admin_valid else ("FAIL" if profile == "production" else "WARN"),
            "Положительный TG_ADMIN_ID задан." if admin_valid else "TG_ADMIN_ID отсутствует или некорректен.",
            "Без фиксированного владельца нельзя безопасно инициализировать административный доступ.",
            "Задать заранее проверенный Telegram user ID; не назначать администратора по первому обращению.",
            manual_intervention=not admin_valid,
        )
    )

    required_env = PRODUCTION_ENV_VARS if profile == "production" else ("TG_ADMIN_ID",)
    missing_env = [key for key in required_env if not str(env.get(key, "")).strip()]
    checks.append(
        _check(
            "required_environment",
            "FAIL" if missing_env and profile == "production" else ("WARN" if missing_env else "PASS"),
            (
                "Не заданы: " + ", ".join(missing_env)
                if missing_env
                else "Обязательные для выбранного профиля переменные заданы."
            ),
            "Отсутствующие production credentials блокируют нужные интеграции.",
            "Настроить отсутствующие значения в защищённом окружении; не передавать их в отчёт.",
            manual_intervention=bool(missing_env),
        )
    )
    steam_id = str(env.get("STEAM_ID", "")).strip()
    checks.append(
        _check(
            "steam_account_configuration",
            "PASS" if re.fullmatch(r"[0-9]{17}", steam_id) else ("FAIL" if profile == "production" else "WARN"),
            "SteamID64 задан корректно."
            if re.fullmatch(r"[0-9]{17}", steam_id)
            else "SteamID64 отсутствует или имеет некорректный формат.",
            "Steam inventory и выдача привязаны к настроенному Steam-аккаунту.",
            "Проверить SteamID64 вручную; Preflight не аутентифицируется в Steam.",
            manual_intervention=not bool(re.fullmatch(r"[0-9]{17}", steam_id)),
        )
    )
    # Deliberately report presence only; never include credential values.
    secret_presence = [
        f"{key}={'задан' if str(env.get(key, '')).strip() else 'не задан'}"
        for key in SECRET_ENV_VARS
    ]
    checks.append(
        _check(
            "secret_redaction",
            "PASS",
            "Проверяется только наличие секретных переменных: " + ", ".join(secret_presence) + ".",
            "Значения секретов не должны попадать в диагностический вывод.",
            "Не публиковать окружение или локальные файлы с секретами.",
        )
    )

    runtime_accessible = (
        not runtime_is_link
        and runtime.is_dir()
        and os.access(runtime, os.R_OK | os.X_OK)
    )
    checks.append(
        _check(
            "runtime_directory",
            "PASS" if runtime_accessible else "FAIL",
            "Каталог данных существует и доступен для чтения."
            if runtime_accessible
            else "Каталог данных отсутствует или недоступен.",
            "Без выбранного runtime-каталога нельзя безопасно проверить хранилища.",
            "Указать существующий CARDBOT_DATA_DIR/каталог данных и проверить права вручную.",
            manual_intervention=not runtime_accessible,
        )
    )
    runtime_writable = runtime_accessible and os.access(runtime, os.W_OK)
    checks.append(
        _check(
            "runtime_directory_writable",
            "PASS" if runtime_writable else "FAIL",
            "Каталог данных доступен для записи."
            if runtime_writable
            else "Каталог данных не существует, является ссылкой или недоступен для записи.",
            "Рабочие операции требуют записи ledger, резервов и журналов.",
            "Проверить ACL/права на каталоге данных вручную; Preflight не создаёт пробные файлы.",
            manual_intervention=not runtime_writable,
        )
    )
    saved_database = (
        _read_json_object(runtime / "vouchers.json") if runtime_accessible else None
    )
    saved_admin = saved_database.get("admin_id") if saved_database is not None else None
    if saved_admin is None:
        admin_alignment_status = "WARN" if profile == "test" else "FAIL"
        admin_alignment_observed = "Сохранённый admin_id отсутствует."
    elif (
        not isinstance(saved_admin, int)
        or isinstance(saved_admin, bool)
        or not admin_valid
    ):
        admin_alignment_status = "FAIL"
        admin_alignment_observed = "Сохранённый admin_id или TG_ADMIN_ID некорректен."
    elif saved_admin != int(admin_raw):
        admin_alignment_status = "FAIL"
        admin_alignment_observed = "Сохранённый admin_id не совпадает с TG_ADMIN_ID."
    else:
        admin_alignment_status = "PASS"
        admin_alignment_observed = "Сохранённый admin_id соответствует TG_ADMIN_ID."
    checks.append(
        _check(
            "saved_admin_alignment",
            admin_alignment_status,
            admin_alignment_observed,
            "Несовпадение означает, что сохранённый владелец и настроенный владелец различаются; Preflight не может подтвердить полномочия.",
            "Не менять владельца автоматически; остановиться и выполнить документированную ручную сверку/миграцию.",
            manual_intervention=admin_alignment_status != "PASS",
        )
    )

    config = None
    config_path = runtime / "funpay_config.json"
    if runtime_accessible and config_path.exists():
        config = _read_json_object(config_path)
        configured = (
            config is not None
            and isinstance(config.get("golden_key"), str)
            and bool(config["golden_key"].strip())
        )
        config_status = (
            "FAIL" if config is None else "PASS" if configured else ("WARN" if profile == "test" else "FAIL")
        )
        config_observed = (
            "FunPay config корректен; golden_key задан."
            if configured
            else "FunPay config повреждён."
            if config is None
            else "FunPay golden_key отсутствует."
        )
    else:
        config_status = "WARN" if profile == "test" else "FAIL"
        config_observed = (
            "Runtime-каталог недоступен для проверки FunPay config."
            if not runtime_accessible
            else "FunPay config отсутствует."
        )
    checks.append(
        _check(
            "funpay_configuration",
            config_status,
            config_observed,
            "FunPay интеграция требует локальную конфигурацию; тестовому профилю она не нужна.",
            "Проверить/создать конфигурацию вручную в отдельной среде; не пересоздавать повреждённый файл автоматически.",
            manual_intervention=config_status != "PASS",
        )
    )
    if config is not None:
        auto_raise = config.get("auto_raise_funpay") is True
        legacy_delivery = config.get("auto_delivery_funpay") is True
        checks.append(
            _check(
                "funpay_automation_flags",
                "WARN" if auto_raise or legacy_delivery else "PASS",
                ("Автоподнятие лотов разрешено в production." if auto_raise else "Автоподнятие лотов выключено.")
                + (" В конфигурации включён старый флаг автовыдачи, реальная выдача приостановлена."
                   if legacy_delivery else ""),
                "Оператору нужно знать, какие фоновые действия разрешены после запуска.",
                "Проверить флаги локально в funpay_config.json перед запуском.",
                manual_intervention=auto_raise or legacy_delivery,
            )
        )
    playerok_token = str(env.get("PLAYEROK_TOKEN", "")).strip()
    one_mapping = str(env.get("PLAYEROK_ITEM_1_SET_ID", "")).strip()
    five_mapping = str(env.get("PLAYEROK_ITEM_5_SET_ID", "")).strip()
    playerok_ready = bool(
        playerok_token
        and one_mapping
        and five_mapping
        and one_mapping != five_mapping
    )
    checks.append(
        _check(
            "playerok_configuration",
            "PASS" if playerok_ready else "WARN",
            "Playerok token и разные mapping IDs заданы."
            if playerok_ready
            else "Playerok monitor не полностью настроен; интеграция останется выключенной или неполной.",
            "Playerok SDK monitor является opt-in и должен быть настроен без раскрытия token.",
            "Для использования вручную настроить PLAYEROK_TOKEN и оба разных item mapping ID; иначе оставить выключенным.",
        )
    )
    steam_session = runtime / "steam_session.json"
    if runtime_accessible and steam_session.exists():
        session_data = _read_json_object(steam_session)
        has_cookie = bool(
            session_data
            and isinstance(session_data.get("steamLoginSecure"), str)
            and session_data["steamLoginSecure"].strip()
        )
        session_status = "PASS" if has_cookie else "FAIL"
        session_observed = (
            "Steam session содержит поле steamLoginSecure."
            if has_cookie
            else "Steam session недоступна, повреждена или не содержит ожидаемого поля."
        )
    else:
        session_status = "WARN"
        session_observed = (
            "Runtime-каталог недоступен для проверки Steam session."
            if not runtime_accessible
            else "Steam session отсутствует."
        )
    checks.append(
        _check(
            "steam_session_storage",
            session_status,
            session_observed,
            "Steam session хранится локально; Preflight не проверяет её действительность сетевым запросом.",
            "При необходимости выполнить отдельную контролируемую настройку в тестовой среде.",
            manual_intervention=session_status != "PASS",
        )
    )
    accounts_file = runtime / "steam_accounts.json"
    if runtime_accessible and accounts_file.exists():
        accounts = normalize_accounts_state(_read_json_object(accounts_file))
        active = accounts["active"]
        active_session_ok = False
        if active:
            selected = _read_json_object(Path(account_session_path(str(runtime / "steam_sessions"), active)))
            selected = selected or {}
            timestamp = selected.get("timestamp")
            active_session_ok = bool(
                accounts["accounts"][active]["steam_id"]
                and cookie_steam_id(selected.get("steamLoginSecure")) == accounts["accounts"][active]["steam_id"]
                and type(timestamp) in (int, float)
                and 0 <= time.time() - timestamp < 43200
            )
        checks.append(_check(
            "active_steam_session", "PASS" if active_session_ok else "WARN",
            "Сессия выбранного аккаунта совпадает с его SteamID и не старше 12 часов."
            if active_session_ok else "Нет выбранного аккаунта с подходящей свежей сессией.",
            "Рабочие операции используют сессию выбранного аккаунта, а не общий steam_session.json.",
            "Выбрать нужный Steam-аккаунт и авторизовать его; сетевую действительность проверить отдельно.",
            manual_intervention=not active_session_ok,
        ))
        reserved_count = 0
        reserved_account_mismatch = 0
        ledger = _read_json_object(runtime / "funpay_orders.json")
        if ledger and isinstance(ledger.get("orders"), dict):
            for record in ledger["orders"].values():
                if not isinstance(record, dict) or record.get("status") != "reserved":
                    continue
                reserved_count += 1
                reservation = record.get("reservation")
                if (
                    not isinstance(reservation, dict)
                    or not active
                    or reservation.get("account_id") != active
                    or str(reservation.get("steam_id") or "")
                    != str(accounts["accounts"][active]["steam_id"] or "")
                ):
                    reserved_account_mismatch += 1
        reserved_ready = active_session_ok and reserved_account_mismatch == 0
        reserved_status = "PASS" if reserved_count == 0 or reserved_ready else "WARN"
        checks.append(_check(
            "reserved_order_readiness",
            reserved_status,
            (
                "Нет заказов в статусе reserved."
                if reserved_count == 0
                else f"Заказов reserved: {reserved_count}; все резервы относятся к выбранному аккаунту, сессия готова."
                if reserved_account_mismatch == 0 and active_session_ok
                else f"Заказов reserved: {reserved_count}; несоответствий аккаунту: {reserved_account_mismatch}."
                + ("" if active_session_ok else " Свежая сессия выбранного аккаунта отсутствует.")
            ),
            "Зарезервированный заказ нельзя безопасно продолжать без сессии именно аккаунта резерва.",
            "Авторизовать нужный Steam-аккаунт или выбрать аккаунт, которому принадлежит резерв; выдача автоматически не запускается.",
            manual_intervention=reserved_status != "PASS",
        ))
    playerok_orders = runtime / "playerok_orders.json"
    if runtime_accessible and playerok_orders.exists():
        playerok_ledger = _read_json_object(playerok_orders)
        playerok_ledger_status = "PASS" if playerok_ledger is not None else "FAIL"
        playerok_ledger_observed = (
            "Playerok ledger является JSON-объектом."
            if playerok_ledger is not None
            else "Playerok ledger повреждён, недоступен или является ссылкой."
        )
    else:
        playerok_ledger_status = "WARN"
        playerok_ledger_observed = (
            "Runtime-каталог недоступен для проверки Playerok ledger."
            if not runtime_accessible
            else "Playerok ledger отсутствует."
        )
    checks.append(
        _check(
            "playerok_ledger",
            playerok_ledger_status,
            playerok_ledger_observed,
            "Повреждённый локальный журнал может рассинхронизировать обработку событий.",
            "Не пересоздавать повреждённый ledger; сохранить оригинал и сверить с backup.",
            manual_intervention=playerok_ledger_status != "PASS",
        )
    )
    if runtime_accessible:
        try:
            free_bytes = shutil.disk_usage(runtime).free
        except OSError:
            disk_status = "WARN"
            disk_observed = "Не удалось определить свободное место."
        else:
            disk_status = "FAIL" if free_bytes == 0 else "WARN" if free_bytes < 100 * 1024**2 else "PASS"
            disk_observed = f"Свободно на томе runtime: {free_bytes // 1024**2} МиБ."
        checks.append(
            _check(
                "runtime_disk_space",
                disk_status,
                disk_observed,
                "Хранилищам заказов и WAL требуется место для атомарной записи.",
                "Освободить место на томе или перенести runtime по инструкции восстановления.",
                manual_intervention=disk_status != "PASS",
            )
        )

    log_path = runtime / "bot_errors.log"
    if runtime_accessible and log_path.exists():
        log_safe = log_path.is_file() and not log_path.is_symlink() and os.access(log_path, os.R_OK | os.W_OK)
        log_status = "PASS" if log_safe else "FAIL"
        log_observed = "Лог существует и доступен." if log_safe else "Лог является ссылкой, недоступен или не является файлом."
    else:
        log_status = "WARN"
        log_observed = (
            "Runtime-каталог недоступен для проверки логов."
            if not runtime_accessible
            else "Лог ещё не создан."
        )
    checks.append(
        _check(
            "runtime_log",
            log_status,
            log_observed,
            "Ошибки эксплуатации должны оставаться доступными для диагностики.",
            "Проверить локальные права на файл/каталог; не публиковать содержимое лога.",
            manual_intervention=log_status != "PASS",
        )
    )
    checks.append(
        _check(
            "backup_recovery_tools",
            "PASS"
            if (root / "offline_recovery.py").is_file()
            and (root / "asset_release_transactions.py").is_file()
            else "FAIL",
            "Read-only diagnosis and WAL-backed recovery tools are present."
            if (root / "offline_recovery.py").is_file()
            and (root / "asset_release_transactions.py").is_file()
            else "Required backup/recovery tooling is missing.",
            "Без инструмента резервирования/восстановления нельзя безопасно обслуживать runtime-хранилища.",
            "Восстановить проверенные runtime-файлы; перед запуском отдельно выполнить backup в выбранное место.",
            manual_intervention=not (
                (root / "offline_recovery.py").is_file()
                and (root / "asset_release_transactions.py").is_file()
            ),
        )
    )

    if runtime_accessible:
        lock_path = runtime / ".steam-cart-bot.lock"
        try:
            if lock_path.is_symlink():
                raise OSError("lock path is a symbolic link")
            lock_stat = lock_path.stat()
            if not lock_path.is_file() or lock_stat.st_size < 1:
                raise FileNotFoundError("lock file is missing or empty")
        except (OSError, FileNotFoundError):
            checks.append(
                _check(
                    "runtime_storage_diagnosis",
                    "FAIL" if profile == "production" else "WARN",
                    "Глубокая проверка пропущена: существующий непустой lock-файл отсутствует или небезопасен.",
                    "Создание lock-файла изменило бы runtime-каталог, поэтому Preflight остаётся read-only.",
                    "Повторить диагностику после штатной инициализации каталога или проверить в копии данных.",
                    manual_intervention=True,
                )
            )
        else:
            runtime_lock = InterProcessFileLock(
                lock_path, timeout=0.25, create=False
            )
            try:
                with runtime_lock:
                    diagnosis = diagnose_data_directory(runtime, lock=runtime_lock)
                    pending_summary = _pending_delivery_summary(runtime)
                    pending = None if pending_summary is None else pending_summary[0]
            except (OSError, SharedDataLockError, RuntimeError):
                checks.append(
                    _check(
                        "runtime_storage_diagnosis",
                        "FAIL" if profile == "production" else "WARN",
                        "Диагностика хранилищ не завершена; runtime может быть занят.",
                        "Без эксклюзивной блокировки нельзя гарантировать согласованный снимок.",
                        "Повторить Preflight в безопасное окно; не запускать восстановление автоматически.",
                        manual_intervention=True,
                    )
                )
            else:
                wal_status = diagnosis["wal"].get("status")
                highest_risk = diagnosis["summary"].get("highest_risk")
                reservation_overlap = any(
                    finding.get("code") == "reserved_assets_in_cache"
                    for finding in diagnosis["findings"]
                )
                storage_status = (
                    "FAIL"
                    if highest_risk in {"CRITICAL", "HIGH"}
                    or wal_status in {"ambiguous", "integrity_mismatch"}
                    else "WARN"
                    if highest_risk not in {"NONE", "LOW"}
                    or wal_status == "legacy_unverifiable"
                    else "PASS"
                )
                checks.append(
                    _check(
                        "runtime_storage_diagnosis",
                        storage_status,
                        f"WAL: {wal_status}; уровень риска: {highest_risk}; файлов проверено: {diagnosis['summary'].get('checked_files', 0)}."
                        + (" Зарезервированные активы числятся доступными в кэше Steam." if reservation_overlap else ""),
                        "Повреждённые JSON, WAL или резервы могут привести к потере активов либо повторной выдаче.",
                        "При FAIL остановить запуск и сохранить оригиналы; сверить backup и журналы вручную.",
                        manual_intervention=storage_status != "PASS",
                    )
                )
                pending_status = (
                    "FAIL" if pending is None else "WARN" if pending else "PASS"
                )
                checks.append(
                    _check(
                        "unresolved_deliveries",
                        pending_status,
                        (
                            "Не удалось безопасно прочитать FunPay ledger."
                            if pending is None
                            else (
                                f"Незавершённых или неоднозначных операций: {pending}."
                                + (
                                    " Категории: " + ", ".join(
                                        f"{name}={count}"
                                        for name, count in sorted(pending_summary[1].items())
                                    ) + "."
                                    if pending_summary and pending_summary[1] else ""
                                )
                            )
                        ),
                        "Неопределённые выдачи требуют сверки и не должны автоматически повторяться.",
                        "При наличии записей выполнить отдельную ручную сверку; не запускать retry автоматически.",
                        manual_intervention=pending is None or bool(pending),
                    )
                )
    else:
        checks.append(
            _check(
                "runtime_storage_diagnosis",
                "FAIL",
                "Проверка хранилищ невозможна без доступного runtime-каталога.",
                "Целостность данных и WAL не подтверждена.",
                "Указать корректный существующий каталог и повторить проверку.",
                manual_intervention=True,
            )
        )

    if profile == "test":
        checks.append(
            _check(
                "test_profile_capability",
                "PASS",
                "TEST MODE блокирует запуск живого Telegram-бота и внешние операции.",
                "Локальная диагностика не заменяет отдельные mocks, тестовый runtime и mock-аккаунты.",
                "Проверять интеграции только в изолированной тестовой среде.",
            )
        )

    rank = {"PASS": 0, "WARN": 1, "FAIL": 2}
    overall = max((str(item["status"]) for item in checks), key=rank.__getitem__)
    return {
        "tool": "steam-cart-bot-production-preflight",
        "profile": profile,
        "overall_status": overall,
        "project_root": str(root),
        "runtime_directory": str(runtime),
        "checks": checks,
        "notice": (
            "Preflight преимущественно read-only и не выполняет сетевые запросы, "
            "миграцию, восстановление или торговые операции. PASS не является "
            "подтверждением готовности к коммерческим продажам."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sanitized local-only preflight for Steam Cart Bot."
    )
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--profile", required=True, choices=("test", "production"))
    args = parser.parse_args(argv)
    try:
        report = run_preflight(
            args.project_root, args.data_dir, profile=args.profile
        )
    except (OSError, ValueError) as exc:
        report = {
            "tool": "steam-cart-bot-production-preflight",
            "profile": args.profile,
            "overall_status": "FAIL",
            "checks": [
                _check(
                    "preflight_execution",
                    "FAIL",
                    f"Preflight завершился ошибкой типа {type(exc).__name__}.",
                    "Нельзя подтвердить состояние окружения.",
                    "Проверить доступ к путям и повторить диагностику.",
                    manual_intervention=True,
                )
            ],
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["overall_status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
