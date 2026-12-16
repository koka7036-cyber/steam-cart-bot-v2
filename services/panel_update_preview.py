"""Просмотр опубликованных пакетов Windows-панели из репозитория проекта."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import io
import json
import re

import requests

PANEL_VERSION = "3.0.0"
RELEASES_URL = "https://api.github.com/repos/koka7036-cyber/steam-cart-bot-v2/releases"
_TAG = re.compile(r"scm-v([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})\Z")
_DIGEST = re.compile(r"sha256:([0-9a-fA-F]{64})\Z")
_MAX_RESPONSE = 1024 * 1024


class NoCredentials(requests.auth.AuthBase):
    """Запрещает автоматическую подстановку учётных данных из .netrc."""

    def __call__(self, request):
        return request


@dataclass(frozen=True)
class PanelAsset:
    version: str
    name: str
    sha256: str
    asset_id: int | None
    size: int | None


def fetch_panel_releases() -> object:
    with requests.get(
        RELEASES_URL, params={"per_page": 20},
        headers={"Accept": "application/vnd.github+json"},
        auth=NoCredentials(), timeout=(3, 5), allow_redirects=False, stream=True,
    ) as response:
        if response.status_code != 200:
            raise ValueError("Сведения GitHub недоступны")
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            body.extend(chunk)
            if len(body) > _MAX_RESPONSE:
                raise ValueError("Ответ GitHub слишком большой")
        return json.load(io.BytesIO(body))


def select_panel_asset(releases: object, edition: str) -> PanelAsset | None:
    if edition not in {"standard", "playerok"}:
        raise ValueError("Неизвестная редакция панели")
    if not isinstance(releases, list):
        raise ValueError("Некорректный список релизов")
    candidates = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
            continue
        tag = release.get("tag_name")
        match = _TAG.fullmatch(tag) if isinstance(tag, str) else None
        if not match or not isinstance(release.get("assets"), list):
            continue
        version = match.group(1)
        name = f"SteamCartManager-{version}-{edition}.zip"
        assets = [a for a in release["assets"] if isinstance(a, dict) and a.get("name") == name]
        if len(assets) != 1:
            continue
        asset = assets[0]
        digest = asset.get("digest")
        checksum = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
        if not checksum or asset.get("state") != "uploaded":
            continue
        asset_id, size = asset.get("id"), asset.get("size")
        candidates.append(PanelAsset(version, name, checksum.group(1).lower(),
                                     asset_id if type(asset_id) is int and asset_id > 0 else None,
                                     size if type(size) is int and size > 0 else None))
    if not candidates:
        return None
    latest = max(tuple(map(int, a.version.split("."))) for a in candidates)
    matches = [a for a in candidates if tuple(map(int, a.version.split("."))) == latest]
    if len(matches) != 1:
        raise ValueError("Неоднозначный релиз")
    return matches[0]


def preview_panel_update(
    edition: str, *, fetch_releases: Callable[[], object] = fetch_panel_releases,
) -> dict[str, str | None]:
    result = {"установлено": PANEL_VERSION, "версия": None, "состояние": "недоступно",
              "пакет": None, "sha256": None}
    try:
        asset = select_panel_asset(fetch_releases(), edition)
    except (requests.RequestException, ValueError, UnicodeError):
        return result
    if asset is None:
        result["состояние"] = "нет пакета"
        return result
    key = tuple(map(int, asset.version.split(".")))
    current = tuple(map(int, PANEL_VERSION.split(".")))
    result.update({"версия": asset.version, "пакет": asset.name, "sha256": asset.sha256,
                   "состояние": "доступно" if key > current else "актуально" if key == current else "новее релиза"})
    return result
