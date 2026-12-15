"""Просмотр опубликованных пакетов Windows-панели из репозитория проекта."""
from __future__ import annotations

import re
from collections.abc import Callable

import requests

PANEL_VERSION = "3.0.0"
_RELEASES_URL = "https://api.github.com/repos/koka7036-cyber/steam-cart-bot-v2/releases"
_TAG = re.compile(r"scm-v([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})\Z")
_DIGEST = re.compile(r"sha256:([0-9a-fA-F]{64})\Z")
_MAX_RESPONSE = 1024 * 1024


def fetch_panel_releases() -> object:
    with requests.get(
        _RELEASES_URL, params={"per_page": 20},
        headers={"Accept": "application/vnd.github+json"},
        timeout=(3, 5), allow_redirects=False, stream=True,
    ) as response:
        if response.status_code != 200:
            raise ValueError("Сведения GitHub недоступны")
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            body.extend(chunk)
            if len(body) > _MAX_RESPONSE:
                raise ValueError("Ответ GitHub слишком большой")
        import json
        import io
        return json.load(io.BytesIO(body))


def preview_panel_update(
    edition: str, *, fetch_releases: Callable[[], object] = fetch_panel_releases,
) -> dict[str, str | None]:
    if edition not in {"standard", "playerok"}:
        raise ValueError("Неизвестная редакция панели")
    result = {"установлено": PANEL_VERSION, "версия": None, "состояние": "недоступно",
              "пакет": None, "sha256": None}
    try:
        releases = fetch_releases()
    except (requests.RequestException, ValueError, UnicodeError):
        return result
    if not isinstance(releases, list):
        return result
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
        digest = assets[0].get("digest")
        checksum = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
        if not checksum or assets[0].get("state") != "uploaded":
            continue
        candidates.append((tuple(map(int, version.split("."))), version, name, checksum.group(1).lower()))
    if not candidates:
        result["состояние"] = "нет пакета"
        return result
    key, version, name, checksum = max(candidates)
    current = tuple(map(int, PANEL_VERSION.split(".")))
    result.update({"версия": version, "пакет": name, "sha256": checksum,
                   "состояние": "доступно" if key > current else "актуально" if key == current else "новее релиза"})
    return result
