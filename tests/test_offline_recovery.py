import hashlib
import io
import json
import multiprocessing
import uuid
from contextlib import redirect_stdout
from pathlib import Path

import offline_recovery
import pytest
from asset_release_transactions import AssetReleaseTransactionJournal


def _write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _sample_runtime(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        data_dir / "funpay_orders.json",
        {"orders": {}, "refunds": {}},
    )
    (data_dir / ".funpay_orders.json.initialized").write_bytes(
        b"funpay-order-ledger-v1\n"
    )
    _write_json(data_dir / "vouchers.json", {"admin_id": 42, "vouchers": {}})
    (data_dir / ".vouchers.json.initialized").write_bytes(
        b"voucher-reservations-v1\n"
    )
    _write_json(
        data_dir / "inventory_cache.json",
        {"games": {}, "total_cards": 0},
    )
    _write_json(data_dir / "playerok_orders.json", {"orders": {}})


def _consistent_backup_source(data_dir: Path, lock):
    _sample_runtime(data_dir)
    _write_json(data_dir / "playerok_orders.json", {"orders": {}})
    journal = AssetReleaseTransactionJournal(
        data_dir,
        allowed_targets={
            "funpay_orders.json",
            "inventory_cache.json",
            "vouchers.json",
        },
        lock=lock,
    )
    vouchers = json.loads((data_dir / "vouchers.json").read_text(encoding="utf-8"))
    journal.commit(uuid.uuid4().hex, {"vouchers.json": vouchers})
    return offline_recovery.create_backup(
        data_dir, data_dir.parent / "verified-backup", lock=lock
    )
def _create_backup_worker(data_dir, destination, barrier, results):
    barrier.wait()
    output = io.StringIO()
    with redirect_stdout(output):
        exit_code = offline_recovery.main(
            [
                "backup",
                "--data-dir",
                data_dir,
                "--destination",
                destination,
            ]
        )
    try:
        result = json.loads(output.getvalue())
        results.put(("success" if exit_code == 0 else "error", result))
    except json.JSONDecodeError:
        results.put(("error", {"exit_code": exit_code}))


def test_diagnose_reports_without_changing_original_runtime_files(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    original = {
        path.name: path.read_bytes()
        for path in data_dir.iterdir()
        if path.is_file()
    }
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))

    exit_code = offline_recovery.main(
        ["diagnose", "--data-dir", str(data_dir)]
    )

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert output["wal"]["status"] == "idle"
    assert output["summary"]["highest_risk"] == "NONE"
    assert {
        path.name: path.read_bytes()
        for path in data_dir.iterdir()
        if path.is_file() and path.name != ".steam-cart-bot.lock"
    } == original
    assert not (data_dir / "asset_release_transactions.json").exists()
    assert not (data_dir / "asset_release_recovery_audit.json").exists()


def test_diagnose_flags_corrupt_wal_and_missing_runtime_files(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    (data_dir / "asset_release_transactions.json").write_text(
        "broken-json", encoding="utf-8"
    )
    (data_dir / "vouchers.json").unlink()

    report = offline_recovery.diagnose_data_directory(
        data_dir,
        lock=offline_recovery.InterProcessFileLock(
            tmp_path / "runtime.lock", timeout=3
        ),
    )

    assert report["wal"]["status"] == "ambiguous"
    assert any(
        finding["file"] == "asset_release_transactions.json"
        and finding["risk"] == "CRITICAL"
        for finding in report["findings"]
    )
    assert any(
        finding["file"] == "vouchers.json"
        and finding["risk"] == "HIGH"
        for finding in report["findings"]
    )


def test_offline_diagnose_reports_completed_wal_checksum_mismatch(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    journal = AssetReleaseTransactionJournal(
        data_dir,
        allowed_targets={"funpay_orders.json", "inventory_cache.json"},
        lock=lock,
    )
    journal.commit(
        "1" * 32,
        {"inventory_cache.json": {"games": {"game": {}}, "total_cards": 0}},
    )
    cache_path = data_dir / "inventory_cache.json"
    cache_path.write_text(
        '{"games":{"game":{"cards":[]}},"total_cards":0}', encoding="utf-8"
    )
    original_after_change = cache_path.read_bytes()

    report = offline_recovery.diagnose_data_directory(data_dir, lock=lock)

    assert report["wal"]["status"] == "integrity_mismatch"
    assert any(
        finding["file"] == "inventory_cache.json"
        and finding["risk"] == "HIGH"
        and "transaction ID" in finding["discrepancy"]
        for finding in report["findings"]
    )
    assert cache_path.read_bytes() == original_after_change


def test_offline_diagnose_checks_voucher_database_against_wal_checkpoint(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    voucher_path = data_dir / "vouchers.json"
    voucher_state = json.loads(voucher_path.read_text(encoding="utf-8"))
    journal = AssetReleaseTransactionJournal(
        data_dir,
        allowed_targets={
            "funpay_orders.json",
            "inventory_cache.json",
            "vouchers.json",
        },
        lock=lock,
    )
    journal.commit(uuid.uuid4().hex, {"vouchers.json": voucher_state})
    voucher_path.write_text(
        json.dumps(
            {
                "admin_id": 42,
                "vouchers": {
                    "TAMPERED": {
                        "sets": 1,
                        "used": False,
                        "delivery_state": "uncertain",
                        "reserved_asset_ids": ["1001", "1002"],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    changed_data = voucher_path.read_bytes()

    report = offline_recovery.diagnose_data_directory(data_dir, lock=lock)

    assert report["wal"]["status"] == "integrity_mismatch"
    assert any(
        finding["file"] == "vouchers.json"
        and finding["risk"] == "HIGH"
        and "transaction ID" in finding["discrepancy"]
        for finding in report["findings"]
    )
    assert voucher_path.read_bytes() == changed_data


def test_offline_diagnose_warns_legacy_wal_checksums_are_unavailable(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    (data_dir / "asset_release_transactions.json").write_text(
        json.dumps(
            {
                "version": 2,
                "pending": None,
                "last_completed": {
                    "transaction_id": "2" * 32,
                    "completed_at": 1,
                    "files": ["inventory_cache.json"],
                },
            }
        ),
        encoding="utf-8",
    )
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )

    report = offline_recovery.diagnose_data_directory(data_dir, lock=lock)

    assert report["wal"]["status"] == "legacy_unverifiable"
    assert any(
        finding["file"] == "asset_release_transactions.json"
        and finding["risk"] == "LOW"
        and "контроль" in finding["discrepancy"].lower()
        for finding in report["findings"]
    )


def test_diagnose_flags_corrupt_initialization_marker(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    (data_dir / ".funpay_orders.json.initialized").write_bytes(
        b"incorrect-marker\n"
    )

    report = offline_recovery.diagnose_data_directory(
        data_dir,
        lock=offline_recovery.InterProcessFileLock(
            tmp_path / "runtime.lock", timeout=3
        ),
    )

    assert any(
        finding["file"] == ".funpay_orders.json.initialized"
        and finding["risk"] == "HIGH"
        for finding in report["findings"]
    )


def test_backup_and_verify_check_completeness_and_hashes(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    destination = tmp_path / "backup"

    created = offline_recovery.create_backup(data_dir, destination, lock=lock)
    verified = offline_recovery.verify_backup(destination)

    assert created["valid"] is True
    assert verified["valid"] is True
    assert verified["files_checked"] == 6
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["files"]) == 8
    assert all(
        (destination / entry["file"]).exists()
        for entry in manifest["files"]
        if entry["present"]
    )


def test_backup_contains_playerok_ledger_and_verifies_it(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(tmp_path / "runtime.lock", timeout=3)
    backup_dir = tmp_path / "backup"

    result = offline_recovery.create_backup(data_dir, backup_dir, lock=lock)

    assert result["valid"]
    assert (backup_dir / "playerok_orders.json").read_bytes() == (
        data_dir / "playerok_orders.json"
    ).read_bytes()
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert "playerok_orders.json" in {entry["file"] for entry in manifest["files"]}


def test_backup_excludes_credentials_and_steam_session_files(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    secrets = {
        "steam_session.json": '{"steamLoginSecure":"synthetic-steam-cookie"}',
        "funpay_config.json": '{"golden_key":"synthetic-funpay-key"}',
    }
    for name, content in secrets.items():
        (data_dir / name).write_text(content, encoding="utf-8")
    sessions = data_dir / "steam_sessions"
    sessions.mkdir()
    (sessions / "account.json").write_text(
        '{"steamLoginSecure":"synthetic-account-cookie"}', encoding="utf-8",
    )

    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(
        data_dir,
        backup_dir,
        lock=offline_recovery.InterProcessFileLock(tmp_path / "runtime.lock", timeout=3),
    )

    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    backed_up_names = {entry["file"] for entry in manifest["files"]}
    backup_bytes = b"".join(
        path.read_bytes() for path in backup_dir.rglob("*") if path.is_file()
    )
    assert not (set(secrets) & backed_up_names)
    assert "steam_sessions/account.json" not in backed_up_names
    assert b"synthetic-steam-cookie" not in backup_bytes
    assert b"synthetic-account-cookie" not in backup_bytes
    assert b"synthetic-funpay-key" not in backup_bytes


def test_verify_remains_compatible_with_legacy_manifest_without_playerok(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(
        data_dir,
        backup_dir,
        lock=offline_recovery.InterProcessFileLock(tmp_path / "runtime.lock", timeout=3),
    )
    manifest_path = backup_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = 1
    manifest["files"] = [
        entry for entry in manifest["files"] if entry["file"] != "playerok_orders.json"
    ]
    (backup_dir / "playerok_orders.json").unlink()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert offline_recovery.verify_backup(backup_dir)["valid"]
def test_backup_includes_playerok_ledger_and_checks_its_hash(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    playerok_bytes = b'{"orders": {}}\n'
    (data_dir / "playerok_orders.json").write_bytes(playerok_bytes)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    backup_dir = tmp_path / "backup"

    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    playerok_entry = next(
        entry for entry in manifest["files"]
        if entry["file"] == "playerok_orders.json"
    )

    assert (backup_dir / "playerok_orders.json").read_bytes() == playerok_bytes
    assert playerok_entry["sha256"] == hashlib.sha256(playerok_bytes).hexdigest()
    (backup_dir / "playerok_orders.json").write_bytes(b'{"orders": {"tampered": {}}}\n')
    result = offline_recovery.verify_backup(backup_dir)
    assert not result["valid"]
    assert any("playerok_orders.json" in issue and "SHA-256" in issue for issue in result["issues"])


def test_diagnose_flags_invalid_playerok_ledger_without_exposing_contents(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    _write_json(
        data_dir / "playerok_orders.json",
        {"orders": {
            "secret-id": {
                "deal_id": "secret-id",
                "platform_status": "not-a-real-status",
                "fulfillment_status": "unknown",
            }
        }},
    )
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )

    report = offline_recovery.diagnose_data_directory(data_dir, lock=lock)
    finding = next(
        item for item in report["findings"]
        if item["file"] == "playerok_orders.json"
    )

    assert finding["risk"] == "CRITICAL"
    assert "secret-id" not in json.dumps(report, ensure_ascii=False)


def test_restore_verified_backup_to_new_directory_without_changing_backup(tmp_path):
    source = tmp_path / "runtime"
    source_lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    _consistent_backup_source(source, source_lock)
    backup_dir = tmp_path / "verified-backup"
    original_backup = {
        path.name: path.read_bytes() for path in backup_dir.iterdir()
    }
    destination = tmp_path / "isolated-restore"

    result = offline_recovery.restore_backup_to_new_directory(
        backup_dir, destination
    )

    assert result["restored"] is True
    assert result["recovery_assessment"]["status"] == "internally_consistent"
    assert not (destination / "manifest.json").exists()
    assert (destination / "playerok_orders.json").read_bytes() == (
        backup_dir / "playerok_orders.json"
    ).read_bytes()
    assert {path.name: path.read_bytes() for path in backup_dir.iterdir()} == original_backup


def test_restore_refuses_existing_destination_without_overwriting(tmp_path):
    source = tmp_path / "runtime"
    source_lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    _consistent_backup_source(source, source_lock)
    destination = tmp_path / "existing-runtime"
    destination.mkdir()
    keep = destination / "keep.txt"
    keep.write_text("existing data", encoding="utf-8")

    with pytest.raises(offline_recovery.OfflineRecoveryError):
        offline_recovery.restore_backup_to_new_directory(
            tmp_path / "verified-backup", destination
        )

    assert keep.read_text(encoding="utf-8") == "existing data"


def test_restore_refuses_incomplete_backup_before_creating_destination(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    backup_dir = tmp_path / "incomplete-backup"
    offline_recovery.create_backup(
        data_dir,
        backup_dir,
        lock=offline_recovery.InterProcessFileLock(tmp_path / "source.lock", timeout=3),
    )
    destination = tmp_path / "isolated-restore"

    with pytest.raises(offline_recovery.OfflineRecoveryError):
        offline_recovery.restore_backup_to_new_directory(backup_dir, destination)

    assert not destination.exists()


def test_restore_cli_creates_isolated_copy_and_reports_success(tmp_path, monkeypatch, capsys):
    source = tmp_path / "runtime"
    _consistent_backup_source(
        source,
        offline_recovery.InterProcessFileLock(tmp_path / "runtime.lock", timeout=3),
    )
    destination = tmp_path / "isolated-restore"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))

    exit_code = offline_recovery.main(
        [
            "restore",
            "--backup-dir",
            str(tmp_path / "verified-backup"),
            "--destination",
            str(destination),
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert result["restored"] is True
    assert (destination / "playerok_orders.json").is_file()


def test_verify_rejects_missing_files_and_checksum_mismatch(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)
    (backup_dir / "vouchers.json").unlink()

    missing_result = offline_recovery.verify_backup(backup_dir)
    assert not missing_result["valid"]
    assert any("vouchers.json" in issue for issue in missing_result["issues"])

    (backup_dir / "vouchers.json").write_text(
        '{"admin_id":999,"vouchers":{}}', encoding="utf-8"
    )
    mismatch_result = offline_recovery.verify_backup(backup_dir)
    assert not mismatch_result["valid"]
    assert any("SHA-256" in issue for issue in mismatch_result["issues"])
    assert mismatch_result["recovery_assessment"]["status"] == "not_assessed"


def test_verify_rejects_manifest_with_missing_entry(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)
    manifest_path = backup_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"].pop()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = offline_recovery.verify_backup(backup_dir)

    assert not result["valid"]
    assert result["issues"] == ["Manifest неполон или содержит неизвестные имена файлов."]


def test_backup_refuses_overwrite_and_does_not_change_source(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    source_before = {
        path.name: path.read_bytes()
        for path in data_dir.iterdir()
        if path.is_file()
    }
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    destination = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, destination, lock=lock)
    try:
        offline_recovery.create_backup(data_dir, destination, lock=lock)
    except FileExistsError:
        pass
    else:
        raise AssertionError("Existing backup destination was overwritten.")

    source_after = {
        path.name: path.read_bytes()
        for path in data_dir.iterdir()
        if path.is_file()
    }
    assert source_after == source_before


def test_concurrent_tool_invocations_are_serialized(tmp_path, monkeypatch):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    destinations = [tmp_path / "backup-one", tmp_path / "backup-two"]
    processes = [
        context.Process(
            target=_create_backup_worker,
            args=(str(data_dir), str(destination), barrier, results),
        )
        for destination in destinations
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        if process.is_alive():
            process.terminate()
            process.join()
            raise AssertionError("Concurrent offline tools deadlocked.")
        assert process.exitcode == 0

    outcomes = [results.get(timeout=3), results.get(timeout=3)]
    assert [outcome[0] for outcome in outcomes] == ["success", "success"]
    assert all(
        offline_recovery.verify_backup(outcome[1]["backup_directory"])["valid"]
        for outcome in outcomes
    )


def test_backup_manifest_hash_is_reproducible(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)

    manifest_hash = hashlib.sha256(
        (backup_dir / "manifest.json").read_bytes()
    ).hexdigest()

    assert offline_recovery.verify_backup(backup_dir)["manifest_sha256"] == manifest_hash


def test_voucher_wal_checkpoint_is_not_mistaken_for_release_audit(tmp_path):
    data_dir = tmp_path / "runtime"
    data_dir.mkdir()
    _write_json(
        data_dir / "asset_release_transactions.json",
        {
            "last_completed": {"transaction_id": "voucher-transaction"},
            "pending": None,
        },
    )
    findings = []

    offline_recovery._analyze_relationships(
        data_dir=data_dir,
        diagnosis={"status": "completed", "transaction_id": "voucher-transaction"},
        ledger={
            "orders": {},
            "delivery_asset_release_audit": [
                {"transaction_id": "previous-release"}
            ],
        },
        vouchers=None,
        cache=None,
        recovery_audit_ids=set(),
        findings=findings,
    )

    assert not any(
        finding.get("transaction_id") == "voucher-transaction"
        for finding in findings
    )


def test_verified_backup_assesses_cross_file_consistency_without_mutating_snapshot(
    tmp_path,
):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    journal = AssetReleaseTransactionJournal(
        data_dir,
        allowed_targets={
            "funpay_orders.json",
            "inventory_cache.json",
            "vouchers.json",
        },
        lock=lock,
    )
    vouchers = json.loads((data_dir / "vouchers.json").read_text(encoding="utf-8"))
    journal.commit(uuid.uuid4().hex, {"vouchers.json": vouchers})
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)
    before = {
        path.name: path.read_bytes()
        for path in backup_dir.iterdir()
        if path.is_file()
    }

    first = offline_recovery.verify_backup(backup_dir)
    second = offline_recovery.verify_backup(backup_dir)

    assert first["valid"] is True
    assert first["recovery_assessment"]["status"] == "internally_consistent"
    assert second["recovery_assessment"] == first["recovery_assessment"]
    assert {
        path.name: path.read_bytes()
        for path in backup_dir.iterdir()
        if path.is_file()
    } == before


def test_verified_backup_rejects_conflicting_voucher_reservation(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    voucher_path = data_dir / "vouchers.json"
    voucher_data = {
        "admin_id": 42,
        "vouchers": {
            "RESERVED": {
                "delivery_state": "sending",
                "reserved_asset_ids": ["1001"],
            }
        },
    }
    _write_json(voucher_path, voucher_data)
    cache_data = {
        "games": {"Game": {"Card": ["1001"]}},
        "total_cards": 1,
    }
    _write_json(data_dir / "inventory_cache.json", cache_data)
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    journal = AssetReleaseTransactionJournal(
        data_dir,
        allowed_targets={
            "funpay_orders.json",
            "inventory_cache.json",
            "vouchers.json",
        },
        lock=lock,
    )
    journal.commit(
        uuid.uuid4().hex,
        {"vouchers.json": voucher_data, "inventory_cache.json": cache_data},
    )
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)

    result = offline_recovery.verify_backup(backup_dir)

    assert result["valid"] is True
    assert result["recovery_assessment"]["status"] == "inconsistent"
    assert any(
        "Зарезервированные активы одновременно доступны" in issue
        for issue in result["recovery_assessment"]["issues"]
    )


def test_verified_backup_with_ambiguous_wal_is_not_a_recovery_candidate(tmp_path):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    (data_dir / "asset_release_transactions.json").write_text(
        "corrupt-wal", encoding="utf-8"
    )
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)

    result = offline_recovery.verify_backup(backup_dir)

    assert result["valid"] is True
    assert result["recovery_assessment"]["status"] == "inconsistent"
    assert any("WAL snapshot" in issue for issue in result["recovery_assessment"]["issues"])


def test_verify_cli_returns_failure_for_ambiguous_recovery_candidate(
    tmp_path, monkeypatch, capsys
):
    data_dir = tmp_path / "runtime"
    _sample_runtime(data_dir)
    (data_dir / "asset_release_transactions.json").write_text(
        "corrupt-wal", encoding="utf-8"
    )
    lock = offline_recovery.InterProcessFileLock(
        tmp_path / "runtime.lock", timeout=3
    )
    backup_dir = tmp_path / "backup"
    offline_recovery.create_backup(data_dir, backup_dir, lock=lock)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))

    exit_code = offline_recovery.main(
        ["verify", "--backup-dir", str(backup_dir)]
    )

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 2
    assert output["valid"] is True
    assert output["recovery_assessment"]["status"] == "inconsistent"


def test_pending_non_release_ledger_wal_does_not_require_release_audit(tmp_path):
    data_dir = tmp_path / "runtime"
    data_dir.mkdir()
    transaction_id = "a" * 32
    _write_json(
        data_dir / "asset_release_transactions.json",
        {
            "pending": {
                "transaction_id": transaction_id,
                "updates": [
                    {
                        "name": "funpay_orders.json",
                        "content": json.dumps({"orders": {}, "refunds": {}}),
                    }
                ],
            }
        },
    )
    findings = []

    offline_recovery._analyze_relationships(
        data_dir=data_dir,
        diagnosis={"status": "recoverable", "transaction_id": transaction_id},
        ledger={"orders": {}, "delivery_asset_release_audit": []},
        vouchers=None,
        cache=None,
        recovery_audit_ids=set(),
        findings=findings,
    )

    assert not any(
        finding.get("transaction_id") == transaction_id
        for finding in findings
    )


def test_pending_release_operation_without_hash_chain_entry_is_flagged(tmp_path):
    data_dir = tmp_path / "runtime"
    data_dir.mkdir()
    transaction_id = "b" * 32
    _write_json(
        data_dir / "asset_release_transactions.json",
        {
            "pending": {
                "transaction_id": transaction_id,
                "updates": [
                    {
                        "name": "funpay_orders.json",
                        "content": json.dumps(
                            {
                                "orders": {
                                    "order-1": {
                                        "delivery_asset_release_operation_id": transaction_id
                                    }
                                },
                                "delivery_asset_release_audit": [],
                            }
                        ),
                    }
                ],
            }
        },
    )
    findings = []

    offline_recovery._analyze_relationships(
        data_dir=data_dir,
        diagnosis={"status": "recoverable", "transaction_id": transaction_id},
        ledger={"orders": {}, "delivery_asset_release_audit": []},
        vouchers=None,
        cache=None,
        recovery_audit_ids=set(),
        findings=findings,
    )

    assert any(
        finding.get("transaction_id") == transaction_id
        and finding.get("risk") == "HIGH"
        for finding in findings
    )
