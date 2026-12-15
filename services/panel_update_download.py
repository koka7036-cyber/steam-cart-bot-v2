"""Подготовка пакета панели из GitHub без запуска программы."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import requests

from scripts.windows_update_package import stage
from scripts import update_signatures
from services.panel_update_preview import PANEL_VERSION, NoCredentials, PanelAsset, fetch_panel_releases, select_panel_asset

_ASSET_URL = "https://api.github.com/repos/koka7036-cyber/steam-cart-bot-v2/releases/assets/"
_CDN_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com",
              "github-releases.githubusercontent.com"}
_MAX_DOWNLOAD = 512 * 1024**2
_DOWNLOAD_LOCK = threading.Lock()


def _cdn_url(base: str, location: str) -> str:
    url = urljoin(base, location)
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname not in _CDN_HOSTS
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None, 443) or parsed.fragment):
        raise ValueError("Недопустимый адрес загрузки")
    return url


def _download(asset: PanelAsset, target: Path) -> None:
    if not asset.asset_id or not asset.size or asset.size > _MAX_DOWNLOAD:
        raise ValueError("Размер или идентификатор пакета не подтверждён")
    url = _ASSET_URL + str(asset.asset_id)
    for attempt in range(4):
        with requests.get(url, headers={"Accept": "application/octet-stream"},
                          auth=NoCredentials(), timeout=(5, 15), stream=True,
                          allow_redirects=False) as response:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location or attempt == 3:
                    raise ValueError("Некорректное перенаправление")
                url = _cdn_url(url, location)
                continue
            if response.status_code != 200:
                raise ValueError("GitHub не предоставил пакет")
            checksum = hashlib.sha256()
            size = 0
            with target.open("xb") as output:
                for chunk in response.iter_content(1024 * 1024):
                    size += len(chunk)
                    if size > asset.size:
                        raise ValueError("Пакет превышает заявленный размер")
                    checksum.update(chunk)
                    output.write(chunk)
            if size != asset.size or checksum.hexdigest() != asset.sha256:
                raise ValueError("Размер или SHA-256 пакета не совпадает")
            return
    raise ValueError("Не удалось загрузить пакет")


def _plain_directory(path: Path) -> None:
    path.mkdir(exist_ok=True)
    info = path.lstat()
    if not path.is_dir() or path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Каталог подготовки содержит ссылку")


def prepare_panel_update(project: Path, edition: str, version: str, sha256: str,
                         *, fetch_releases=fetch_panel_releases, download=_download) -> dict[str, str]:
    """Повторно сверяет релиз, проверяет архив и сохраняет его внутри проекта."""
    if not update_signatures.TRUSTED_UPDATE_KEYS:
        raise ValueError("Доверенный ключ издателя не настроен")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version):
        raise ValueError("Некорректная версия")
    if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("Некорректная контрольная сумма")
    root = project.resolve(strict=True)
    if not (root / "scripts/windows_update_package.py").is_file() or not (root / "services/panel_update_preview.py").is_file():
        raise ValueError("Каталог проекта не подтверждён")
    if not _DOWNLOAD_LOCK.acquire(blocking=False):
        raise ValueError("Подготовка пакета уже выполняется")
    try:
        asset = select_panel_asset(fetch_releases(), edition)
        if (asset is None or asset.version != version or asset.sha256 != sha256
                or tuple(map(int, version.split("."))) <= tuple(map(int, PANEL_VERSION.split(".")))):
            raise ValueError("Релиз изменился или обновление недоступно")
        var = root / "var"
        _plain_directory(var)
        staging = var / "update-staging"
        _plain_directory(staging)
        temporary = Path(tempfile.mkdtemp(prefix=".download-", dir=staging))
        try:
            archive = temporary / asset.name
            download(asset, archive)
            prepared_version = stage(archive, sha256, temporary / "app", edition, require_signature=True)
            if prepared_version != version:
                raise ValueError("Версия внутри пакета не совпадает с релизом")
            destination = staging / uuid4().hex
            os.rename(temporary, destination)
            return {"каталог": destination.relative_to(root).as_posix(), "пакет": asset.name,
                    "версия": version, "sha256": sha256}
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    finally:
        _DOWNLOAD_LOCK.release()
