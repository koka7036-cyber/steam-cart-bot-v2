import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import zipfile

import pytest

from scripts.windows_update_package import digest, pack, safe_path, stage


@pytest.fixture
def bundle(tmp_path):
    source = tmp_path / "build"
    source.mkdir()
    (source / "SteamCartManager.exe").write_bytes(b"synthetic exe")
    (source / "_internal").mkdir()
    (source / "_internal" / "data.bin").write_bytes(b"test data")
    archive = tmp_path / "update.zip"
    checksum = pack(source, archive, "3.0.1", "playerok")
    return archive, checksum


def test_round_trip(bundle, tmp_path):
    archive, checksum = bundle
    destination = tmp_path / "prepared"
    assert stage(archive, checksum, destination, "playerok") == "3.0.1"
    assert (destination / "SteamCartManager.exe").read_bytes() == b"synthetic exe"
    assert (destination / "_internal" / "data.bin").read_bytes() == b"test data"
    with pytest.raises(ValueError):
        stage(archive, checksum, destination, "playerok")


def test_wrong_hash_and_edition_leave_no_installation(bundle, tmp_path):
    archive, checksum = bundle
    destination = tmp_path / "prepared"
    for expected, edition in [("0" * 64, "playerok"), (checksum, "standard")]:
        with pytest.raises(ValueError):
            stage(archive, expected, destination, edition)
        assert not destination.exists()


@pytest.mark.parametrize("name", ["../x", "/x", "a\\b", "a:b", "a//b", "NUL.txt",
                                  "a/..", "a. ", "COM1", "a/CON.txt"])
def test_unsafe_windows_paths(name):
    with pytest.raises(ValueError):
        safe_path(name)


@pytest.mark.parametrize("extra", ["app/../escape", "app/STEAMCARTMANAGER.EXE", "unexpected"])
def test_rejects_malicious_entries(bundle, tmp_path, extra):
    archive, _ = bundle
    with zipfile.ZipFile(archive, "a") as out:
        out.writestr(extra, b"bad")
    with pytest.raises(ValueError):
        stage(archive, digest(archive), tmp_path / "prepared", "playerok")
    assert not (tmp_path / "prepared").exists()


def test_rejects_symlink_entry(bundle, tmp_path):
    archive, _ = bundle
    with zipfile.ZipFile(archive, "a") as out:
        link = zipfile.ZipInfo("app/link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        out.writestr(link, "../outside")
    with pytest.raises(ValueError):
        stage(archive, digest(archive), tmp_path / "prepared", "playerok")


def test_bad_file_hash_does_not_publish_partial_directory(bundle, tmp_path):
    archive, _ = bundle
    with zipfile.ZipFile(archive) as source:
        entries = [(entry, source.read(entry)) for entry in source.namelist()]
    with zipfile.ZipFile(archive, "w") as out:
        for name, content in entries:
            if name == "manifest.json":
                manifest = json.loads(content)
                manifest["files"]["SteamCartManager.exe"]["sha256"] = hashlib.sha256(b"wrong").hexdigest()
                content = json.dumps(manifest).encode()
            out.writestr(name, content)
    with pytest.raises(ValueError):
        stage(archive, digest(archive), tmp_path / "prepared", "playerok")
    assert not (tmp_path / "prepared").exists()
    assert not list(tmp_path.glob(".prepare-*"))


def test_cli_reports_russian_under_legacy_windows_encoding(bundle, tmp_path):
    archive, checksum = bundle
    script = Path(__file__).resolve().parents[1] / "scripts" / "windows_update_package.py"
    result = subprocess.run(
        [sys.executable, str(script), "stage", "--package", str(archive),
         "--sha256", checksum, "--destination", str(tmp_path / "prepared"),
         "--edition", "playerok"],
        env=dict(os.environ, PYTHONIOENCODING="cp1252"), capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "Подготовлена версия: 3.0.1" in result.stdout.decode("utf-8")


@pytest.mark.skipif(os.name != "nt", reason="Установщик Windows")
@pytest.mark.parametrize("separate_project", [False, True])
def test_installer_verifies_package_and_rolls_back(bundle, tmp_path, separate_project):
    archive, checksum = bundle
    root = tmp_path / "project"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    repository = Path(__file__).resolve().parents[1]
    for name in (
        "install_windows_app.ps1",
        "windows_install_journal.ps1",
        "windows_update_package.py",
        "update_signatures.py",
    ):
        shutil.copy2(repository / "scripts" / name, scripts / name)
    (scripts / "check_windows_app.ps1").write_text(
        "param([string]$ProgramPath, [switch]$IncludePlayerokSdk)\n"
        "if ([IO.File]::ReadAllText($ProgramPath) -eq 'bad health') { throw 'health failed' }\n",
        encoding="utf-8-sig",
    )
    (scripts / "create_windows_shortcuts.ps1").write_text(
        "param([string]$ProjectRoot, [string]$ProgramPath, [string]$DataDirectory)\n",
        encoding="utf-8-sig",
    )
    local = tmp_path / "local"
    installed = local / "Programs" / "SteamCartManager" / "SteamCartManager.exe"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(b"old")
    env = dict(os.environ, LOCALAPPDATA=str(local))
    project = tmp_path / "основной проект" if separate_project else root
    project.mkdir(exist_ok=True)
    (project / "web_dashboard.py").touch()
    target_options = ["-ProjectRoot", str(project)] if separate_project else []
    shell = shutil.which("pwsh") or shutil.which("powershell")
    assert shell, "PowerShell недоступен"

    def install(sha):
        return subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-File",
             str(scripts / "install_windows_app.ps1"), *target_options, "-IncludePlayerokSdk",
             "-PreserveBackups", "-UpdateArchive", str(archive), "-ExpectedSha256", sha],
            env=env, capture_output=True, timeout=90,
        )

    assert install("0" * 64).returncode != 0
    assert installed.read_bytes() == b"old"
    signed_required = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-File",
         str(scripts / "install_windows_app.ps1"), *target_options, "-IncludePlayerokSdk", "-PreserveBackups",
         "-UpdateArchive", str(archive), "-ExpectedSha256", checksum, "-RequireSignedUpdate"],
        env=env, capture_output=True, timeout=90,
    )
    assert signed_required.returncode != 0
    assert installed.read_bytes() == b"old"
    result = install(checksum)
    assert result.returncode == 0, (
        result.stdout.decode("utf-8", "replace"),
        result.stderr.decode("utf-8", "replace"),
    )
    assert installed.read_bytes() == b"synthetic exe"
    assert (project / "var/update-staging").is_dir()
    assert (project / "var/desktop-app-backups").is_dir()
    if separate_project:
        assert not (root / "var").exists()
    bad_source = tmp_path / "bad-build"
    bad_source.mkdir()
    (bad_source / "SteamCartManager.exe").write_bytes(b"bad health")
    bad_archive = tmp_path / "bad.zip"
    bad_checksum = pack(bad_source, bad_archive, "3.0.2", "playerok")
    archive = bad_archive
    assert install(bad_checksum).returncode != 0
    assert installed.read_bytes() == b"synthetic exe"
