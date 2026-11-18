"""Write-ahead transactions for returning verified Steam assets to stock."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable
from steam_accounts import is_account_cache_name


_JOURNAL_VERSION = 3
_PREVIOUS_JOURNAL_VERSION = 2
_LEGACY_JOURNAL_VERSION = 1
_AUDIT_VERSION = 1
_AUDIT_GENESIS = "0" * 64


class AssetReleaseTransactionError(RuntimeError):
    """Raised when an asset-release transaction cannot safely commit or recover."""


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _entry_digest(entry: dict) -> str:
    return _sha256(
        _canonical_json(
            {key: value for key, value in entry.items() if key != "entry_hash"}
        )
    )


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


class AssetReleaseTransactionJournal:
    """Persist intent before atomically replacing each member of a file set.

    Every target carries its expected old and new digest. Recovery accepts only
    either version, so unrelated/manual edits stop recovery rather than being
    overwritten. Callers must hold the shared interprocess lock for the entire
    operation; recovery is safe to repeat after process termination.
    """

    def __init__(
        self,
        data_dir: str | os.PathLike[str],
        *,
        allowed_targets: set[str],
        lock,
        allow_account_caches: bool = False,
    ):
        self.data_dir = Path(data_dir).resolve()
        self.path = self.data_dir / "asset_release_transactions.json"
        self.allowed_targets = frozenset(allowed_targets)
        self.allow_account_caches = allow_account_caches
        self.lock = lock

    def _allowed_target(self, name: object) -> bool:
        return isinstance(name, str) and (
            name in self.allowed_targets
            or (self.allow_account_caches and is_account_cache_name(name))
        )

    def _read_journal(self) -> dict:
        try:
            handle = self.path.open("r", encoding="utf-8")
        except FileNotFoundError:
            return {
                "version": _JOURNAL_VERSION,
                "pending": None,
                "last_completed": None,
                "verified_files": {},
            }
        except OSError as exc:
            raise AssetReleaseTransactionError(
                "Журнал транзакций освобождения недоступен."
            ) from exc
        try:
            with handle:
                journal = json.load(handle)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AssetReleaseTransactionError(
                "Журнал транзакций освобождения повреждён или недоступен."
            ) from exc
        if not isinstance(journal, dict):
            raise AssetReleaseTransactionError(
                "Структура журнала транзакций освобождения некорректна."
            )
        version = journal.get("version")
        if version == _LEGACY_JOURNAL_VERSION and set(journal) == {"version", "pending"}:
            journal = {
                "version": _JOURNAL_VERSION,
                "pending": journal["pending"],
                "last_completed": {
                    "transaction_id": None,
                    "completed_at": None,
                    "format_version": _LEGACY_JOURNAL_VERSION,
                    "files": [],
                },
                "verified_files": {},
            }
        elif (
            version == _PREVIOUS_JOURNAL_VERSION
            and set(journal) == {"version", "pending", "last_completed"}
        ):
            journal = {
                "version": _JOURNAL_VERSION,
                "pending": journal["pending"],
                "last_completed": journal["last_completed"],
                "verified_files": {},
            }
        elif (
            version != _JOURNAL_VERSION
            or set(journal)
            != {"version", "pending", "last_completed", "verified_files"}
        ):
            raise AssetReleaseTransactionError(
                "Структура журнала транзакций освобождения некорректна."
            )
        pending = journal["pending"]
        if pending is not None:
            self._validate_pending(pending)
        self._validate_last_completed(journal["last_completed"])
        self._validate_verified_files(journal["verified_files"])
        completed = journal["last_completed"]
        if (
            completed is not None
            and completed.get("format_version") == _JOURNAL_VERSION
        ):
            for item in completed["files"]:
                metadata = journal["verified_files"].get(item["name"])
                if (
                    metadata is None
                    or metadata["transaction_id"] != completed["transaction_id"]
                    or metadata["completed_at"] != completed["completed_at"]
                    or metadata["sha256"] != item["sha256"]
                    or metadata["size_bytes"] != item["size_bytes"]
                ):
                    raise AssetReleaseTransactionError(
                        "Контрольные суммы завершённой транзакции не согласованы."
                    )
        return journal

    def _validate_last_completed(self, completed: object) -> None:
        if completed is None:
            return
        if (
            isinstance(completed, dict)
            and completed.get("format_version") == _LEGACY_JOURNAL_VERSION
            and set(completed)
            == {"transaction_id", "completed_at", "format_version", "files"}
            and completed.get("transaction_id") is None
            and completed.get("completed_at") is None
            and completed["files"] == []
        ):
            return
        if (
            isinstance(completed, dict)
            and set(completed) == {"transaction_id", "completed_at", "files"}
            and isinstance(completed.get("transaction_id"), str)
            and re.fullmatch(r"[0-9a-f]{32}", completed["transaction_id"])
            and isinstance(completed.get("completed_at"), int)
            and not isinstance(completed.get("completed_at"), bool)
            and completed["completed_at"] >= 0
            and isinstance(completed.get("files"), list)
            and completed["files"]
            and all(
                self._allowed_target(name)
                for name in completed["files"]
            )
            and len(completed["files"]) == len(set(completed["files"]))
        ):
            return
        if (
            not isinstance(completed, dict)
            or set(completed)
            != {
                "transaction_id",
                "completed_at",
                "format_version",
                "files",
            }
            or not isinstance(completed.get("transaction_id"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", completed["transaction_id"])
            or not isinstance(completed.get("completed_at"), int)
            or isinstance(completed.get("completed_at"), bool)
            or completed["completed_at"] < 0
            or completed.get("format_version") != _JOURNAL_VERSION
            or not isinstance(completed.get("files"), list)
            or not completed["files"]
            or any(
                not isinstance(item, dict)
                or set(item) != {"name", "sha256", "size_bytes"}
                or not isinstance(item.get("name"), str)
                or not self._allowed_target(item["name"])
                or not isinstance(item.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                or not isinstance(item.get("size_bytes"), int)
                or isinstance(item.get("size_bytes"), bool)
                or item["size_bytes"] < 0
                for item in completed["files"]
            )
            or len(
                [item["name"] for item in completed["files"] if isinstance(item, dict)]
            )
            != len(
                set(
                    item["name"]
                    for item in completed["files"]
                    if isinstance(item, dict) and isinstance(item.get("name"), str)
                )
            )
        ):
            raise AssetReleaseTransactionError(
                "Сведения о последней завершённой транзакции повреждены."
            )

    def _validate_verified_files(self, verified_files: object) -> None:
        if not isinstance(verified_files, dict):
            raise AssetReleaseTransactionError(
                "Сведения о контрольных суммах завершённых файлов повреждены."
            )
        for name, metadata in verified_files.items():
            if (
                not self._allowed_target(name)
                or not isinstance(metadata, dict)
                or set(metadata)
                != {
                    "transaction_id",
                    "sha256",
                    "size_bytes",
                    "format_version",
                    "completed_at",
                }
                or not isinstance(metadata.get("transaction_id"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", metadata["transaction_id"])
                or not isinstance(metadata.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", metadata["sha256"])
                or not isinstance(metadata.get("size_bytes"), int)
                or isinstance(metadata.get("size_bytes"), bool)
                or metadata["size_bytes"] < 0
                or metadata.get("format_version") != _JOURNAL_VERSION
                or not isinstance(metadata.get("completed_at"), int)
                or isinstance(metadata.get("completed_at"), bool)
                or metadata["completed_at"] < 0
            ):
                raise AssetReleaseTransactionError(
                    "Контрольные суммы завершённых файлов повреждены."
                )

    def _assert_checkpoints_current(
        self, journal: dict, *, excluded: set[str] | None = None
    ) -> None:
        excluded = excluded or set()
        for name, metadata in journal["verified_files"].items():
            if name in excluded:
                continue
            try:
                payload = self._target_path(name).read_bytes()
            except OSError as exc:
                raise AssetReleaseTransactionError(
                    f"Контрольная точка WAL не может быть проверена для {name}."
                ) from exc
            if (
                len(payload) != metadata["size_bytes"]
                or _sha256(payload) != metadata["sha256"]
            ):
                raise AssetReleaseTransactionError(
                    f"Файл {name} изменён после последней WAL-контрольной точки; "
                    "изменяющая операция заблокирована."
                )

    def diagnose(self) -> dict:
        """Return a secret-free, read-only assessment of the WAL and target files."""
        with self.lock:
            try:
                journal = self._read_journal()
            except AssetReleaseTransactionError as exc:
                raw = self._read_raw_for_diagnostics()
                pending = raw.get("pending") if isinstance(raw, dict) else None
                transaction_id = (
                    pending.get("transaction_id")
                    if isinstance(pending, dict)
                    and isinstance(pending.get("transaction_id"), str)
                    and re.fullmatch(r"[0-9a-f]{32}", pending["transaction_id"])
                    else None
                )
                updates = pending.get("updates") if isinstance(pending, dict) else None
                names = []
                if isinstance(updates, list):
                    names = sorted({
                        item["name"] for item in updates
                        if isinstance(item, dict)
                        and isinstance(item.get("name"), str)
                        and self._allowed_target(item["name"])
                    })
                return {
                    "status": "ambiguous",
                    "transaction_id": transaction_id,
                    "stage": "WAL validation failed",
                    "files": [
                        {"name": name, "state": "not inspected"}
                        for name in names
                    ],
                    "issues": [str(exc)],
                    "recommended_action": (
                        "Stop writes and require manual inspection; do not edit the WAL."
                    ),
                }

            pending = journal["pending"]
            if pending is None:
                completed = journal["last_completed"]
                if completed is None:
                    return {
                        "status": "idle",
                        "transaction_id": None,
                        "stage": "No pending transaction",
                        "files": [],
                        "issues": [],
                        "recommended_action": "No recovery is needed.",
                    }
                if completed.get("format_version") == _LEGACY_JOURNAL_VERSION:
                    return {
                        "status": "legacy_unverifiable",
                        "transaction_id": None,
                        "stage": "Legacy WAL v1 contains no completion checksums",
                        "files": [],
                        "issues": [
                            "Проверка завершённых файлов невозможна: в старом WAL нет контрольных сумм."
                        ],
                        "recommended_action": (
                            "Сохранить текущие файлы и сверить их с проверенной резервной копией."
                        ),
                    }
                if completed.get("format_version") is None:
                    return {
                        "status": "legacy_unverifiable",
                        "transaction_id": completed["transaction_id"],
                        "stage": "Legacy WAL v2 contains no completion checksums",
                        "files": [
                            {"name": name, "state": "verification unavailable"}
                            for name in completed["files"]
                        ],
                        "issues": [
                            "Проверка завершённых файлов невозможна: WAL v2 не сохранял итоговые контрольные суммы."
                        ],
                        "recommended_action": (
                            "Сохранить текущие файлы и сверить их с проверенной резервной копией."
                        ),
                    }
                verified_files = journal["verified_files"]
                files = []
                issues = []
                for name, metadata in sorted(verified_files.items()):
                    target = self._target_path(name)
                    try:
                        payload = target.read_bytes()
                        digest = _sha256(payload)
                        size_bytes = len(payload)
                    except FileNotFoundError:
                        digest = None
                        size_bytes = None
                        state = "missing"
                    except OSError:
                        digest = None
                        size_bytes = None
                        state = "unreadable"
                    else:
                        state = (
                            "verified"
                            if digest == metadata["sha256"]
                            and size_bytes == metadata["size_bytes"]
                            else "changed since latest WAL snapshot"
                        )
                    if state != "verified":
                        issues.append(f"{name}: {state}")
                    files.append(
                        {
                            "name": name,
                            "state": state,
                            "transaction_id": metadata["transaction_id"],
                            "sha256": metadata["sha256"],
                            "size_bytes": metadata["size_bytes"],
                            "format_version": metadata["format_version"],
                        }
                    )
                if issues:
                    return {
                        "status": "integrity_mismatch",
                        "transaction_id": completed["transaction_id"],
                        "stage": "Completed-file checksum mismatch",
                        "files": files,
                        "issues": issues,
                        "recommended_action": (
                            "Не восстанавливать автоматически. Сохранить оригиналы и сравнить с backup."
                        ),
                    }
                return {
                    "status": "completed",
                    "transaction_id": completed["transaction_id"],
                    "stage": "All target files verified; WAL finalized",
                    "files": files,
                    "issues": [],
                    "recommended_action": "No recovery is needed.",
                }

            try:
                self._assert_checkpoints_current(
                    journal,
                    excluded={item["name"] for item in pending["updates"]},
                )
            except AssetReleaseTransactionError as exc:
                return {
                    "status": "ambiguous",
                    "transaction_id": pending["transaction_id"],
                    "stage": "An unrelated target differs from its WAL checkpoint",
                    "files": [
                        {"name": name, "state": "not inspected"}
                        for name in sorted(journal["verified_files"])
                        if name
                        not in {item["name"] for item in pending["updates"]}
                    ],
                    "issues": [str(exc)],
                    "recommended_action": (
                        "Stop writes; preserve the pending transaction and manually inspect the changed file."
                    ),
                }

            file_states = []
            issues = []
            states = []
            for update in pending["updates"]:
                name = update["name"]
                target = self._target_path(name)
                try:
                    actual_digest = _sha256(target.read_bytes())
                    actual_state = (
                        "expected new"
                        if actual_digest == update["after_sha256"]
                        else "expected old"
                        if actual_digest == update["before_sha256"]
                        else "unexpected content"
                    )
                except FileNotFoundError:
                    actual_state = (
                        "expected old"
                        if update["before_sha256"] is None
                        else "missing file"
                    )
                except OSError:
                    actual_state = "unreadable"
                file_states.append({"name": name, "state": actual_state})
                states.append(actual_state)
                if actual_state in {"unexpected content", "missing file", "unreadable"}:
                    issues.append(f"{name}: {actual_state}")

            if issues:
                status = "ambiguous"
                stage = "Target state does not match the WAL intent"
                recommendation = (
                    "Stop writes and require manual inspection; automatic recovery is blocked."
                )
            elif all(state == "expected new" for state in states):
                status = "recoverable"
                stage = "All target files applied; WAL cleanup is pending"
                recommendation = "Finalize the validated WAL under the shared lock."
            else:
                status = "recoverable"
                stage = "Intent is valid; some target files still have the expected old state"
                recommendation = "Replay the validated updates under the shared lock."
            return {
                "status": status,
                "transaction_id": pending["transaction_id"],
                "stage": stage,
                "files": file_states,
                "issues": issues,
                "recommended_action": recommendation,
            }

    def _read_raw_for_diagnostics(self) -> object:
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None

    def _validate_pending(self, pending: object) -> None:
        if not isinstance(pending, dict) or set(pending) != {
            "transaction_id",
            "created_at",
            "updates",
            "intent_hash",
        }:
            raise AssetReleaseTransactionError("Намерение транзакции повреждено.")
        transaction_id = pending.get("transaction_id")
        created_at = pending.get("created_at")
        updates = pending.get("updates")
        if (
            not isinstance(transaction_id, str)
            or len(transaction_id) != 32
            or any(char not in "0123456789abcdef" for char in transaction_id)
            or not isinstance(created_at, int)
            or isinstance(created_at, bool)
            or created_at < 0
            or not isinstance(updates, list)
            or not updates
        ):
            raise AssetReleaseTransactionError("Поля намерения транзакции повреждены.")

        seen = set()
        for update in updates:
            if not isinstance(update, dict) or set(update) != {
                "name",
                "before_sha256",
                "after_sha256",
                "content",
            }:
                raise AssetReleaseTransactionError("Изменение файла в транзакции повреждено.")
            name = update.get("name")
            before_digest = update.get("before_sha256")
            after_digest = update.get("after_sha256")
            content = update.get("content")
            if (
                not isinstance(name, str)
                or not self._allowed_target(name)
                or name in seen
                or not isinstance(after_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", after_digest)
                or not isinstance(content, str)
                or _sha256(content.encode("utf-8")) != after_digest
                or (
                    before_digest is not None
                    and (
                        not isinstance(before_digest, str)
                        or not re.fullmatch(r"[0-9a-f]{64}", before_digest)
                    )
                )
            ):
                raise AssetReleaseTransactionError("Контрольная сумма транзакции не совпадает.")
            seen.add(name)

        digest_payload = {
            key: value for key, value in pending.items() if key != "intent_hash"
        }
        if pending["intent_hash"] != _sha256(_canonical_json(digest_payload)):
            raise AssetReleaseTransactionError("Контрольная сумма намерения повреждена.")

    def has_pending(self) -> bool:
        with self.lock:
            return self._read_journal()["pending"] is not None

    def recover_pending(self) -> bool:
        """Complete a prepared transaction idempotently; return whether one existed."""
        with self.lock:
            journal = self._read_journal()
            pending = journal["pending"]
            if pending is None:
                return False
            self._assert_checkpoints_current(
                journal,
                excluded={item["name"] for item in pending["updates"]},
            )
            diagnosis = self._diagnose_valid_pending(pending)
            if diagnosis["status"] != "recoverable":
                raise AssetReleaseTransactionError(
                    "Состояние файлов неоднозначно; автоматическое восстановление запрещено."
                )
            self._apply_pending(pending)
            self._write_journal(
                self._completion_journal(journal, pending)
            )
            return True

    def recover_pending_with_audit(
        self,
        *,
        transaction_id: str,
        admin_telegram_id: int,
        audit: AssetReleaseRecoveryAudit,
        timestamp: int | None = None,
    ) -> tuple[dict, dict]:
        """Audit an explicit admin decision before applying a revalidated intent."""
        with self.lock:
            diagnosis = self.diagnose()
            if (
                diagnosis["status"] != "recoverable"
                or diagnosis["transaction_id"] != transaction_id
            ):
                raise AssetReleaseTransactionError(
                    "Транзакция изменилась или не допускает безопасное восстановление."
                )
            audit_entry = audit.append_authorized_recovery(
                transaction_id=transaction_id,
                admin_telegram_id=admin_telegram_id,
                files=[item["name"] for item in diagnosis["files"]],
                timestamp=timestamp,
            )
            if not self.recover_pending():
                raise AssetReleaseTransactionError(
                    "Ожидаемая WAL-транзакция больше не является незавершённой."
                )
            return self.diagnose(), audit_entry

    def _diagnose_valid_pending(self, pending: dict) -> dict:
        states = []
        for update in pending["updates"]:
            target = self._target_path(update["name"])
            try:
                digest = _sha256(target.read_bytes())
                state = (
                    "expected new"
                    if digest == update["after_sha256"]
                    else "expected old"
                    if digest == update["before_sha256"]
                    else "unexpected content"
                )
            except FileNotFoundError:
                state = (
                    "expected old"
                    if update["before_sha256"] is None
                    else "missing file"
                )
            except OSError:
                state = "unreadable"
            states.append(state)
        return {
            "status": "recoverable"
            if all(state in {"expected old", "expected new"} for state in states)
            else "ambiguous"
        }

    def commit(
        self,
        transaction_id: str,
        updates: dict[str, object],
        *,
        after_file_replace: Callable[[str], None] | None = None,
    ) -> None:
        """Write durable intent and finish all supplied JSON-file replacements."""
        with self.lock:
            journal = self._read_journal()
            if journal["pending"] is not None:
                self._assert_checkpoints_current(
                    journal,
                    excluded={
                        item["name"] for item in journal["pending"]["updates"]
                    },
                )
                self._apply_pending(journal["pending"])
                journal = self._completion_journal(
                    journal, journal["pending"]
                )
                self._write_journal(journal)

            self._assert_checkpoints_current(journal)
            if (
                not isinstance(transaction_id, str)
                or len(transaction_id) != 32
                or any(char not in "0123456789abcdef" for char in transaction_id)
            ):
                raise AssetReleaseTransactionError("Transaction ID некорректен.")
            if not updates or any(not self._allowed_target(name) for name in updates):
                raise AssetReleaseTransactionError(
                    "Транзакция содержит недопустимые или пустые целевые файлы."
                )

            staged_updates = []
            for name in sorted(updates):
                target = self._target_path(name)
                try:
                    old_bytes = target.read_bytes()
                    before_digest = _sha256(old_bytes)
                except FileNotFoundError:
                    before_digest = None
                except OSError as exc:
                    raise AssetReleaseTransactionError(
                        f"Не удалось прочитать файл {name} перед транзакцией."
                    ) from exc

                content = json.dumps(
                    updates[name], ensure_ascii=False, indent=2
                )
                encoded = content.encode("utf-8")
                staged_updates.append({
                    "name": name,
                    "before_sha256": before_digest,
                    "after_sha256": _sha256(encoded),
                    "content": content,
                })

            pending = {
                "transaction_id": transaction_id,
                "created_at": int(time.time()),
                "updates": staged_updates,
            }
            pending["intent_hash"] = _sha256(_canonical_json(pending))
            self._validate_pending(pending)
            self._write_journal({
                "version": _JOURNAL_VERSION,
                "pending": pending,
                "last_completed": journal["last_completed"],
                "verified_files": journal["verified_files"],
            })
            self._apply_pending(pending, after_file_replace=after_file_replace)
            self._write_journal(self._completion_journal(journal, pending))

    def _completion_journal(self, journal: dict, pending: dict) -> dict:
        completed_at = int(time.time())
        updated_files = dict(journal["verified_files"])
        for update in pending["updates"]:
            name = update["name"]
            target = self._target_path(name)
            try:
                payload = target.read_bytes()
            except FileNotFoundError:
                raise AssetReleaseTransactionError(
                    f"Файл {name} исчез перед фиксацией завершённой транзакции."
                )
            except OSError as exc:
                raise AssetReleaseTransactionError(
                    f"Не удалось проверить {name} перед фиксацией завершения."
                ) from exc
            digest = _sha256(payload)
            if digest != update["after_sha256"]:
                raise AssetReleaseTransactionError(
                    f"Файл {name} не совпадает с WAL после применения."
                )
            updated_files[name] = {
                "transaction_id": pending["transaction_id"],
                "sha256": digest,
                "size_bytes": len(payload),
                "format_version": _JOURNAL_VERSION,
                "completed_at": completed_at,
            }

        completed_files = []
        for update in pending["updates"]:
            name = update["name"]
            metadata = updated_files.get(name)
            if metadata is None:
                raise AssetReleaseTransactionError(
                    f"Не удалось зафиксировать контрольную сумму файла {name}."
                )
            completed_files.append(
                {
                    "name": name,
                    "sha256": metadata["sha256"],
                    "size_bytes": metadata["size_bytes"],
                }
            )
        return {
            "version": _JOURNAL_VERSION,
            "pending": None,
            "last_completed": {
                "transaction_id": pending["transaction_id"],
                "completed_at": completed_at,
                "format_version": _JOURNAL_VERSION,
                "files": completed_files,
            },
            "verified_files": updated_files,
        }

    def _apply_pending(
        self,
        pending: dict,
        *,
        after_file_replace: Callable[[str], None] | None = None,
    ) -> None:
        self._validate_pending(pending)
        if self._diagnose_valid_pending(pending)["status"] != "recoverable":
            raise AssetReleaseTransactionError(
                "Состояние файлов неоднозначно; изменения заблокированы."
            )
        for update in pending["updates"]:
            target = self._target_path(update["name"])
            try:
                current = target.read_bytes()
                current_digest = _sha256(current)
            except FileNotFoundError:
                current_digest = None
            except OSError as exc:
                raise AssetReleaseTransactionError(
                    f"Не удалось проверить файл {update['name']} при recovery."
                ) from exc

            if current_digest == update["after_sha256"]:
                continue
            if current_digest != update["before_sha256"]:
                raise AssetReleaseTransactionError(
                    f"Файл {update['name']} изменён вне ожидаемой транзакции; "
                    "нужна ручная проверка."
                )

            _atomic_write(target, update["content"].encode("utf-8"))
            try:
                persisted_digest = _sha256(target.read_bytes())
            except OSError as exc:
                raise AssetReleaseTransactionError(
                    f"Не удалось проверить сохранение файла {update['name']}."
                ) from exc
            if persisted_digest != update["after_sha256"]:
                raise AssetReleaseTransactionError(
                    f"Сохранённый файл {update['name']} не прошёл проверку."
                )
            if after_file_replace is not None:
                after_file_replace(update["name"])

    def _target_path(self, name: str) -> Path:
        if not self._allowed_target(name):
            raise AssetReleaseTransactionError("Недопустимый путь файла транзакции.")
        target = (self.data_dir / name).resolve()
        if target.parent != self.data_dir:
            raise AssetReleaseTransactionError("Путь файла вышел за пределы runtime-каталога.")
        return target

    def _write_journal(self, journal: dict) -> None:
        journal = {
            "version": _JOURNAL_VERSION,
            "pending": journal.get("pending"),
            "last_completed": journal.get("last_completed"),
            "verified_files": journal.get("verified_files", {}),
        }
        payload = json.dumps(
            journal, ensure_ascii=False, indent=2
        ).encode("utf-8")
        try:
            _atomic_write(self.path, payload)
        except OSError as exc:
            raise AssetReleaseTransactionError(
                "Не удалось устойчиво сохранить журнал транзакции."
            ) from exc


class AssetReleaseRecoveryAudit:
    """Hash-chain log for authorized manual recovery decisions."""

    _FIELDS = {
        "operation_id",
        "transaction_id",
        "admin_telegram_id",
        "timestamp",
        "decision",
        "files",
        "sequence",
        "previous_hash",
        "entry_hash",
    }

    def __init__(self, data_dir: str | os.PathLike[str], *, lock):
        self.path = Path(data_dir).resolve() / "asset_release_recovery_audit.json"
        self.lock = lock

    def _read(self) -> dict:
        try:
            handle = self.path.open("r", encoding="utf-8")
        except FileNotFoundError:
            return {"version": _AUDIT_VERSION, "entries": [], "head": _AUDIT_GENESIS}
        except OSError as exc:
            raise AssetReleaseTransactionError(
                "Журнал административного recovery-аудита недоступен."
            ) from exc
        try:
            with handle:
                audit = json.load(handle)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AssetReleaseTransactionError(
                "Журнал административного recovery-аудита повреждён или недоступен."
            ) from exc
        if (
            not isinstance(audit, dict)
            or set(audit) != {"version", "entries", "head"}
            or audit.get("version") != _AUDIT_VERSION
            or not isinstance(audit.get("entries"), list)
            or not isinstance(audit.get("head"), str)
        ):
            raise AssetReleaseTransactionError(
                "Структура recovery-аудита некорректна."
            )
        previous_hash = _AUDIT_GENESIS
        operations = set()
        transactions = set()
        for sequence, entry in enumerate(audit["entries"], start=1):
            if not isinstance(entry, dict) or set(entry) != self._FIELDS:
                raise AssetReleaseTransactionError(
                    "Запись recovery-аудита повреждена."
                )
            operation_id = entry.get("operation_id")
            transaction_id = entry.get("transaction_id")
            files = entry.get("files")
            if (
                not isinstance(operation_id, str)
                or not re.fullmatch(r"[0-9a-f]{32}", operation_id)
                or operation_id in operations
                or not isinstance(transaction_id, str)
                or not re.fullmatch(r"[0-9a-f]{32}", transaction_id)
                or transaction_id in transactions
                or not isinstance(entry.get("admin_telegram_id"), int)
                or isinstance(entry.get("admin_telegram_id"), bool)
                or entry["admin_telegram_id"] <= 0
                or not isinstance(entry.get("timestamp"), int)
                or isinstance(entry.get("timestamp"), bool)
                or entry["timestamp"] < 0
                or entry.get("decision") != "authorized_safe_recovery"
                or not isinstance(files, list)
                or not files
                or any(not isinstance(name, str) or not name for name in files)
                or len(files) != len(set(files))
                or entry.get("sequence") != sequence
                or entry.get("previous_hash") != previous_hash
                or not isinstance(entry.get("entry_hash"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["entry_hash"])
                or _entry_digest(entry) != entry["entry_hash"]
            ):
                raise AssetReleaseTransactionError(
                    "Поля recovery-аудита некорректны."
                )
            operations.add(operation_id)
            transactions.add(transaction_id)
            previous_hash = entry["entry_hash"]
        if audit["head"] != previous_hash:
            raise AssetReleaseTransactionError(
                "Контрольная сумма recovery-аудита не совпадает."
            )
        return audit

    def append_authorized_recovery(
        self,
        *,
        transaction_id: str,
        admin_telegram_id: int,
        files: list[str],
        timestamp: int | None = None,
    ) -> dict:
        with self.lock:
            audit = self._read()
            if not re.fullmatch(r"[0-9a-f]{32}", str(transaction_id)):
                raise AssetReleaseTransactionError(
                    "Transaction ID для recovery-аудита некорректен."
                )
            if (
                not isinstance(admin_telegram_id, int)
                or isinstance(admin_telegram_id, bool)
                or admin_telegram_id <= 0
                or not isinstance(files, list)
                or not files
                or any(not isinstance(name, str) or not name for name in files)
                or len(files) != len(set(files))
            ):
                raise AssetReleaseTransactionError(
                    "Данные административного решения некорректны."
                )
            existing = next(
                (
                    entry
                    for entry in audit["entries"]
                    if entry["transaction_id"] == transaction_id
                ),
                None,
            )
            if existing is not None:
                if existing["files"] != sorted(files):
                    raise AssetReleaseTransactionError(
                        "Transaction ID уже аудирован с другим набором файлов."
                    )
                return existing
            event = {
                "operation_id": uuid.uuid4().hex,
                "transaction_id": transaction_id,
                "admin_telegram_id": admin_telegram_id,
                "timestamp": int(time.time()) if timestamp is None else timestamp,
                "decision": "authorized_safe_recovery",
                "files": sorted(files),
                "sequence": len(audit["entries"]) + 1,
                "previous_hash": audit["head"],
            }
            if (
                not isinstance(event["timestamp"], int)
                or isinstance(event["timestamp"], bool)
                or event["timestamp"] < 0
            ):
                raise AssetReleaseTransactionError(
                    "Временная метка recovery-аудита некорректна."
                )
            event["entry_hash"] = _entry_digest(event)
            audit["entries"].append(event)
            audit["head"] = event["entry_hash"]
            try:
                _atomic_write(
                    self.path,
                    json.dumps(audit, ensure_ascii=False, indent=2).encode("utf-8"),
                )
            except OSError as exc:
                raise AssetReleaseTransactionError(
                    "Не удалось записать recovery-аудит; восстановление не выполнялось."
                ) from exc
            return event
