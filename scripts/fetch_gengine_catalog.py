"""Ручное получение снимка G-Engine после подтверждения разрешённого доступа."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.gengine_readonly_catalog import GEngineCatalogError, GEngineReadOnlyCatalog


def _validate_name(name):
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\.json", name, re.ASCII)
            or name.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL",
                *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}):
        raise ValueError("Некорректное имя снимка")


def _write_snapshot(project, name, pages):
    _validate_name(name)
    root = Path(project).resolve(strict=True)
    folder = root
    for part in ("var", "gengine-snapshots"):
        folder = folder / part
        try:
            folder.mkdir(mode=0o700)
        except FileExistsError:
            pass
        info = folder.lstat()
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError("Папка снимков недоступна или содержит ссылку")
    target = folder / name
    body = json.dumps(pages, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(body) > 2 * 1024 * 1024:
        raise ValueError("Снимок превышает 2 МиБ")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(target, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--currency", required=True, help="Подтверждённая валюта цены, например RUB")
    parser.add_argument("--output-name", required=True, help="Новое имя JSON в var/gengine-snapshots")
    parser.add_argument("--access-confirmed", action="store_true", help="Подтверждение условий и разрешённого IP")
    args = parser.parse_args()
    if not args.access_confirmed:
        parser.error("Требуется --access-confirmed после согласования доступа")
    try:
        _validate_name(args.output_name)
        client = GEngineReadOnlyCatalog(os.environ.get("GENGINE_API_KEY"), args.currency, access_confirmed=True)
        pages = client.snapshot()
        target = _write_snapshot(Path(__file__).resolve().parents[1], args.output_name, pages)
    except (GEngineCatalogError, OSError, ValueError):
        print("Не удалось получить или сохранить снимок G-Engine. Проверьте доступ, имя и настройки.", file=sys.stderr)
        return 2
    print(f"Снимок сохранён: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
