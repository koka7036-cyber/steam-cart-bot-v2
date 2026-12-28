import json
import sys
import threading

import pytest

import runtime_backup as backup
from runtime.backup_recovery_proof import record_recovery_proof, verify_recovery_proof
from runtime.backup_run_status import read_backup_run_status
from runtime.health_service import HeartbeatService
from runtime.process_guards import acquire_store_snapshot_guard
from runtime.store_backup_service import StoreBackupService
from runtime.store_operation_gate import StoreOperationGate
from services.sqlite_trading_store import SQLiteТорговоеХранилище

PASSWORD = "synthetic-store-backup-password-0123456789"
OTHER_PASSWORD = "different-synthetic-backup-password-0123456789"


@pytest.fixture
def store(tmp_path, monkeypatch):
    data, project, output = (tmp_path / name for name in ("data", "project", "backups"))
    for path in (data, project, output):
        path.mkdir()
    (project / "bot.py").touch()
    (project / "var").mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (data / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(data / "trading_core.sqlite3")
    proof = project / "recovery.proof"
    record_recovery_proof(proof, b"synthetic-encrypted-bundle", PASSWORD)
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: PASSWORD)
    gate = StoreOperationGate()
    service = StoreBackupService(data_dir=data, project_dir=project, output_dir=output, proof_file=proof, gate=gate)
    return service, gate


def test_proof_is_bound_to_key_and_never_overwrites(tmp_path):
    proof = tmp_path / "key.proof"
    record_recovery_proof(proof, b"encrypted bundle", PASSWORD)
    raw = proof.read_bytes()
    assert PASSWORD.encode() not in raw
    verify_recovery_proof(proof, PASSWORD)
    with pytest.raises(ValueError):
        verify_recovery_proof(proof, OTHER_PASSWORD)
    with pytest.raises(FileExistsError):
        record_recovery_proof(proof, b"other", PASSWORD)
    assert proof.read_bytes() == raw
    data = json.loads(raw)
    data["tag"] = "00" * 32
    proof.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        verify_recovery_proof(proof, PASSWORD)


def test_live_backup_is_verified_and_restores_without_changing_store(store, tmp_path):
    service, _ = store
    archive = service.create_once()
    assert archive.parent == service.output_dir
    assert archive.read_bytes().startswith(backup._MAGIC)
    assert archive.with_name(archive.name + ".verified.json").is_file()
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PASSWORD)
    assert (restored / "trading_core.sqlite3").is_file()
    assert (restored / "vouchers.json").read_bytes() == (service.data_dir / "vouchers.json").read_bytes()


def test_failed_verification_never_publishes_final_archive(store, monkeypatch):
    service, _ = store
    previous = service.output_dir / "previous.scbkp"
    previous.write_bytes(b"previous archive")

    def reject(*args, **kwargs):
        raise backup.RuntimeBackupError("проверка не пройдена")

    monkeypatch.setattr(backup, "verify_backup", reject)
    with pytest.raises(backup.RuntimeBackupError, match="проверка не пройдена"):
        service.create_once()
    assert list(service.output_dir.iterdir()) == [previous]
    assert previous.read_bytes() == b"previous archive"


def test_mismatched_verification_never_publishes_final_archive(store, monkeypatch):
    service, _ = store
    monkeypatch.setattr(backup, "verify_backup", lambda *args, **kwargs: {"files": 0, "source_bytes": 0})
    with pytest.raises(backup.RuntimeBackupError, match="did not match"):
        service.create_once()
    assert not list(service.output_dir.iterdir())


def test_live_backup_is_verified_before_final_name_appears(store, monkeypatch):
    service, _ = store
    verify = backup.verify_backup
    seen = []

    def observe(path, *args, **kwargs):
        path = backup.Path(path)
        seen.append((path.name, list(service.output_dir.glob("*.scbkp"))))
        return verify(path, *args, **kwargs)

    monkeypatch.setattr(backup, "verify_backup", observe)
    archive = service.create_once()
    assert len(seen) == 2
    assert seen[0][0].endswith(".tmp") and seen[0][1] == []
    assert seen[1] == (archive.name, [archive])


def test_final_record_failure_does_not_report_success(store, monkeypatch):
    service, _ = store
    verify = backup.verify_backup

    def fail_record(path, *args, **kwargs):
        if kwargs.get("record_verification"):
            raise OSError("нет доступа к отметке")
        return verify(path, *args, **kwargs)

    monkeypatch.setattr(backup, "verify_backup", fail_record)
    with pytest.raises(OSError):
        service.create_once()
    archive, = service.output_dir.glob("*.scbkp")
    assert verify(archive, PASSWORD)["files"] > 0
    assert not archive.with_name(archive.name + ".verified.json").exists()


@pytest.mark.parametrize("initially_stopped", [False, True])
def test_emergency_stop_change_during_snapshot_rejects_archive(store, monkeypatch, initially_stopped):
    from runtime.emergency_stop import STOP_CONTENT, STOP_MARKER

    service, _ = store
    marker = service.data_dir / STOP_MARKER
    if initially_stopped:
        marker.write_bytes(STOP_CONTENT)
    (service.data_dir / "bot_heartbeat.json").write_text("{}", encoding="utf-8")
    original_read = backup._read_stable_file

    def read(path):
        data = original_read(path)
        if path.name == "bot_heartbeat.json":
            if initially_stopped:
                marker.unlink()
            else:
                marker.write_bytes(STOP_CONTENT)
        return data

    monkeypatch.setattr(backup, "_read_stable_file", read)
    with pytest.raises(backup.RuntimeBackupError, match="изменились"):
        service.create_once()
    assert not list(service.output_dir.glob("*.scbkp"))
    assert marker.exists() is not initially_stopped


def test_unverified_key_or_busy_snapshot_never_publishes(store, monkeypatch):
    service, gate = store
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: OTHER_PASSWORD)
    with pytest.raises(ValueError):
        service.create_once()
    assert not list(service.output_dir.iterdir())
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: PASSWORD)
    guard = acquire_store_snapshot_guard(service.data_dir)
    assert guard is not None
    with guard, pytest.raises(RuntimeError, match="занят"):
        service.create_once()
    with gate.operation():
        pass
    assert not list(service.output_dir.iterdir())


def test_live_backup_pauses_writers_and_resumes_before_encryption(store, monkeypatch):
    service, gate = store
    reading, writer_done = threading.Event(), threading.Event()
    original_read = backup._read_stable_file
    publish = backup._publish_archive

    def writer():
        assert reading.wait(5)
        with gate.operation():
            writer_done.set()

    def read(path):
        if path.name == "funpay_orders.json":
            reading.set()
            assert not writer_done.wait(0.05)
        return original_read(path)

    def publish_after_resume(*args):
        assert writer_done.wait(5)
        return publish(*args)

    monkeypatch.setattr(backup, "_read_stable_file", read)
    monkeypatch.setattr(backup, "_publish_archive", publish_after_resume)
    thread = threading.Thread(target=writer)
    thread.start()
    try:
        service.create_once()
    finally:
        thread.join(timeout=5)
    assert writer_done.is_set() and not thread.is_alive()


def test_paths_and_heartbeat_gate_are_enforced(store, tmp_path):
    service, gate = store
    service.output_dir = service.data_dir
    with pytest.raises(ValueError):
        service.create_once()
    heartbeat = service.data_dir / "bot_heartbeat.json"
    with gate.pause(timeout=1):
        thread = threading.Thread(target=HeartbeatService(heartbeat, lambda: "revision", operation=gate.operation).write_once)
        thread.start()
        thread.join(timeout=0.05)
        assert not heartbeat.exists()
    thread.join(timeout=5)
    assert heartbeat.is_file()


def test_cli_records_proof_only_after_matching_windows_key(tmp_path, monkeypatch):
    recovery = "independent-synthetic-recovery-password-0123456789"
    bundle = tmp_path / "key.scbkey"
    bundle.write_bytes(backup.encrypt_backup_key_bundle(PASSWORD, recovery))
    proof = tmp_path / "key.proof"
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda **kwargs: recovery)
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: OTHER_PASSWORD)
    args = ["verify-key", "--bundle", str(bundle), "--record-recovery-proof", str(proof)]
    assert backup.main(args) != 0
    assert backup.main([*args, "--match-windows-credential"]) != 0
    assert not proof.exists()
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", lambda: PASSWORD)
    assert backup.main([*args, "--match-windows-credential"]) == 0
    verify_recovery_proof(proof, PASSWORD)


def test_failed_automatic_run_is_visible_until_a_verified_run(store, monkeypatch):
    from local_system_status import _сводка_резервных_копий
    from system_status import Состояние

    service, _ = store

    class OneIteration:
        def __init__(self):
            self.done = False

        def is_set(self):
            return self.done

        def wait(self, _delay):
            self.done = True

    def fail():
        raise TimeoutError("synthetic")

    monkeypatch.setattr(service, "create_once", fail)
    service.run(OneIteration())
    assert read_backup_run_status(service.output_dir)["state"] == "failed"
    assert _сводка_резервных_копий(service.output_dir).состояние == Состояние.ОШИБКА
    monkeypatch.setattr(service, "create_once", lambda: service.output_dir / "synthetic.scbkp")
    service.run(OneIteration())
    assert read_backup_run_status(service.output_dir)["state"] == "verified"


def test_systemd_source_is_explicit_and_never_falls_back_to_windows(store, monkeypatch):
    service, gate = store
    linux_service = StoreBackupService(
        data_dir=service.data_dir, project_dir=service.project_dir, output_dir=service.output_dir,
        proof_file=service.proof_file, gate=gate, credential_source="systemd",
    )
    def forbidden_windows():
        raise AssertionError("Windows credential must not be used")

    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", forbidden_windows)
    monkeypatch.setattr(backup, "_read_systemd_backup_passphrase", lambda: PASSWORD)
    assert linux_service.create_once().is_file()
    monkeypatch.setattr(backup, "_read_systemd_backup_passphrase", lambda: OTHER_PASSWORD)
    with pytest.raises(ValueError):
        linux_service.create_once()
    with pytest.raises(ValueError):
        StoreBackupService(data_dir=service.data_dir, project_dir=service.project_dir,
                           output_dir=service.output_dir, proof_file=service.proof_file,
                           gate=gate, credential_source="automatic")


def test_cli_systemd_proof_requires_matching_credential(tmp_path, monkeypatch):
    recovery = "independent-synthetic-recovery-password-0123456789"
    bundle = tmp_path / "key.scbkey"
    bundle.write_bytes(backup.encrypt_backup_key_bundle(PASSWORD, recovery))
    proof = tmp_path / "key.proof"
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda **kwargs: recovery)
    monkeypatch.setattr(backup, "_read_systemd_backup_passphrase", lambda: OTHER_PASSWORD)
    args = ["verify-key", "--bundle", str(bundle), "--match-systemd-credential",
            "--record-recovery-proof", str(proof)]
    assert backup.main(args) != 0
    assert not proof.exists()
    monkeypatch.setattr(backup, "_read_systemd_backup_passphrase", lambda: PASSWORD)
    assert backup.main(args) == 0
    verify_recovery_proof(proof, PASSWORD)


def test_systemd_key_export_can_be_verified_and_used_for_recovery(tmp_path, monkeypatch, capsys):
    recovery = "independent-synthetic-recovery-password-0123456789"
    bundle = tmp_path / "key.scbkey"
    archive = tmp_path / "store.scbkp"
    proof = tmp_path / "key.proof"
    source = tmp_path / "data"
    source.mkdir()
    (source / "example.json").write_text('{"synthetic":true}', encoding="utf-8")

    def forbidden_windows():
        raise AssertionError("Windows credential must not be used")

    monkeypatch.setattr(backup, "_read_windows_backup_passphrase", forbidden_windows)
    monkeypatch.setattr(backup, "_read_systemd_backup_passphrase", lambda: PASSWORD)
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda **kwargs: recovery)
    assert backup.main(["export-key", "--systemd-credential", "--output", str(bundle)]) == 0
    assert PASSWORD.encode() not in bundle.read_bytes()
    assert recovery.encode() not in bundle.read_bytes()
    assert backup.decrypt_backup_key_bundle(bundle.read_bytes(), recovery) == PASSWORD
    backup.create_backup(source, archive, PASSWORD)
    assert backup.main(["verify-key", "--bundle", str(bundle), "--backup", str(archive),
                        "--match-systemd-credential", "--record-recovery-proof", str(proof)]) == 0
    verify_recovery_proof(proof, PASSWORD)
    destination = tmp_path / "restored"
    backup.restore_backup(archive, destination, backup.decrypt_backup_key_bundle(bundle.read_bytes(), recovery))
    assert (destination / "example.json").read_bytes() == (source / "example.json").read_bytes()
    output = capsys.readouterr()
    assert PASSWORD not in output.out + output.err
    assert recovery not in output.out + output.err


def test_systemd_key_export_fails_without_credential_before_prompt(tmp_path, monkeypatch):
    bundle = tmp_path / "key.scbkey"

    def unavailable():
        raise backup.RuntimeBackupError("systemd backup credential is unavailable")

    def forbidden_prompt(**kwargs):
        raise AssertionError("Recovery prompt must not be reached")

    monkeypatch.setattr(backup, "_read_systemd_backup_passphrase", unavailable)
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", forbidden_prompt)
    assert backup.main(["export-key", "--systemd-credential", "--output", str(bundle)]) != 0
    assert not bundle.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Нужен безопасный Linux reader systemd")
def test_systemd_key_export_reads_service_credential(tmp_path, monkeypatch):
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    (credentials / "steam-cart-runtime-backup").write_text(PASSWORD + "\n", encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
    recovery = "independent-synthetic-recovery-password-0123456789"
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda **kwargs: recovery)
    bundle = tmp_path / "key.scbkey"
    assert backup.main(["export-key", "--systemd-credential", "--output", str(bundle)]) == 0
    assert backup.decrypt_backup_key_bundle(bundle.read_bytes(), recovery) == PASSWORD


@pytest.mark.skipif(sys.platform != "linux", reason="Нужен безопасный Linux reader systemd")
def test_systemd_credential_reader_uses_only_service_directory(tmp_path, monkeypatch):
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    (credentials / "steam-cart-runtime-backup").write_text(PASSWORD + "\n", encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
    assert backup._read_systemd_backup_passphrase() == PASSWORD
    monkeypatch.delenv("CREDENTIALS_DIRECTORY")
    with pytest.raises(backup.RuntimeBackupError):
        backup._read_systemd_backup_passphrase()
