"""Предпросмотр стабильного релиза ASF по официальным метаданным GitHub."""

import platform
import re
from collections.abc import Callable

import requests

from services.asf_read_only_client import valid_asf_instance_version


_RELEASE_URL = "https://api.github.com/repos/JustArchiNET/ArchiSteamFarm/releases/latest"
_PACKAGES = {
    "amd64": "ASF-win-x64.zip",
    "x86_64": "ASF-win-x64.zip",
    "arm64": "ASF-win-arm64.zip",
    "aarch64": "ASF-win-arm64.zip",
}


def fetch_stable_asf_release() -> object:
    response = requests.get(
        _RELEASE_URL, headers={"Accept": "application/vnd.github+json"},
        timeout=(3, 5), allow_redirects=False,
    )
    if response.status_code != 200:
        raise ValueError("Метаданные стабильного ASF недоступны")
    return response.json()


def _version_key(version: str) -> tuple[int, ...]:
    parts = tuple(map(int, version.split(".")))
    return parts + (0,) * (4 - len(parts))


def preview_asf_update(
    installed: str,
    architecture: str | None = None,
    *,
    fetch_release: Callable[[], object] = fetch_stable_asf_release,
) -> dict[str, str | None]:
    if not valid_asf_instance_version(installed):
        raise ValueError("Некорректная версия установленного ASF")
    result = {
        "установлено": installed, "стабильная": None, "состояние": "недоступно",
        "пакет": None, "sha256": None,
    }
    try:
        release = fetch_release()
    except (requests.RequestException, ValueError):
        return result
    if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
        return result
    tag = release.get("tag_name")
    version = tag.removeprefix("v") if isinstance(tag, str) else None
    if not valid_asf_instance_version(version):
        return result

    installed_key, stable_key = _version_key(installed), _version_key(version)
    if installed_key < stable_key:
        state = "доступно"
    elif installed_key > stable_key:
        state = "новее стабильной"
    else:
        state = "актуально"
    result.update({"стабильная": version, "состояние": state})

    package = _PACKAGES.get((architecture or platform.machine()).lower())
    assets = release.get("assets")
    if package and isinstance(assets, list):
        matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == package]
        if len(matches) == 1:
            result["пакет"] = package
            digest = matches[0].get("digest")
            if isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
                result["sha256"] = digest[7:].lower()
    return result
