"""Offline, read-only diagnostics and verified backups for Steam Bot runtime data."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from asset_release import AssetReleaseError, validate_asset_release_audit
from asset_release_transactions import (
    AssetReleaseRecoveryAudit,
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from delivery_reconciliation import (
    DeliveryReconciliationError,
    validate_admin_audit_log,
)
from funpay_orders import (
    FunPayOrderLedgerError,
    _validate_funpay_order_ledger,
    reserved_asset_owners,
)
from playerok_orders import _sanitize_ledger
from shared_storage_lock import InterProcessFileLock
from shared_storage_lock import SharedDataLockError
from steam_accounts import account_cache_name, is_account_cache_name


_LEGACY_DATA_FILES = (
    "asset_release_transactions.json",
    "asset_release_recovery_audit.json",
    "funpay_orders.json",
    ".funpay_orders.json.initialized",
    "vouchers.json",
    ".vouchers.json.initialized",
    "inventory_cache.json",
)
_DATA_FILES = _LEGACY_DATA_FILES + ("playerok_orders.json",)
_FILE_ROLES = {
    "asset_release_transactions.json": "write-ahead журнал",
    "asset_release_recovery_audit.json": "аудит ручного восстановления",
    "funpay_orders.json": "FunPay ledger, lifecycle и аудит сверки",
    ".funpay_orders.json.initialized": "маркер инициализации FunPay ledger",
    "playerok_orders.json": "журнал заказов, событий и уведомлений Playerok",
    "vouchers.json": "резервы voucher-кодов",
    ".vouchers.json.initialized": "маркер инициализации voucher-резервов",
    "inventory_cache.json": "кэш Steam-активов",
}
_INIT_MARKERS = {
    ".funpay_orders.json.initialized": (
        "funpay_orders.json",
        b"funpay-order-ledger-v1\n",
    ),
    ".vouchers.json.initialized": (
        "vouchers.json",
        b"voucher-reservations-v1\n",
    ),
}
_LIFECYCLE_STATES = {
    "awaiting_input",
    "input_received",
    "reserved",
    "review",
    "retry_required",
    "sending",
    "delivery_uncertain",
    "uncertain",
    "offer_sent",
    "offer_pending_confirmation",
    "created_unconfirmed",
    "sent",
    "completed",
    "confirmed",
    "delivery_failed_review",
    "delivery_failed_assets_released",
    "refund_review",
    "identity_review",
    "cancelled",
    "refunded",
    "refunded_cancelled",
    "failed",
}
_MANIFEST_VERSION = 2


def _data_files(data_dir: Path) -> tuple[str, ...]:
    return _DATA_FILES + tuple(sorted(
        path.name for path in data_dir.iterdir()
        if is_account_cache_name(path.name) or path.name == "steam_accounts.json"
    ))


class OfflineRecoveryError(RuntimeError):
    """Raised when an offline inspection or backup cannot be trusted."""


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read_json(path: Path) -> object:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise OfflineRecoveryError(f"Файл недоступен или повреждён: {path.name}") from exc


def _risk(severity: str, file_name: str, issue: str, action: str) -> dict[str, str]:
    return {
        "risk": severity,
        "file": file_name,
        "transaction_id": "",
        "discrepancy": issue,
        "recommended_action": action,
    }


def _validate_cache(cache: object) -> tuple[set[str], list[dict[str, str]]]:
    if not isinstance(cache, dict) or not isinstance(cache.get("games"), dict):
        raise OfflineRecoveryError("Кэш склада имеет некорректную структуру.")
    seen: set[str] = set()
    duplicates: set[str] = set()
    for game, cards in cache["games"].items():
        if not isinstance(game, str) or not isinstance(cards, dict):
            raise OfflineRecoveryError("Структура игр в кэше повреждена.")
        for card, assets in cards.items():
            if not isinstance(card, str) or not isinstance(assets, list):
                raise OfflineRecoveryError("Список активов в кэше повреждён.")
            for asset in assets:
                asset_id = str(asset)
                if not asset_id.isdigit():
                    raise OfflineRecoveryError("Кэш содержит некорректный asset ID.")
                if asset_id in seen:
                    duplicates.add(asset_id)
                seen.add(asset_id)
    findings = []
    if duplicates:
        findings.append(
            _risk(
                "HIGH",
                "inventory_cache.json",
                "Повторяющиеся asset ID в доступном кэше: "
                + ", ".join(sorted(duplicates)[:20]),
                "Остановить выдачи и вручную сверить склад с актуальным Steam-инвентарём.",
            )
        )
    return seen, findings


def _validate_vouchers(data: object) -> dict:
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("vouchers", {}), dict)
        or any(not isinstance(item, dict) for item in data.get("vouchers", {}).values())
    ):
        raise OfflineRecoveryError("Файл voucher-резервов имеет некорректную структуру.")
    return data["vouchers"]


def _transaction_id_from_release_content(pending: object) -> set[str]:
    if not isinstance(pending, dict) or not isinstance(pending.get("updates"), list):
        return set()
    ids = set()
    for update in pending["updates"]:
        if (
            not isinstance(update, dict)
            or update.get("name") != "funpay_orders.json"
            or not isinstance(update.get("content"), str)
        ):
            continue
        try:
            ledger = json.loads(update["content"])
        except json.JSONDecodeError:
            continue
        entries = (
            ledger.get("delivery_asset_release_audit", [])
            if isinstance(ledger, dict)
            else []
        )
        if isinstance(entries, list):
            ids.update(
                entry["transaction_id"]
                for entry in entries
                if isinstance(entry, dict)
                and isinstance(entry.get("transaction_id"), str)
            )
    return ids


def _release_operation_ids_from_content(pending: object) -> set[str]:
    if not isinstance(pending, dict) or not isinstance(pending.get("updates"), list):
        return set()
    ids = set()
    for update in pending["updates"]:
        if (
            not isinstance(update, dict)
            or update.get("name") != "funpay_orders.json"
            or not isinstance(update.get("content"), str)
        ):
            continue
        try:
            ledger = json.loads(update["content"])
        except json.JSONDecodeError:
            continue
        orders = ledger.get("orders", {}) if isinstance(ledger, dict) else {}
        if isinstance(orders, dict):
            ids.update(
                record["delivery_asset_release_operation_id"]
                for record in orders.values()
                if isinstance(record, dict)
                and isinstance(
                    record.get("delivery_asset_release_operation_id"), str
                )
            )
    return ids


def _analyze_relationships(
    *,
    data_dir: Path,
    diagnosis: dict,
    ledger: dict | None,
    vouchers: dict | None,
    cache: dict | None,
    recovery_audit_ids: set[str],
    findings: list[dict[str, str]],
) -> None:
    transaction_id = diagnosis.get("transaction_id") or ""
    expected_txids: set[str] = set()
    if diagnosis["status"] == "ambiguous":
        findings.append(
            {
                "risk": "CRITICAL",
                "file": "asset_release_transactions.json",
                "transaction_id": transaction_id,
                "discrepancy": "; ".join(diagnosis.get("issues", []))
                or "WAL не прошёл валидацию.",
                "recommended_action": (
                    "Не менять WAL или целевые файлы. Сохранить копию и передать "
                    "специалисту для ручного сравнения."
                ),
            }
        )
    elif diagnosis["status"] == "recoverable":
        wal = _read_json(data_dir / "asset_release_transactions.json")
        pending = wal.get("pending") if isinstance(wal, dict) else None
        expected_txids = _transaction_id_from_release_content(pending)
        release_operation_ids = _release_operation_ids_from_content(pending)
        if (
            transaction_id in release_operation_ids
            and transaction_id not in expected_txids
        ):
            findings.append(
                {
                    "risk": "HIGH",
                    "file": "asset_release_transactions.json",
                    "transaction_id": transaction_id,
                    "discrepancy": (
                        "Transaction ID WAL не совпадает с transaction ID "
                        "в ожидаемом hash-chain аудите освобождения."
                    ),
                    "recommended_action": (
                        "Не запускать recovery. Сверить резервную копию WAL, ledger "
                        "и журнал аудита."
                    ),
                }
            )

    if ledger is None:
        return
    release_entries = ledger.get("delivery_asset_release_audit", [])
    release_ids = {
        entry.get("transaction_id")
        for entry in release_entries
        if isinstance(entry, dict)
    } if isinstance(release_entries, list) else set()
    order_release_ids = {
        record.get("delivery_asset_release_operation_id")
        for record in ledger.get("orders", {}).values()
        if isinstance(record, dict)
        and record.get("delivery_asset_release_operation_id")
    }
    if not order_release_ids.issubset(release_ids):
        findings.append(
            _risk(
                "CRITICAL",
                "funpay_orders.json",
                "В заказах есть ссылки на отсутствующие записи аудита освобождения.",
                "Заблокировать операции со складом и сравнить ledger с проверенной копией.",
            )
        )
    if not recovery_audit_ids.issubset(release_ids | expected_txids):
        findings.append(
            _risk(
                "HIGH",
                "asset_release_recovery_audit.json",
                "Recovery audit содержит transaction ID, отсутствующий в hash-chain освобождений ledger.",
                "Сверить WAL, ledger и полный комплект резервных копий; не изменять журналы.",
            )
        )

    if cache is not None and vouchers is not None:
        try:
            owners = reserved_asset_owners(ledger["orders"], vouchers)
            cache_ids, _ = _validate_cache(cache)
        except FunPayOrderLedgerError as exc:
            findings.append(
                _risk(
                    "CRITICAL",
                    "funpay_orders.json",
                    f"Резервы конфликтуют или некорректны: {exc}",
                    "Остановить выдачи и вручную сверить журналы резервов.",
                )
            )
        else:
            overlap = set(owners) & cache_ids
            if overlap:
                findings.append(
                    _risk(
                        "HIGH",
                        "inventory_cache.json",
                        "Зарезервированные активы одновременно доступны в кэше: "
                        + ", ".join(sorted(overlap)[:20]),
                        "Не выдавать эти активы; сверить ledger, кэш и Steam вручную.",
                    )
                )


def diagnose_data_directory(data_dir: str | os.PathLike[str], *, lock) -> dict:
    """Inspect known runtime files without modifying or exposing their contents."""
    root = Path(data_dir).expanduser().resolve()
    if not root.is_dir():
        raise OfflineRecoveryError("Runtime-каталог не существует или недоступен.")
    findings: list[dict[str, str]] = []
    file_results: list[dict[str, Any]] = []
    parsed: dict[str, object] = {}

    with lock:
        journal = AssetReleaseTransactionJournal(
            root,
            allowed_targets={
                "funpay_orders.json",
                "inventory_cache.json",
                "vouchers.json",
            },
            lock=lock,
            allow_account_caches=True,
        )
        wal_diagnosis = journal.diagnose()

        for name in _data_files(root):
            path = root / name
            if path.is_symlink():
                file_results.append(
                    {
                        "file": name,
                        "role": _FILE_ROLES.get(name, "данные Steam-аккаунта"),
                        "status": "unsafe symlink",
                        "sha256": None,
                        "size_bytes": None,
                    }
                )
                findings.append(
                    _risk(
                        "HIGH",
                        name,
                        "Runtime-файл является символической ссылкой.",
                        "Не читать и не копировать цель ссылки; проверить каталог данных вручную.",
                    )
                )
                continue
            try:
                payload = path.read_bytes()
            except FileNotFoundError:
                file_results.append(
                    {
                        "file": name,
                        "role": _FILE_ROLES.get(name, "данные Steam-аккаунта"),
                        "status": "missing",
                        "sha256": None,
                        "size_bytes": None,
                    }
                )
                if name in {"funpay_orders.json", "vouchers.json"} or (
                    name == "inventory_cache.json"
                    and not any(is_account_cache_name(item) for item in _data_files(root))
                ):
                    findings.append(
                        _risk(
                            "HIGH",
                            name,
                            "Ожидаемый runtime-файл отсутствует.",
                            "Не создавать файл заново; проверить резервные копии и каталог данных.",
                        )
                    )
                if name in _INIT_MARKERS:
                    associated_file, _expected_content = _INIT_MARKERS[name]
                    if (root / associated_file).exists():
                        findings.append(
                            _risk(
                                "HIGH",
                                name,
                                "Маркер инициализации отсутствует при наличии связанного runtime-файла.",
                                "Не пересоздавать маркер; проверить историю и резервную копию.",
                            )
                        )
                continue
            except OSError as exc:
                file_results.append(
                    {
                        "file": name,
                        "role": _FILE_ROLES.get(name, "данные Steam-аккаунта"),
                        "status": "unreadable",
                        "sha256": None,
                        "size_bytes": None,
                    }
                )
                findings.append(
                    _risk(
                        "HIGH",
                        name,
                        f"Файл нельзя прочитать ({type(exc).__name__}).",
                        "Проверить доступ к диску и права; не запускать процессы бота.",
                    )
                )
                continue

            file_results.append(
                {
                    "file": name,
                    "role": _FILE_ROLES.get(name, "данные Steam-аккаунта"),
                    "status": "readable",
                    "sha256": _sha256(payload),
                    "size_bytes": len(payload),
                }
            )
            if name in _INIT_MARKERS and payload != _INIT_MARKERS[name][1]:
                findings.append(
                    _risk(
                        "HIGH",
                        name,
                        "Содержимое маркера инициализации не соответствует ожидаемому формату.",
                        "Не исправлять маркер вручную; сравнить с проверенной резервной копией.",
                    )
                )
            if name.endswith(".json"):
                try:
                    parsed[name] = json.loads(payload.decode("utf-8"))
                except (UnicodeError, json.JSONDecodeError):
                    findings.append(
                        _risk(
                            "CRITICAL",
                            name,
                            "JSON не декодируется.",
                            "Сохранить оригинал; восстановление возможно только из проверенной копии.",
                        )
                    )

        ledger_raw = parsed.get("funpay_orders.json")
        ledger = ledger_raw if isinstance(ledger_raw, dict) else None
        if ledger_raw is not None:
            try:
                _validate_funpay_order_ledger(ledger_raw)
                validate_admin_audit_log(ledger_raw)
                validate_asset_release_audit(ledger_raw)
            except (
                FunPayOrderLedgerError,
                DeliveryReconciliationError,
                AssetReleaseError,
            ) as exc:
                findings.append(
                    _risk(
                        "CRITICAL",
                        "funpay_orders.json",
                        f"Ledger, lifecycle reservation или административный аудит не прошёл проверку: {exc}",
                        "Остановить выдачи и сверить файл с полной backup-копией.",
                    )
                )
            else:
                for order_key, record in ledger["orders"].items():
                    status = record.get("status")
                    if status not in _LIFECYCLE_STATES:
                        findings.append(
                            _risk(
                                "MEDIUM",
                                "funpay_orders.json",
                                f"Заказ {order_key}: неизвестный lifecycle status {status!r}.",
                                "Не переводить заказ вручную; проверить версию приложения и audit history.",
                            )
                        )
                    released = (
                        status == "delivery_failed_assets_released"
                        or record.get("delivery_asset_release_operation_id")
                    )
                    if released and record.get("reservation") is not None:
                        findings.append(
                            _risk(
                                "CRITICAL",
                                "funpay_orders.json",
                                f"Заказ {order_key}: release-маркер сосуществует с активным резервом.",
                                "Не выдавать и не освобождать активы повторно; сверить transaction audit.",
                            )
                        )

        playerok_raw = parsed.get("playerok_orders.json")
        if playerok_raw is not None:
            try:
                _sanitize_ledger(playerok_raw)
            except (TypeError, ValueError) as exc:
                findings.append(
                    _risk(
                        "CRITICAL",
                        "playerok_orders.json",
                        f"Журнал Playerok не прошёл проверку структуры: {type(exc).__name__}.",
                        "Сохранить оригинал; восстановить только из проверенной копии.",
                    )
                )
        elif (root / "playerok_orders.json").exists():
            findings.append(
                _risk(
                    "CRITICAL",
                    "playerok_orders.json",
                    "Журнал Playerok не декодируется как JSON.",
                    "Сохранить оригинал; восстановить только из проверенной копии.",
                )
            )
        voucher_raw = parsed.get("vouchers.json")
        vouchers = None
        if voucher_raw is not None:
            try:
                vouchers = _validate_vouchers(voucher_raw)
            except OfflineRecoveryError as exc:
                findings.append(
                    _risk(
                        "CRITICAL",
                        "vouchers.json",
                        str(exc),
                        "Остановить выдачи и восстановить только из проверенной копии.",
                    )
                )
            if vouchers is not None:
                for code, voucher in vouchers.items():
                    state = voucher.get("delivery_state")
                    if state is not None and state not in _LIFECYCLE_STATES:
                        findings.append(
                            _risk(
                                "MEDIUM",
                                "vouchers.json",
                                f"Voucher {code}: неизвестный lifecycle state {state!r}.",
                                "Не запускать повторную выдачу; проверить версию приложения и журнал.",
                            )
                        )
                    reserved_ids = voucher.get("reserved_asset_ids")
                    if reserved_ids is not None and (
                        not isinstance(reserved_ids, list)
                        or any(not str(asset_id).isdigit() for asset_id in reserved_ids)
                        or len({str(asset_id) for asset_id in reserved_ids})
                        != len(reserved_ids)
                    ):
                        findings.append(
                            _risk(
                                "HIGH",
                                "vouchers.json",
                                f"Voucher {code}: список резервов повреждён или содержит дубликаты.",
                                "Остановить выдачи и вручную проверить все активы этого резерва.",
                            )
                        )

        cache_raw = parsed.get("inventory_cache.json")
        cache = cache_raw if isinstance(cache_raw, dict) else None
        cache_ids = set()
        if cache_raw is not None:
            try:
                cache_ids, cache_findings = _validate_cache(cache_raw)
                findings.extend(cache_findings)
            except OfflineRecoveryError as exc:
                findings.append(
                    _risk(
                        "HIGH",
                        "inventory_cache.json",
                        str(exc),
                        "Не использовать кэш для выбора активов; сверить с Steam вручную.",
                    )
                )

        for name, account_cache in parsed.items():
            if not is_account_cache_name(name):
                continue
            try:
                binding = account_cache.get("steam_account") if isinstance(account_cache, dict) else None
                if not isinstance(binding, dict) or account_cache_name(
                    binding.get("account_id"), binding.get("steam_id")
                ) != name:
                    raise OfflineRecoveryError("Привязка склада не соответствует имени файла.")
                account_ids, account_findings = _validate_cache(account_cache)
                for finding in account_findings:
                    finding["file"] = name
                findings.extend(account_findings)
                if ledger is not None and vouchers is not None:
                    owners = reserved_asset_owners(ledger["orders"], vouchers)
                    if account_ids & set(owners):
                        findings.append(_risk(
                            "HIGH", name, "Зарезервированные активы доступны в кэше.",
                            "Остановить выдачи и проверить владельцев резервов.",
                        ))
            except (ValueError, OfflineRecoveryError, FunPayOrderLedgerError) as exc:
                findings.append(_risk(
                    "HIGH", name, str(exc),
                    "Не использовать склад до проверки его принадлежности и резервов.",
                ))

        audit_path = root / "asset_release_recovery_audit.json"
        recovery_audit_ids: set[str] = set()
        if audit_path.exists():
            try:
                audit_data = _read_json(audit_path)
                audit_reader = AssetReleaseRecoveryAudit(root, lock=lock)
                validated_audit = audit_reader._read()
                audit_ids = {
                    entry["transaction_id"] for entry in validated_audit["entries"]
                }
                recovery_audit_ids = audit_ids
                if isinstance(audit_data, dict) and audit_data.get("entries") and not audit_ids:
                    raise AssetReleaseTransactionError("Recovery audit entries are missing.")
            except (OfflineRecoveryError, AssetReleaseTransactionError):
                findings.append(
                    _risk(
                        "CRITICAL",
                        "asset_release_recovery_audit.json",
                        "Hash-chain аудита recovery повреждён или имеет некорректную структуру.",
                        "Не выполнять ручной recovery; сохранить копию и проверить предыдущие backup.",
                    )
                )

        if ledger is not None:
            if (
                ledger.get("delivery_asset_release_audit")
                and not (root / "asset_release_transactions.json").exists()
            ):
                findings.append(
                    _risk(
                        "HIGH",
                        "asset_release_transactions.json",
                        "Есть записи освобождения активов, но WAL отсутствует.",
                        "Сверить полный каталог с backup и проверить фактический WAL-путь.",
                    )
                )
            _analyze_relationships(
                data_dir=root,
                diagnosis=wal_diagnosis,
                ledger=ledger,
                vouchers=vouchers,
                cache=cache,
                recovery_audit_ids=recovery_audit_ids,
                findings=findings,
            )
            released_assets = {
                str(asset_id)
                for record in ledger.get("orders", {}).values()
                if isinstance(record, dict)
                and record.get("status") == "delivery_failed_assets_released"
                for asset_id in record.get("delivery_assets_released", [])
            }
            missing_released = released_assets - cache_ids
            if missing_released and cache is not None:
                findings.append(
                    _risk(
                        "MEDIUM",
                        "inventory_cache.json",
                        "Часть активов из завершённых release-записей отсутствует в кэше: "
                        + ", ".join(sorted(missing_released)[:20]),
                        "Проверить свежий Steam-инвентарь; не считать локальный кэш доказательством владения.",
                    )
                )

        if wal_diagnosis["status"] == "integrity_mismatch":
            for file_state in wal_diagnosis.get("files", []):
                if file_state.get("state") == "verified":
                    continue
                findings.append(
                    _risk(
                        "HIGH",
                        file_state["name"],
                        (
                            "Файл не совпадает с последней контрольной точкой WAL "
                            f"(transaction ID {file_state['transaction_id']}; "
                            f"{file_state['state']})."
                        ),
                        (
                            "Не перезаписывать файл. Сохранить оригиналы и сравнить "
                            "с проверенной backup-копией и последующими операциями."
                        ),
                    )
                )
        elif wal_diagnosis["status"] == "legacy_unverifiable":
            findings.append(
                _risk(
                    "LOW",
                    "asset_release_transactions.json",
                    (
                        f"{wal_diagnosis['stage']}; контрольная проверка "
                        "исторических файлов недоступна."
                    ),
                    (
                        "Не считать это повреждением. Создать проверенную backup-копию "
                        "и продолжать проверку после следующей WAL-транзакции."
                    ),
                )
            )
        elif wal_diagnosis["status"] == "ambiguous" and not any(
            item["file"] == "asset_release_transactions.json" for item in findings
        ):
            findings.append(
                _risk(
                    "CRITICAL",
                    "asset_release_transactions.json",
                    "; ".join(wal_diagnosis.get("issues", []))
                    or "WAL в неоднозначном состоянии.",
                    "Не менять WAL и целевые файлы; сохранить копию и выполнить ручное сравнение.",
                )
            )

    findings.sort(
        key=lambda item: (
            {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}.get(
                item["risk"], 4
            ),
            item["file"],
            item["discrepancy"],
        )
    )
    return {
        "tool": "steam-cart-bot-offline-recovery",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_directory": str(root),
        "mode": "read-only",
        "wal": wal_diagnosis,
        "files": file_results,
        "findings": findings,
        "summary": {
            "checked_files": len(file_results),
            "findings": len(findings),
            "highest_risk": findings[0]["risk"] if findings else "NONE",
        },
        "notice": (
            "Диагностика не изменяет runtime-файлы, не использует сеть, "
            "не освобождает активы и не запускает выдачу."
        ),
    }


def _expected_manifest_entries(data_dir: Path) -> list[dict[str, Any]]:
    entries = []
    for name in _data_files(data_dir):
        path = data_dir / name
        if path.is_symlink():
            raise OfflineRecoveryError(
                f"Нельзя включить символическую ссылку в backup: {name}"
            )
        try:
            payload = path.read_bytes()
        except FileNotFoundError:
            entries.append({"file": name, "present": False, "size_bytes": None, "sha256": None})
        except OSError as exc:
            raise OfflineRecoveryError(f"Нельзя прочитать файл для backup: {name}") from exc
        else:
            entries.append(
                {
                    "file": name,
                    "present": True,
                    "size_bytes": len(payload),
                    "sha256": _sha256(payload),
                }
            )
    return entries


def create_backup(
    data_dir: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    lock,
) -> dict:
    """Create a new, non-overwriting, manifest-verified snapshot."""
    root = Path(data_dir).expanduser().resolve()
    target_root = Path(destination).expanduser().resolve()
    if target_root == root or root in target_root.parents:
        raise OfflineRecoveryError("Backup должен находиться вне runtime-каталога.")
    with lock:
        entries = _expected_manifest_entries(root)
        target_root.mkdir(parents=True, exist_ok=False)
        try:
            for entry in entries:
                if not entry["present"]:
                    continue
                source = root / entry["file"]
                payload = source.read_bytes()
                if _sha256(payload) != entry["sha256"]:
                    raise OfflineRecoveryError(
                        f"Файл изменился во время backup: {entry['file']}"
                    )
                with (target_root / entry["file"]).open("xb") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())

            if _expected_manifest_entries(root) != entries:
                raise OfflineRecoveryError(
                    "Runtime-файлы изменились во время backup; копия оставлена для проверки."
                )
            manifest = {
                "version": _MANIFEST_VERSION,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "source_directory": str(root),
                "files": entries,
            }
            manifest_bytes = json.dumps(
                manifest, ensure_ascii=False, indent=2, sort_keys=True
            ).encode("utf-8")
            with (target_root / "manifest.json").open("xb") as handle:
                handle.write(manifest_bytes)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            # Keep partial evidence for diagnosis; never delete user data.
            raise

    verification = verify_backup(target_root)
    if not verification["valid"]:
        raise OfflineRecoveryError(
            "Backup создан, но проверка полноты/контрольных сумм не пройдена."
        )
    return {
        "backup_directory": str(target_root),
        "files_checked": verification["files_checked"],
        "valid": True,
        "manifest_sha256": _sha256(manifest_bytes),
        "recovery_assessment": verification["recovery_assessment"],
    }


def verify_backup(backup_dir: str | os.PathLike[str]) -> dict:
    """Verify every declared backup file and reject missing or extra files."""
    root = Path(backup_dir).expanduser().resolve()
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink():
        return {
            "valid": False,
            "backup_directory": str(root),
            "files_checked": 0,
            "issues": ["manifest.json не должен быть символической ссылкой."],
        }
    try:
        manifest = _read_json(manifest_path)
    except (FileNotFoundError, OfflineRecoveryError):
        return {
            "valid": False,
            "backup_directory": str(root),
            "files_checked": 0,
            "issues": ["manifest.json отсутствует или повреждён."],
        }
    manifest_version = manifest.get("version") if isinstance(manifest, dict) else None
    required_files = (
        _LEGACY_DATA_FILES if manifest_version == 1 else _DATA_FILES
    )
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"version", "created_at", "source_directory", "files"}
        or type(manifest_version) is not int
        or manifest_version not in {1, _MANIFEST_VERSION}
        or not isinstance(manifest.get("files"), list)
    ):
        return {
            "valid": False,
            "backup_directory": str(root),
            "files_checked": 0,
            "issues": ["Структура manifest.json некорректна."],
        }

    entries = manifest["files"]
    names = [entry.get("file") for entry in entries if isinstance(entry, dict)]
    if (
        len(names) != len(entries)
        or not set(required_files).issubset(names)
        or any(
            name not in _DATA_FILES and name != "steam_accounts.json"
            and not is_account_cache_name(name) for name in names
        )
        or len(names) != len(set(names))
    ):
        return {
            "valid": False,
            "backup_directory": str(root),
            "files_checked": 0,
            "issues": ["Manifest неполон или содержит неизвестные имена файлов."],
        }

    issues = []
    checked = 0
    expected_present_names = set()
    for entry in entries:
        if set(entry) != {"file", "present", "size_bytes", "sha256"}:
            issues.append("Manifest содержит некорректную запись файла.")
            continue
        name = entry["file"]
        path = root / name
        if entry.get("present") is False:
            if path.exists():
                issues.append(f"{name}: файл не ожидался, но присутствует.")
            continue
        expected_present_names.add(name)
        if (
            entry.get("present") is not True
            or not isinstance(entry.get("size_bytes"), int)
            or entry["size_bytes"] < 0
            or not isinstance(entry.get("sha256"), str)
            or len(entry["sha256"]) != 64
            or any(char not in "0123456789abcdef" for char in entry["sha256"])
        ):
            issues.append(f"{name}: некорректные данные manifest.")
            continue
        if path.is_symlink() or not path.is_file():
            issues.append(f"{name}: ожидаемый файл отсутствует или не является обычным файлом.")
            continue
        try:
            payload = path.read_bytes()
        except OSError:
            issues.append(f"{name}: файл нельзя прочитать.")
            continue
        checked += 1
        if len(payload) != entry["size_bytes"] or _sha256(payload) != entry["sha256"]:
            issues.append(f"{name}: размер или SHA-256 не совпадает.")

    actual_names = {
        path.name for path in root.iterdir()
        if path.name != "manifest.json"
    } if root.is_dir() else set()
    unexpected = actual_names - expected_present_names
    if unexpected:
        issues.append(
            "В backup найдены файлы вне manifest: " + ", ".join(sorted(unexpected))
        )
    result = {
        "valid": not issues and checked == len(expected_present_names),
        "backup_directory": str(root),
        "files_checked": checked,
        "issues": issues,
        "manifest_sha256": _sha256(manifest_path.read_bytes()),
    }
    if result["valid"]:
        result["recovery_assessment"] = _assess_backup_consistency(
            root, expected_present_names
        )
    else:
        result["recovery_assessment"] = {
            "status": "not_assessed",
            "issues": [
                "Сначала требуется полностью пройти проверку manifest, состава файлов и SHA-256."
            ],
        }
    return result


def _assess_backup_consistency(
    backup_dir: Path, present_names: set[str]
) -> dict[str, Any]:
    required = {
        "asset_release_transactions.json",
        "funpay_orders.json",
        ".funpay_orders.json.initialized",
        "vouchers.json",
        ".vouchers.json.initialized",
    }
    if not any(is_account_cache_name(name) for name in present_names):
        required.add("inventory_cache.json")
    missing = sorted(required - present_names)
    if missing:
        return {
            "status": "incomplete",
            "issues": [
                "Для оценки восстановления отсутствуют файлы: "
                + ", ".join(missing)
            ],
            "recommended_action": (
                "Не восстанавливать vouchers.json из этого snapshot; выбрать полный "
                "backup или передать данные на ручную сверку."
            ),
        }

    lock_key = hashlib.sha256(
        str(backup_dir.resolve()).encode("utf-8")
    ).hexdigest()
    lock = InterProcessFileLock(
        Path(tempfile.gettempdir())
        / "SteamCartBotOfflineRecovery"
        / f"backup-diagnosis-{lock_key}.lock",
        timeout=15,
    )
    diagnosis = diagnose_data_directory(backup_dir, lock=lock)
    voucher_checkpoint = next(
        (
            item
            for item in diagnosis["wal"].get("files", [])
            if item.get("name") == "vouchers.json"
        ),
        None,
    )
    issues = []
    if diagnosis["wal"].get("status") != "completed":
        issues.append(
            "WAL snapshot не подтверждает полностью завершённое и проверенное состояние "
            f"(статус: {diagnosis['wal'].get('status')})."
        )
    if not voucher_checkpoint or voucher_checkpoint.get("state") != "verified":
        issues.append(
            "Для vouchers.json отсутствует совпадающая проверенная WAL-контрольная точка."
        )
    blocking_findings = [
        finding
        for finding in diagnosis["findings"]
        if finding.get("risk") in {"CRITICAL", "HIGH"}
    ]
    if blocking_findings:
        issues.extend(
            f"{finding['file']}: {finding['discrepancy']}"
            for finding in blocking_findings
        )

    if issues:
        return {
            "status": "inconsistent",
            "issues": issues,
            "recommended_action": (
                "Не восстанавливать этот snapshot. Сохранить его и оригиналы, затем "
                "сверить transaction ID, резервы, ledger, audit и кэш вручную."
            ),
        }
    return {
        "status": "internally_consistent",
        "issues": [],
        "recommended_action": (
            "Snapshot согласован внутри себя, но это не доказывает, что он самый "
            "новый или не откатывает более поздние заказы. Требуется отдельная "
            "сверка истории перед ручным восстановлением."
        ),
    }


def restore_backup_to_new_directory(
    backup_dir: str | os.PathLike[str],
    destination: str | os.PathLike[str],
) -> dict[str, Any]:
    """Restore a verified, consistent snapshot into a new isolated directory.

    Existing destinations are never modified. The destination is intentionally
    not made production-ready: callers must review order history and platform
    state before using a restored copy as runtime data.
    """
    source = Path(backup_dir).expanduser().resolve()
    requested_destination = Path(destination).expanduser()
    if requested_destination.is_symlink() or requested_destination.exists():
        raise OfflineRecoveryError(
            "Каталог восстановления уже существует; перезапись запрещена."
        )
    target = requested_destination.resolve()
    if not target.parent.is_dir():
        raise OfflineRecoveryError(
            "Родительский каталог восстановления должен уже существовать."
        )
    if (
        target == source
        or target in source.parents
        or source in target.parents
    ):
        raise OfflineRecoveryError(
            "Каталог восстановления должен быть отдельным от backup."
        )

    verification = verify_backup(source)
    if not verification.get("valid"):
        raise OfflineRecoveryError(
            "Восстановление отклонено: backup не прошёл проверку manifest и SHA-256."
        )
    assessment = verification.get("recovery_assessment", {})
    if assessment.get("status") != "internally_consistent":
        raise OfflineRecoveryError(
            "Восстановление отклонено: backup не прошёл проверку внутренней согласованности."
        )

    manifest_path = source / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    if _sha256(manifest_bytes) != verification.get("manifest_sha256"):
        raise OfflineRecoveryError(
            "Manifest backup изменился после проверки; восстановление остановлено."
        )
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise OfflineRecoveryError("Manifest backup повреждён.") from exc

    # mkdir is exclusive: a path created concurrently cannot be overwritten.
    target.mkdir(exist_ok=False)
    restored_names: set[str] = set()
    for entry in manifest["files"]:
        if not entry["present"]:
            continue
        name = entry["file"]
        source_file = source / name
        target_file = target / name
        if source_file.is_symlink() or not source_file.is_file():
            raise OfflineRecoveryError(
                f"Backup-файл изменился после проверки: {name}. Частичная копия сохранена."
            )
        try:
            payload = source_file.read_bytes()
        except OSError as exc:
            raise OfflineRecoveryError(
                f"Backup-файл нельзя прочитать: {name}. Частичная копия сохранена."
            ) from exc
        if len(payload) != entry["size_bytes"] or _sha256(payload) != entry["sha256"]:
            raise OfflineRecoveryError(
                f"Контрольная сумма изменилась во время восстановления: {name}. "
                "Частичная копия сохранена."
            )
        with target_file.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        restored_names.add(name)

    if {path.name for path in target.iterdir()} != restored_names:
        raise OfflineRecoveryError(
            "Состав восстановленной копии не совпал с manifest; копия сохранена для диагностики."
        )
    for entry in manifest["files"]:
        if not entry["present"]:
            continue
        payload = (target / entry["file"]).read_bytes()
        if len(payload) != entry["size_bytes"] or _sha256(payload) != entry["sha256"]:
            raise OfflineRecoveryError(
                f"Восстановленный файл не прошёл повторную проверку: {entry['file']}. "
                "Копия сохранена для диагностики."
            )

    lock_key = hashlib.sha256(str(target).encode("utf-8")).hexdigest()
    diagnosis_lock = InterProcessFileLock(
        Path(tempfile.gettempdir())
        / "SteamCartBotOfflineRecovery"
        / f"restore-diagnosis-{lock_key}.lock",
        timeout=15,
    )
    diagnosis = diagnose_data_directory(target, lock=diagnosis_lock)
    blocking_findings = [
        finding for finding in diagnosis["findings"]
        if finding.get("risk") in {"CRITICAL", "HIGH"}
    ]
    if diagnosis["wal"].get("status") != "completed" or blocking_findings:
        raise OfflineRecoveryError(
            "Восстановленная копия не прошла итоговую диагностику; "
            "она оставлена в указанном каталоге для ручной проверки."
        )
    return {
        "restored": True,
        "restored_directory": str(target),
        "files_restored": len(restored_names),
        "backup_manifest_sha256": verification["manifest_sha256"],
        "recovery_assessment": assessment,
        "notice": (
            "Создана изолированная копия. Это не доказывает, что backup самый новый; "
            "перед запуском требуется сверка истории заказов и состояния площадок."
        ),
    }


def _lock_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path(tempfile.gettempdir())
    return base / "SteamCartBotOfflineRecovery" / "instance.lock"


def _timestamped_backup_path(destination: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return destination / f"steam-cart-bot-backup-{timestamp}"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline read-only diagnostics and verified backup for Steam Cart Bot data. "
            "The tool never repairs or overwrites runtime files."
        )
    )
    subparsers = parser.add_subparsers(dest="mode", required=True)

    for mode in ("diagnose", "report"):
        command = subparsers.add_parser(mode)
        command.add_argument("--data-dir", required=True, type=Path)

    backup = subparsers.add_parser("backup")
    backup.add_argument("--data-dir", required=True, type=Path)
    backup.add_argument("--destination", required=True, type=Path)

    verify = subparsers.add_parser("verify")
    verify.add_argument("--backup-dir", required=True, type=Path)

    restore = subparsers.add_parser("restore")
    restore.add_argument("--backup-dir", required=True, type=Path)
    restore.add_argument("--destination", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        instance_lock = InterProcessFileLock(
            _lock_path(), timeout=15
        )
        with instance_lock:
            if args.mode == "verify":
                result = verify_backup(args.backup_dir)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                recovery_ok = (
                    result.get("recovery_assessment", {}).get("status")
                    == "internally_consistent"
                )
                return 0 if result["valid"] and recovery_ok else 2
            if args.mode == "restore":
                result = restore_backup_to_new_directory(
                    args.backup_dir,
                    args.destination,
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0

            data_dir = args.data_dir.expanduser().resolve()
            if not data_dir.is_dir():
                raise OfflineRecoveryError(
                    "Runtime-каталог не существует или недоступен."
                )
            shared_data_lock = InterProcessFileLock(
                data_dir / ".steam-cart-bot.lock",
                timeout=15,
            )
            with shared_data_lock:
                lock = shared_data_lock
                if args.mode == "backup":
                    result = create_backup(
                        data_dir,
                        _timestamped_backup_path(args.destination.expanduser().resolve()),
                        lock=lock,
                    )
                else:
                    result = diagnose_data_directory(data_dir, lock=lock)
        if args.mode == "diagnose":
            result = {
                "tool": result["tool"],
                "generated_at": result["generated_at"],
                "data_directory": result["data_directory"],
                "mode": result["mode"],
                "wal": result["wal"],
                "summary": result["summary"],
                "findings": result["findings"],
                "notice": result["notice"],
            }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.mode == "diagnose":
            return 0 if result["summary"]["highest_risk"] in {"NONE", "LOW"} else 2
        return 0
    except (
        OfflineRecoveryError,
        AssetReleaseTransactionError,
        SharedDataLockError,
        OSError,
    ) as exc:
        print(
            json.dumps(
                {
                    "error": str(exc),
                    "action": "No automatic changes were made to runtime files.",
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
