import json
import hashlib
import multiprocessing
import os
import uuid
from pathlib import Path

import pytest

import asset_release_transactions
from asset_release_transactions import (
    AssetReleaseRecoveryAudit,
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from delivery_reconciliation import is_reconciliation_admin
from shared_storage_lock import InterProcessFileLock


LOCK_NAME = ".wal-test.lock"
TARGET_NAME = "ledger.json"
TARGET_CONTENT = {"orders": {"order-1": "reserved"}}


def _make_journal(data_dir, timeout=3):
    data_dir = Path(data_dir)
    lock = InterProcessFileLock(data_dir / LOCK_NAME, timeout=timeout)
    journal = AssetReleaseTransactionJournal(
        data_dir, allowed_targets={TARGET_NAME}, lock=lock
    )
    audit = AssetReleaseRecoveryAudit(data_dir, lock=lock)
    return lock, journal, audit


def _write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def _create_pending(journal, *, transaction_id=None):
    transaction_id = transaction_id or uuid.uuid4().hex
    original_apply = journal._apply_pending
    journal._apply_pending = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        OSError("simulated interruption")
    )
    try:
        with pytest.raises(OSError):
            journal.commit(
                transaction_id,
                {TARGET_NAME: {"orders": {"order-1": "committed"}}},
            )
    finally:
        journal._apply_pending = original_apply
    return transaction_id


def _audit_and_recover_worker(data_dir, barrier, results):
    _, journal, audit = _make_journal(data_dir, timeout=8)
    barrier.wait()
    try:
        result = journal.diagnose()
        after, event = journal.recover_pending_with_audit(
            transaction_id=result["transaction_id"],
            admin_telegram_id=42,
            audit=audit,
        )
        results.put(("recovered", after["status"], event["transaction_id"]))
    except AssetReleaseTransactionError as exc:
        results.put(("rejected", str(exc)))


def _diagnose_worker(data_dir, barrier, results):
    _, journal, _ = _make_journal(data_dir, timeout=8)
    barrier.wait()
    diagnosis = journal.diagnose()
    results.put(("diagnosed", diagnosis["status"]))


def _commit_worker(data_dir, barrier, results, value):
    _, journal, _ = _make_journal(data_dir, timeout=8)
    barrier.wait()
    transaction_id = uuid.uuid4().hex
    journal.commit(transaction_id, {TARGET_NAME: {"value": value}})
    results.put(transaction_id)


def test_diagnose_pending_transaction_is_read_only_and_secret_free(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    transaction_id = _create_pending(journal)
    before_target = target.read_bytes()
    before_wal = journal.path.read_bytes()

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "recoverable"
    assert diagnosis["transaction_id"] == transaction_id
    assert diagnosis["files"] == [{"name": TARGET_NAME, "state": "expected old"}]
    assert "replay" in diagnosis["recommended_action"].lower()
    assert target.read_bytes() == before_target
    assert journal.path.read_bytes() == before_wal
    assert "committed" not in json.dumps(diagnosis)


def test_diagnose_completed_transaction_exposes_only_metadata(tmp_path):
    _, journal, _ = _make_journal(tmp_path)
    transaction_id = uuid.uuid4().hex
    journal.commit(transaction_id, {TARGET_NAME: {"token": "do-not-display"}})

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "completed"
    assert diagnosis["transaction_id"] == transaction_id
    target_bytes = (tmp_path / TARGET_NAME).read_bytes()
    assert diagnosis["files"] == [
        {
            "name": TARGET_NAME,
            "state": "verified",
            "transaction_id": transaction_id,
            "sha256": hashlib.sha256(target_bytes).hexdigest(),
            "size_bytes": len(target_bytes),
            "format_version": 3,
        }
    ]
    assert "do-not-display" not in json.dumps(diagnosis)
    completed = json.loads(journal.path.read_text(encoding="utf-8"))["last_completed"]
    assert completed["format_version"] == 3
    assert completed["files"] == [
        {
            "name": TARGET_NAME,
            "sha256": hashlib.sha256(target_bytes).hexdigest(),
            "size_bytes": len(target_bytes),
        }
    ]


def test_completed_target_change_is_reported_without_modifying_original(tmp_path):
    target = tmp_path / TARGET_NAME
    _, journal, _ = _make_journal(tmp_path)
    journal.commit(uuid.uuid4().hex, {TARGET_NAME: {"value": "first"}})
    journal.commit(uuid.uuid4().hex, {TARGET_NAME: {"value": "later legitimate WAL update"}})
    assert journal.diagnose()["status"] == "completed"

    target.write_text('{"value":"changed outside a WAL transaction"}', encoding="utf-8")
    changed_bytes = target.read_bytes()

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "integrity_mismatch"
    assert diagnosis["files"][0]["state"] == "changed since latest WAL snapshot"
    assert target.read_bytes() == changed_bytes
    assert journal.diagnose() == diagnosis


def test_unrelated_wal_commit_does_not_bless_out_of_band_file_change(tmp_path):
    ledger_name = "ledger.json"
    cache_name = "cache.json"
    ledger = tmp_path / ledger_name
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path,
        allowed_targets={ledger_name, cache_name},
        lock=lock,
    )
    journal.commit(uuid.uuid4().hex, {ledger_name: {"orders": {}}})
    original_checkpoint = json.loads(
        journal.path.read_text(encoding="utf-8")
    )["verified_files"][ledger_name]

    ledger.write_text('{"orders":{"manual":"out-of-band"}}', encoding="utf-8")
    with pytest.raises(AssetReleaseTransactionError):
        journal.commit(uuid.uuid4().hex, {cache_name: {"games": {}}})

    current_checkpoint = json.loads(
        journal.path.read_text(encoding="utf-8")
    )["verified_files"][ledger_name]
    diagnosis = journal.diagnose()

    assert current_checkpoint == original_checkpoint
    assert diagnosis["status"] == "integrity_mismatch"
    assert any(item["name"] == ledger_name for item in diagnosis["files"])


def test_commit_fails_closed_instead_of_accepting_out_of_band_change(tmp_path):
    _, journal, _ = _make_journal(tmp_path)
    journal.commit(uuid.uuid4().hex, {TARGET_NAME: {"value": "known"}})
    checkpoint_before = json.loads(
        journal.path.read_text(encoding="utf-8")
    )["verified_files"][TARGET_NAME]
    target = tmp_path / TARGET_NAME
    target.write_text('{"value":"outside WAL"}', encoding="utf-8")
    changed_target = target.read_bytes()
    wal_before_commit = journal.path.read_bytes()

    with pytest.raises(AssetReleaseTransactionError, match="WAL-контрольной точки"):
        journal.commit(uuid.uuid4().hex, {TARGET_NAME: {"value": "new write"}})

    assert target.read_bytes() == changed_target
    assert journal.path.read_bytes() == wal_before_commit
    assert json.loads(journal.path.read_text(encoding="utf-8"))["verified_files"][
        TARGET_NAME
    ] == checkpoint_before


def test_pending_recovery_is_blocked_if_unrelated_checkpoint_changed(tmp_path):
    ledger_name = "ledger.json"
    cache_name = "cache.json"
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path, allowed_targets={ledger_name, cache_name}, lock=lock
    )
    (tmp_path / cache_name).write_text('{"value":"original"}', encoding="utf-8")
    journal.commit(
        uuid.uuid4().hex,
        {
            ledger_name: {"value": "initial"},
            cache_name: {"value": "original"},
        },
    )
    pending_id = uuid.uuid4().hex
    original_apply = journal._apply_pending
    journal._apply_pending = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        OSError("simulated interruption")
    )
    try:
        with pytest.raises(OSError):
            journal.commit(pending_id, {ledger_name: {"value": "pending"}})
    finally:
        journal._apply_pending = original_apply
    cache_path = tmp_path / cache_name
    cache_path.write_text('{"value":"changed outside pending WAL"}', encoding="utf-8")
    unchanged_ledger = (tmp_path / ledger_name).read_bytes()

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "ambiguous"
    assert diagnosis["transaction_id"] == pending_id
    with pytest.raises(
        AssetReleaseTransactionError, match="WAL-контрольной точки"
    ):
        journal.recover_pending()
    assert (tmp_path / ledger_name).read_bytes() == unchanged_ledger
    assert cache_path.read_text(encoding="utf-8") == '{"value":"changed outside pending WAL"}'
    assert journal.has_pending()


def test_wal_updates_only_checkpoints_for_files_in_the_transaction(tmp_path):
    ledger_name = "ledger.json"
    cache_name = "cache.json"
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path,
        allowed_targets={ledger_name, cache_name},
        lock=lock,
    )
    ledger_txid = uuid.uuid4().hex
    journal.commit(ledger_txid, {ledger_name: {"orders": {}}})

    journal.commit(uuid.uuid4().hex, {cache_name: {"games": {}}})

    journal_data = json.loads(journal.path.read_text(encoding="utf-8"))
    assert journal_data["verified_files"][ledger_name]["transaction_id"] == ledger_txid
    assert journal_data["last_completed"]["files"] == [
        {
            "name": cache_name,
            "sha256": hashlib.sha256(
                (tmp_path / cache_name).read_bytes()
            ).hexdigest(),
            "size_bytes": (tmp_path / cache_name).stat().st_size,
        }
    ]


def test_recovery_records_checksums_after_completion_metadata_write_failure(
    tmp_path, monkeypatch
):
    target = tmp_path / TARGET_NAME
    _, journal, _ = _make_journal(tmp_path)
    original_write = asset_release_transactions._atomic_write

    def fail_completion_write(path, payload):
        if path == journal.path:
            candidate = json.loads(payload)
            if candidate["pending"] is None and candidate["last_completed"] is not None:
                raise OSError("simulated completion metadata interruption")
        original_write(path, payload)

    monkeypatch.setattr(
        asset_release_transactions, "_atomic_write", fail_completion_write
    )
    with pytest.raises(AssetReleaseTransactionError):
        journal.commit(uuid.uuid4().hex, {TARGET_NAME: {"value": "committed"}})

    monkeypatch.setattr(asset_release_transactions, "_atomic_write", original_write)
    assert target.exists()
    assert journal.diagnose()["status"] == "recoverable"
    assert journal.recover_pending()
    assert journal.diagnose()["status"] == "completed"
    assert journal.diagnose()["files"][0]["state"] == "verified"


def test_legacy_completed_wal_is_explicitly_unverifiable(tmp_path):
    _, journal, _ = _make_journal(tmp_path)
    transaction_id = uuid.uuid4().hex
    journal.commit(transaction_id, {TARGET_NAME: {"value": "committed"}})
    wal = json.loads(journal.path.read_text(encoding="utf-8"))
    journal.path.write_text(
        json.dumps(
            {
                "version": 2,
                "pending": None,
                "last_completed": {
                    "transaction_id": transaction_id,
                    "completed_at": wal["last_completed"]["completed_at"],
                    "files": [TARGET_NAME],
                },
            }
        ),
        encoding="utf-8",
    )

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "legacy_unverifiable"
    assert diagnosis["transaction_id"] == transaction_id
    assert TARGET_NAME in json.dumps(diagnosis)
    assert "невозможна" in " ".join(diagnosis["issues"]).lower()


def test_legacy_v1_without_pending_is_explicitly_unverifiable(tmp_path):
    _, journal, _ = _make_journal(tmp_path)
    journal.path.write_text(
        json.dumps({"version": 1, "pending": None}),
        encoding="utf-8",
    )

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "legacy_unverifiable"
    assert "v1" in diagnosis["stage"]


def test_corrupt_completed_checksum_metadata_fails_closed(tmp_path):
    _, journal, _ = _make_journal(tmp_path)
    journal.commit(uuid.uuid4().hex, {TARGET_NAME: {"value": "committed"}})
    wal = json.loads(journal.path.read_text(encoding="utf-8"))
    wal["last_completed"]["files"][0]["sha256"] = "0" * 64
    journal.path.write_text(json.dumps(wal), encoding="utf-8")

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "ambiguous"
    assert "контрольные суммы" in diagnosis["issues"][0].lower()


def test_concurrent_wal_writes_leave_a_verifiable_latest_snapshot(tmp_path):
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(
            target=_commit_worker,
            args=(str(tmp_path), barrier, results, value),
        )
        for value in ("one", "two")
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("Concurrent WAL commits deadlocked.")
        assert process.exitcode == 0

    transaction_ids = {results.get(timeout=3), results.get(timeout=3)}
    _, journal, _ = _make_journal(tmp_path)
    diagnosis = journal.diagnose()
    assert diagnosis["status"] == "completed"
    assert diagnosis["transaction_id"] in transaction_ids
    assert diagnosis["files"][0]["state"] == "verified"


@pytest.mark.parametrize(
    ("raw", "expected_issue"),
    [
        ("not-json", "WAL validation failed"),
        (
            json.dumps(
                {
                    "version": 2,
                    "pending": {
                        "transaction_id": "not-an-id",
                        "created_at": 1,
                        "updates": [],
                        "intent_hash": "0" * 64,
                    },
                    "last_completed": None,
                }
            ),
            "WAL validation failed",
        ),
    ],
)
def test_corrupt_wal_is_diagnosed_as_ambiguous_without_revealing_data(
    tmp_path, raw, expected_issue
):
    _, journal, _ = _make_journal(tmp_path)
    journal.path.write_text(raw, encoding="utf-8")

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "ambiguous"
    assert diagnosis["stage"] == expected_issue
    assert "do-not-display" not in json.dumps(diagnosis)
    with pytest.raises(AssetReleaseTransactionError):
        journal.recover_pending()


def test_bad_intent_checksum_is_ambiguous_and_not_repaired(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    _create_pending(journal)
    raw_before = journal.path.read_bytes()
    wal = json.loads(raw_before)
    wal["pending"]["intent_hash"] = "0" * 64
    journal.path.write_text(json.dumps(wal), encoding="utf-8")
    bad_wal = journal.path.read_bytes()
    target_before = target.read_bytes()

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "ambiguous"
    assert "checksum" in diagnosis["issues"][0].lower() or "контроль" in diagnosis["issues"][0].lower()
    assert journal.path.read_bytes() == bad_wal
    assert target.read_bytes() == target_before


def test_target_content_checksum_mismatch_is_ambiguous(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    _create_pending(journal)
    wal = json.loads(journal.path.read_text(encoding="utf-8"))
    pending = wal["pending"]
    pending["updates"][0]["after_sha256"] = "f" * 64
    intent_payload = {key: value for key, value in pending.items() if key != "intent_hash"}
    pending["intent_hash"] = hashlib.sha256(
        json.dumps(
            intent_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    journal.path.write_text(json.dumps(wal), encoding="utf-8")

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "ambiguous"
    assert "checksum" in diagnosis["issues"][0].lower() or "контроль" in diagnosis["issues"][0].lower()


def test_legacy_v1_wal_is_diagnosed_and_recovered(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    transaction_id = _create_pending(journal)
    wal = json.loads(journal.path.read_text(encoding="utf-8"))
    journal.path.write_text(
        json.dumps({"version": 1, "pending": wal["pending"]}),
        encoding="utf-8",
    )

    assert journal.diagnose()["status"] == "recoverable"
    assert journal.recover_pending()
    diagnosis = journal.diagnose()
    assert diagnosis["status"] == "completed"
    assert diagnosis["transaction_id"] == transaction_id


def test_legacy_v2_pending_wal_recovers_into_checksummed_v3(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    transaction_id = _create_pending(journal)
    wal = json.loads(journal.path.read_text(encoding="utf-8"))
    journal.path.write_text(
        json.dumps(
            {
                "version": 2,
                "pending": wal["pending"],
                "last_completed": None,
            }
        ),
        encoding="utf-8",
    )

    assert journal.diagnose()["status"] == "recoverable"
    assert journal.recover_pending()
    upgraded = json.loads(journal.path.read_text(encoding="utf-8"))
    assert upgraded["version"] == 3
    assert upgraded["last_completed"]["transaction_id"] == transaction_id
    assert journal.diagnose()["status"] == "completed"


@pytest.mark.parametrize("file_state", ["missing", "unexpected"])
def test_missing_or_unexpected_target_state_blocks_recovery(tmp_path, file_state):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    _create_pending(journal)
    if file_state == "missing":
        target.unlink()
        expected = "missing file"
    else:
        target.write_text('{"private":"not for the report"}', encoding="utf-8")
        expected = "unexpected content"

    diagnosis = journal.diagnose()

    assert diagnosis["status"] == "ambiguous"
    assert diagnosis["files"] == [{"name": TARGET_NAME, "state": expected}]
    assert "not for the report" not in json.dumps(diagnosis)
    with pytest.raises(AssetReleaseTransactionError):
        journal.recover_pending()


def test_unexpected_second_file_prevents_first_file_from_being_rewritten(tmp_path):
    first_name = "a-ledger.json"
    second_name = "z-cache.json"
    first = tmp_path / first_name
    second = tmp_path / second_name
    _write_json(first, {"first": "old"})
    _write_json(second, {"second": "old"})
    lock = InterProcessFileLock(tmp_path / LOCK_NAME, timeout=3)
    journal = AssetReleaseTransactionJournal(
        tmp_path,
        allowed_targets={first_name, second_name},
        lock=lock,
    )
    original_apply = journal._apply_pending
    journal._apply_pending = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        OSError("simulated interruption")
    )
    try:
        with pytest.raises(OSError):
            journal.commit(
                uuid.uuid4().hex,
                {first_name: {"first": "new"}, second_name: {"second": "new"}},
            )
    finally:
        journal._apply_pending = original_apply
    first_before = first.read_bytes()
    second.write_text('{"unexpected":"value"}', encoding="utf-8")

    with pytest.raises(AssetReleaseTransactionError):
        journal.recover_pending()

    assert first.read_bytes() == first_before
    assert json.loads(second.read_text(encoding="utf-8")) == {"unexpected": "value"}


def test_repeated_recovery_is_idempotent_and_reports_completion(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    transaction_id = _create_pending(journal)

    assert journal.recover_pending()
    assert journal.recover_pending() is False
    assert journal.diagnose()["status"] == "completed"
    assert journal.diagnose()["transaction_id"] == transaction_id
    assert json.loads(target.read_text(encoding="utf-8")) == {
        "orders": {"order-1": "committed"}
    }


def test_admin_authorization_requires_configured_user_and_private_chat():
    assert is_reconciliation_admin(42, 42, 42, "private")
    assert not is_reconciliation_admin(42, 43, 42, "private")
    assert not is_reconciliation_admin(42, 42, -100, "group")


def test_audit_write_error_prevents_any_target_recovery(tmp_path, monkeypatch):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, audit = _make_journal(tmp_path)
    transaction_id = _create_pending(journal)
    before_target = target.read_bytes()
    before_wal = journal.path.read_bytes()
    original_write = asset_release_transactions._atomic_write

    def fail_audit(path, payload):
        if path.name == audit.path.name:
            raise OSError("simulated audit failure")
        original_write(path, payload)

    monkeypatch.setattr(asset_release_transactions, "_atomic_write", fail_audit)
    with pytest.raises(AssetReleaseTransactionError, match="аудит"):
        journal.recover_pending_with_audit(
            transaction_id=transaction_id,
            admin_telegram_id=42,
            audit=audit,
        )
    assert target.read_bytes() == before_target
    assert journal.path.read_bytes() == before_wal
    assert not audit.path.exists()


def test_corrupt_recovery_audit_blocks_a_new_admin_recovery(tmp_path):
    target = tmp_path / TARGET_NAME
    _write_json(target, TARGET_CONTENT)
    _, journal, audit = _make_journal(tmp_path)
    transaction_id = _create_pending(journal)
    audit.path.write_text('{"version":1,"entries":[{}],"head":"bad"}', encoding="utf-8")
    before_target = target.read_bytes()
    before_wal = journal.path.read_bytes()

    with pytest.raises(AssetReleaseTransactionError):
        journal.recover_pending_with_audit(
            transaction_id=transaction_id,
            admin_telegram_id=42,
            audit=audit,
        )

    assert target.read_bytes() == before_target
    assert journal.path.read_bytes() == before_wal


def test_concurrent_diagnosis_and_admin_recovery_are_serialized(tmp_path):
    _write_json(tmp_path / TARGET_NAME, TARGET_CONTENT)
    _, journal, _ = _make_journal(tmp_path)
    _create_pending(journal)
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    processes = [
        context.Process(
            target=_audit_and_recover_worker,
            args=(str(tmp_path), barrier, results),
        ),
        context.Process(
            target=_diagnose_worker,
            args=(str(tmp_path), barrier, results),
        ),
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("A concurrent WAL diagnosis or recovery deadlocked.")
        assert process.exitcode == 0

    outcomes = [results.get(timeout=3), results.get(timeout=3)]
    assert any(item[0] == "recovered" for item in outcomes)
    assert any(item[0] == "diagnosed" for item in outcomes)
    _, journal, audit = _make_journal(tmp_path)
    assert journal.diagnose()["status"] == "completed"
    assert len(json.loads(audit.path.read_text(encoding="utf-8"))["entries"]) == 1
