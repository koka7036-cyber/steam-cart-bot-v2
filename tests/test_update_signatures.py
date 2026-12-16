import json
import zipfile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import update_signatures
from scripts.windows_update_package import digest, pack, stage


@pytest.fixture
def signed_bundle(tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(update_signatures, "TRUSTED_UPDATE_KEYS", (update_signatures.public_bytes(key),))
    source = tmp_path / "source"
    source.mkdir()
    (source / "SteamCartManager.exe").write_bytes(b"synthetic")
    archive = tmp_path / "signed.zip"
    checksum = pack(source, archive, "3.0.1", "standard", signing_key=key)
    return source, archive, checksum


def test_signed_package_and_unsigned_rejection(signed_bundle, tmp_path):
    source, archive, checksum = signed_bundle
    assert stage(archive, checksum, tmp_path / "ready", "standard", require_signature=True) == "3.0.1"
    unsigned = tmp_path / "unsigned.zip"
    checksum = pack(source, unsigned, "3.0.1", "standard")
    with pytest.raises(ValueError, match="не подписан"):
        stage(unsigned, checksum, tmp_path / "rejected", "standard", require_signature=True)
    assert not (tmp_path / "rejected").exists()


def test_modified_manifest_and_untrusted_key_are_rejected(signed_bundle, tmp_path, monkeypatch):
    _, archive, checksum = signed_bundle
    with zipfile.ZipFile(archive) as source:
        entries = [(name, source.read(name)) for name in source.namelist()]
    changed = tmp_path / "changed.zip"
    with zipfile.ZipFile(changed, "w") as target:
        for name, data in entries:
            if name == "manifest.json":
                manifest = json.loads(data)
                manifest["version"] = "3.0.2"
                data = json.dumps(manifest).encode()
            target.writestr(name, data)
    with pytest.raises(ValueError, match="Подпись"):
        stage(changed, digest(changed), tmp_path / "changed", "standard", require_signature=True)
    monkeypatch.setattr(update_signatures, "TRUSTED_UPDATE_KEYS", ())
    with pytest.raises(ValueError, match="доверенный список"):
        stage(archive, checksum, tmp_path / "unknown", "standard", require_signature=True)
    assert not (tmp_path / "changed").exists()
    assert not (tmp_path / "unknown").exists()
