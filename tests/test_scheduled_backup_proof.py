"""Автоматическая копия требует проверенного ключа и раздельных каталогов."""
import pytest

import runtime_backup as backup
from runtime.backup_recovery_proof import record_recovery_proof
from runtime.backup_run_status import read_backup_run_status
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from local_system_status import _сводка_резервных_копий
from system_status import Состояние

PASSWORD = 'synthetic-scheduled-backup-password-0123456789'


@pytest.fixture
def scheduled(tmp_path, monkeypatch):
    data, project, output = (tmp_path / name for name in ('data', 'project', 'archives'))
    for path in (data, project, output):
        path.mkdir()
    (project / 'listing_snapshots.py').touch()
    for name in ('funpay_orders.json', 'playerok_orders.json', 'vouchers.json'):
        (data / name).write_text('{"orders":{}}' if name == 'playerok_orders.json' else '{}', encoding='utf-8')
    with SQLiteТорговоеХранилище(data / 'trading_core.sqlite3'):
        pass
    proof = project / 'recovery.proof'
    record_recovery_proof(proof, b'synthetic bundle', PASSWORD)
    monkeypatch.setattr(backup, '_read_windows_backup_passphrase', lambda: PASSWORD)
    args = ['create-store', '--data-dir', str(data), '--project-dir', str(project), '--output-dir', str(output),
            '--offline-confirmed', '--windows-credential', '--verify-after-create', '--recovery-proof', str(proof)]
    return args, data, project, output, proof


def test_scheduled_backup_verifies_key_then_creates_archive(scheduled):
    args, _, _, output, _ = scheduled
    assert backup.main(args) == 0
    archive, = output.glob('*.scbkp')
    assert backup.verify_backup(archive, PASSWORD)['files'] == 4
    assert archive.with_name(archive.name + '.verified.json').is_file()
    assert read_backup_run_status(output)['state'] == 'verified'


def test_wrong_key_never_opens_store_or_publishes(scheduled, monkeypatch):
    args, _, _, output, _ = scheduled
    monkeypatch.setattr(backup, '_read_windows_backup_passphrase', lambda: 'other-synthetic-password-0123456789012345')
    monkeypatch.setattr(backup, 'create_coordinated_store_backup', lambda *a, **k: pytest.fail('Открыт архив'))
    assert backup.main(args) == 1
    assert not list(output.glob('*.scbkp'))
    assert read_backup_run_status(output)['state'] == 'failed'


def test_missing_proof_and_overlapping_output_fail_closed(scheduled):
    args, data, _, output, proof = scheduled
    proof.unlink()
    assert backup.main(args) == 1
    assert not list(output.glob('*.scbkp'))
    assert read_backup_run_status(output)['state'] == 'failed'
    args[args.index('--output-dir') + 1] = str(data)
    assert backup.main(args) == 1
    assert not list(data.glob('*.scbkp'))
    assert read_backup_run_status(data) is None


def test_failed_scheduled_attempt_replaces_previous_success(scheduled, monkeypatch):
    args, _, _, output, _ = scheduled
    assert backup.main(args) == 0
    monkeypatch.setattr(backup, '_read_windows_backup_passphrase', lambda: 'other-synthetic-password-0123456789012345')
    assert backup.main(args) == 1
    assert len(list(output.glob('*.scbkp'))) == 1
    assert read_backup_run_status(output)['state'] == 'failed'
    status = _сводка_резервных_копий(output)
    assert status.состояние is Состояние.ОШИБКА
    assert 'не подтверждена' in status.подробности


@pytest.mark.parametrize('missing', ['--windows-credential', '--verify-after-create', '--project-dir'])
def test_automatic_mode_never_prompts_or_skips_verification(scheduled, missing):
    args, _, _, output, _ = scheduled
    args = args.copy()
    index = args.index(missing)
    del args[index:index + (2 if missing == '--project-dir' else 1)]
    with pytest.raises(SystemExit) as exc:
        backup.main(args)
    assert exc.value.code == 2
    assert not list(output.iterdir())
