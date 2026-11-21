from dataclasses import replace

import pytest

from module_metadata import ModuleMetadata, TrustLevel


def _metadata():
    return ModuleMetadata(
        name="example",
        version="1",
        author_or_source="local",
        checksum="supplied checksum",
        permissions=(),
        dependencies=(),
        risk_level="unspecified scheme",
        compatible_project_version="supplied version",
        changelog=("initial version",),
        trust_level=TrustLevel.NEEDS_REVIEW,
    )


def test_metadata_preserves_supplied_claims_and_empty_lists():
    metadata = _metadata()
    assert metadata.checksum == "supplied checksum"
    assert metadata.permissions == ()
    assert metadata.dependencies == ()
    assert metadata.changelog == ("initial version",)


@pytest.mark.parametrize(
    "field",
    ["name", "version", "author_or_source", "checksum", "risk_level", "compatible_project_version"],
)
def test_metadata_rejects_missing_required_claims(field):
    with pytest.raises(ValueError, match=field):
        replace(_metadata(), **{field: "  "})


@pytest.mark.parametrize("field", ["permissions", "dependencies", "changelog"])
@pytest.mark.parametrize("value", [None, ["entry"], ("",), (1,)])
def test_metadata_rejects_invalid_collections(field, value):
    with pytest.raises(ValueError, match=field):
        replace(_metadata(), **{field: value})


@pytest.mark.parametrize(
    ("level", "label"),
    [
        (TrustLevel.TRUSTED, "Доверенный"),
        (TrustLevel.VERIFIED, "Проверенный"),
        (TrustLevel.NEEDS_REVIEW, "Требует проверки"),
        (TrustLevel.BLOCKED, "Заблокирован"),
    ],
)
def test_metadata_preserves_explicit_trust_level(level, label):
    metadata = replace(_metadata(), trust_level=level)
    assert metadata.trust_level is level
    assert metadata.trust_level.value == label


def test_metadata_rejects_invalid_trust_level():
    with pytest.raises(ValueError, match="trust_level"):
        replace(_metadata(), trust_level="Доверенный")
