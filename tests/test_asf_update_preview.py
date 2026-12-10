import pytest
import requests

from services.asf_update_preview import preview_asf_update


_RELEASE = {
    "tag_name": "7.0.0.11", "draft": False, "prerelease": False,
    "assets": [{"name": "ASF-win-x64.zip", "digest": "sha256:" + "a" * 64}],
}


@pytest.mark.parametrize(("installed", "status"), [
    ("6.3.8.4", "доступно"), ("7.0.0.11", "актуально"), ("7.0.1.0", "новее стабильной"),
])
def test_preview_compares_versions_numerically(installed, status):
    preview = preview_asf_update(installed, "AMD64", fetch_release=lambda: _RELEASE)
    assert preview["состояние"] == status
    assert preview["пакет"] == "ASF-win-x64.zip"
    assert preview["sha256"] == "a" * 64


def test_preview_reports_missing_package_and_invalid_release():
    preview = preview_asf_update("6.3.8.4", "ARM64", fetch_release=lambda: _RELEASE)
    assert preview["состояние"] == "доступно"
    assert preview["пакет"] is None
    assert preview["sha256"] is None
    assert preview_asf_update(
        "6.3.8.4", "AMD64", fetch_release=lambda: {**_RELEASE, "prerelease": True},
    )["состояние"] == "недоступно"


def test_preview_does_not_expose_transport_errors():
    def timeout():
        raise requests.Timeout("synthetic-secret")

    preview = preview_asf_update("7.0.0.11", "AMD64", fetch_release=timeout)
    assert preview["состояние"] == "недоступно"
    assert "synthetic-secret" not in repr(preview)
