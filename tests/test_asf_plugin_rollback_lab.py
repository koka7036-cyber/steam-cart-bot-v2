"""Изолированное восстановление ASF без запуска плагинов."""
import hashlib
import io
import zipfile

import pytest

from services import asf_plugin_rollback_lab as lab
from services.asf_plugin_update_plan import _CANDIDATES


def bundle(entries):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return stream.getvalue()


@pytest.fixture
def reference(monkeypatch):
    data = bundle([("plugin/", b""), ("plugin/main.dll", b"main"),
                   ("plugin/lib/dependency.dll", b"dependency")])
    key = ("asfenhance", "3.0.0.6")
    monkeypatch.setitem(_CANDIDATES, key, dict(_CANDIDATES[key], sha256=hashlib.sha256(data).hexdigest()))
    return data


def rehearse(reference, backup, root):
    return lab.rehearse_plugin_rollback(reference, backup, "ASFEnhance", "3.0.0.6", root)


def test_restores_verifies_and_cleans_only_own_directory(reference, tmp_path):
    parent = tmp_path / "var" / "asf-rollback-lab"
    parent.mkdir(parents=True)
    sentinel = parent / "existing.txt"
    sentinel.write_text("keep", encoding="utf8")
    result = rehearse(reference, reference, tmp_path)
    assert result == {"название": "ASFEnhance", "версия": "3.0.0.6", "файлов_восстановлено": 2,
                      "байт_восстановлено": 14, "sha256_подтверждены": True, "разрешено_исполнение": False}
    assert list(parent.iterdir()) == [sentinel] and sentinel.read_text(encoding="utf8") == "keep"


def test_rejects_mismatch_before_creating_lab(reference, tmp_path):
    different = bundle([("plugin/main.dll", b"changed")])
    with pytest.raises(ValueError):
        rehearse(reference, different, tmp_path)
    assert not (tmp_path / "var").exists()


def test_rejects_unpinned_reference(reference, tmp_path):
    with pytest.raises(ValueError):
        rehearse(bundle([("plugin/main.dll", b"other")]), reference, tmp_path)
    assert not (tmp_path / "var").exists()


def test_write_failure_cleans_own_directory(reference, tmp_path, monkeypatch):
    original = lab._write_rehearsal_file

    def fail_after_write(*args):
        original(*args)
        raise OSError("synthetic write failure")

    monkeypatch.setattr(lab, "_write_rehearsal_file", fail_after_write)
    with pytest.raises(ValueError, match="изолированное восстановление"):
        rehearse(reference, reference, tmp_path)
    assert list((tmp_path / "var" / "asf-rollback-lab").iterdir()) == []


def test_rechecks_actual_disk_content(reference, tmp_path, monkeypatch):
    original = lab._write_rehearsal_file

    def corrupt(archive, name, target, created_files):
        original(archive, name, target, created_files)
        target.write_bytes(b"damaged")

    monkeypatch.setattr(lab, "_write_rehearsal_file", corrupt)
    with pytest.raises(ValueError, match="SHA-256"):
        rehearse(reference, reference, tmp_path)
    assert list((tmp_path / "var" / "asf-rollback-lab").iterdir()) == []


def test_rejects_extra_empty_directory_after_write(reference, tmp_path, monkeypatch):
    original = lab._write_rehearsal_file

    def add_directory(archive, name, target, created_files):
        original(archive, name, target, created_files)
        (target.parent / "unexpected").mkdir(exist_ok=True)

    monkeypatch.setattr(lab, "_write_rehearsal_file", add_directory)
    with pytest.raises(ValueError, match="неизвестные файлы сохранены"):
        rehearse(reference, reference, tmp_path)
    remaining = list((tmp_path / "var" / "asf-rollback-lab").glob("rehearsal-*"))
    assert len(remaining) == 1
    assert (remaining[0] / "plugin" / "unexpected").is_dir()


def test_rejects_linked_lab(reference, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    var = tmp_path / "var"
    var.mkdir()
    try:
        (var / "asf-rollback-lab").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно")
    with pytest.raises(ValueError):
        rehearse(reference, reference, tmp_path)
    assert list(outside.iterdir()) == []

def test_preserves_unexpected_file_during_cleanup(reference, tmp_path, monkeypatch):
    original = lab._write_rehearsal_file

    def add_unexpected(archive, name, target, created_files):
        original(archive, name, target, created_files)
        (target.parent / "foreign.txt").write_text("keep", encoding="utf8")

    monkeypatch.setattr(lab, "_write_rehearsal_file", add_unexpected)
    with pytest.raises(ValueError, match="неизвестные файлы сохранены"):
        rehearse(reference, reference, tmp_path)
    lab_dir = tmp_path / "var" / "asf-rollback-lab"
    remaining = list(lab_dir.glob("rehearsal-*"))
    assert len(remaining) == 1
    assert sorted(p.read_text(encoding="utf8") for p in remaining[0].rglob("foreign.txt")) == ["keep", "keep"]
    assert not list(remaining[0].rglob("*.dll"))


def test_preserves_replaced_file_identity(reference, tmp_path, monkeypatch):
    original = lab._write_rehearsal_file

    def replace_file(archive, name, target, created_files):
        original(archive, name, target, created_files)
        replacement = target.with_suffix(".replacement")
        replacement.write_bytes(b"keep")
        replacement.replace(target)

    monkeypatch.setattr(lab, "_write_rehearsal_file", replace_file)
    with pytest.raises(ValueError, match="неизвестные файлы сохранены"):
        rehearse(reference, reference, tmp_path)
    remaining = list((tmp_path / "var" / "asf-rollback-lab").glob("rehearsal-*"))
    assert len(remaining) == 1
    assert all(path.read_bytes() == b"keep" for path in remaining[0].rglob("*.dll"))


def test_partial_file_write_is_cleaned(reference, tmp_path, monkeypatch):
    original_open = zipfile.ZipFile.open

    class InterruptedSource(io.BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise OSError("synthetic read failure")
            return super().read(2)

    def interrupted_open(archive, name, *args, **kwargs):
        if isinstance(name, str):
            return InterruptedSource(b"partial")
        return original_open(archive, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", interrupted_open)
    with pytest.raises(ValueError, match="изолированное восстановление"):
        rehearse(reference, reference, tmp_path)
    assert list((tmp_path / "var" / "asf-rollback-lab").iterdir()) == []
