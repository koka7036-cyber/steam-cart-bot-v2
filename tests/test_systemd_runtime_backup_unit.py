"""Контракт примеров user systemd для раздельных данных и архивов."""
from configparser import ConfigParser
import shlex
from pathlib import Path

import runtime_backup
from services.sqlite_trading_store import SQLiteТорговоеХранилище


_PROJECT = "%h/steam-cart-bot-v2"
_DATA = "%S/steam-cart-store-data/store-data"
_ARCHIVES = "%S/steam-cart-backups"
_PASSPHRASE = "synthetic-systemd-backup-passphrase-0123456789"


def _read_unit(name):
    parser = ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str
    loaded = parser.read(Path(__file__).resolve().parents[1] / "deploy/systemd" / name)
    assert loaded
    return parser


def test_systemd_dashboard_and_backup_share_protected_state_directory():
    dashboard = _read_unit("steam-cart-dashboard.service")["Service"]
    backup = _read_unit("steam-cart-runtime-backup.service")["Service"]

    assert dashboard["StateDirectory"] == "steam-cart-store-data"
    assert dashboard["StateDirectoryMode"] == "0700"
    assert backup["StateDirectory"].split() == ["steam-cart-store-data", "steam-cart-backups"]
    assert backup["StateDirectoryMode"] == "0700"
    assert _DATA in shlex.split(dashboard["ExecStart"])

    command = shlex.split(backup["ExecStart"])
    assert command[command.index("-m") + 1] == "runtime_backup"
    assert set(("--offline-confirmed", "--systemd-credential", "--verify-after-create")) <= set(command)
    assert command[command.index("--recovery-proof") + 1] == _PROJECT + "/var/backup-recovery.proof"
    assert command[command.index("--data-dir") + 1] == _DATA
    assert command[command.index("--project-dir") + 1] == _PROJECT
    assert command[command.index("--output-dir") + 1] == _ARCHIVES


def test_systemd_backup_command_creates_verified_archive_outside_project(tmp_path, monkeypatch, capsys):
    command = shlex.split(_read_unit("steam-cart-runtime-backup.service")["Service"]["ExecStart"])
    state_root = tmp_path / "home" / ".local" / "state"
    project = tmp_path / "home" / "steam-cart-bot-v2"
    substitutions = {
        "%h": str(tmp_path / "home"),
        "%S": str(state_root),
    }

    def expand(argument):
        for marker, value in substitutions.items():
            argument = argument.replace(marker, value)
        return argument

    arguments = [expand(value) for value in command[command.index("create-store"):]]
    data = state_root / "steam-cart-store-data" / "store-data"
    archives = state_root / "steam-cart-backups"
    assert project != data and project not in data.parents and data not in project.parents
    assert project != archives and project not in archives.parents and data not in archives.parents

    data.mkdir(parents=True)
    project.mkdir(parents=True)
    (project / "var").mkdir()
    from runtime.backup_recovery_proof import record_recovery_proof
    record_recovery_proof(project / "var" / "backup-recovery.proof", b"synthetic bundle", _PASSPHRASE)
    archives.mkdir(parents=True)
    (project / "listing_snapshots.py").touch()
    for name, content in (
        ("funpay_orders.json", "{}"),
        ("playerok_orders.json", '{"orders":{}}'),
        ("vouchers.json", "{}"),
    ):
        (data / name).write_text(content, encoding="utf-8")
    with SQLiteТорговоеХранилище(data / "trading_core.sqlite3"):
        pass

    monkeypatch.setattr(runtime_backup, "_read_systemd_backup_passphrase", lambda: _PASSPHRASE)
    assert runtime_backup.main(arguments) == 0
    assert _PASSPHRASE not in capsys.readouterr().out

    backup_file, = archives.glob("store-*.scbkp")
    assert runtime_backup.verify_backup(backup_file, _PASSPHRASE)["files"] == 4
    from backup_verification import read_verification_time
    assert read_verification_time(backup_file, backup_file.stat()) is not None
