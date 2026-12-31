"""Проверка границ тестового режима установщика без запуска установки."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Компилятор установщика доступен в Windows.")


@pytest.fixture(scope="module")
def validator(tmp_path_factory):
    directory = tmp_path_factory.mktemp("installer-validator")
    harness = directory / "Validator.cs"
    harness.write_text("""
class Validator {
    static int Main(string[] args) {
        try {
            SteamCartInstaller.VerifyTestRoot(args[0], args[1] == "fresh");
            return 0;
        } catch { return 1; }
    }
}
""", encoding="utf-8")
    source = Path(__file__).resolve().parents[1] / "scripts" / "windows_installer.cs"
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    executable = directory / "Validator.exe"
    subprocess.run([str(compiler), "/nologo", "/target:exe", "/main:Validator",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                    "/reference:System.IO.Compression.dll", "/reference:Microsoft.CSharp.dll",
                    "/out:" + str(executable), str(source), str(harness)], check=True,
                   capture_output=True, timeout=30)
    return lambda path, mode: subprocess.run([str(executable), str(path), mode], timeout=10).returncode == 0


@contextmanager
def isolated_root():
    parent = Path(tempfile.gettempdir()).resolve(strict=True)
    root = parent / ("scb3-install-check-" + uuid4().hex)
    root.mkdir(exist_ok=False)
    try:
        yield root
    finally:
        assert root.resolve(strict=True).parent == parent and root.name.startswith("scb3-install-check-")
        shutil.rmtree(root)


def test_installer_rejects_unmarked_nonempty_and_unowned_roots(validator, tmp_path):
    with isolated_root() as root:
        marker = root / ".steam-cart-installer-test"
        assert not validator(root, "fresh")
        marker.write_text("wrong", encoding="utf-8")
        assert not validator(root, "fresh")
        marker.write_text("steam-cart-installer-test-v1", encoding="utf-8")
        assert validator(root, "fresh")
        assert not validator(root, "existing")
        sentinel = root / "existing-data"
        sentinel.write_text("preserve", encoding="utf-8")
        assert not validator(root, "fresh")
        assert sentinel.read_text(encoding="utf-8") == "preserve"
        (tmp_path / marker.name).write_text("steam-cart-installer-test-v1", encoding="utf-8")
        assert not validator(tmp_path, "fresh")


def test_installer_requires_owned_target_for_update_and_rollback(validator):
    with isolated_root() as root:
        (root / ".steam-cart-installer-test").write_text("steam-cart-installer-test-v1", encoding="utf-8")
        target = root / "Programs" / "SteamCartManager3"
        target.mkdir(parents=True)
        assert not validator(root, "existing")
        (target / ".steam-cart-manager-3-install").write_text("steam-cart-manager-3-install-v1", encoding="utf-8")
        assert validator(root, "existing")
        assert not validator(root, "fresh")
