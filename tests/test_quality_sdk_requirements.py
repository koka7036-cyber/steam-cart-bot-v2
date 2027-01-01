import pytest

from scripts import quality_sdk_requirements as quality


def test_sdk_variant_preserves_original_locks(tmp_path):
    originals = [(quality.ROOT / name).read_bytes() for name in
                 ("requirements-lock.txt", "requirements-desktop.lock.txt")]
    destination = tmp_path / "sdk"
    quality.write_requirements(destination)
    core = (destination / "requirements-lock.txt").read_text(encoding="utf-8")
    assert "pydantic==2.12.5" in core and "pydantic_core==2.41.5" in core
    assert "curl_cffi==0.14.0" in core and "setuptools==82.0.0" in core
    assert originals == [(quality.ROOT / name).read_bytes() for name in
                         ("requirements-lock.txt", "requirements-desktop.lock.txt")]
    with pytest.raises(FileExistsError):
        quality.write_requirements(destination)


def test_changed_pins_require_review(tmp_path, monkeypatch):
    (tmp_path / "requirements-lock.txt").write_text("pydantic==other", encoding="utf-8")
    (tmp_path / "requirements-desktop.lock.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(quality, "ROOT", tmp_path)
    with pytest.raises(ValueError):
        quality.write_requirements(tmp_path / "sdk")
    assert not (tmp_path / "sdk").exists()
