"""Сборка неподписанного пакета WebAssembly для последующей проверки издателем."""
from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plugin_manager import МенеджерМодулей
from plugin_registry import МанифестМодуля, ПОДДЕРЖИВАЕМЫЕ_ПРАВА, ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ
from services.plugin_wasm_worker import MAX_MODULE


def build(source, output, *, name, version, author, license_name, project_version, permissions=(), events=()):
    import wasmtime

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name, re.ASCII):
        raise ValueError("Некорректное имя расширения")
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version, re.ASCII):
        raise ValueError("Некорректная версия расширения")
    if not set(permissions) <= ПОДДЕРЖИВАЕМЫЕ_ПРАВА or len(set(permissions)) != len(permissions):
        raise ValueError("Некорректные права расширения")
    with Path(source).open("rb") as stream:
        text = stream.read(MAX_MODULE + 1)
    if len(text) > MAX_MODULE:
        raise ValueError("Исходный файл превышает лимит")
    try:
        package = bytes(wasmtime.wat2wasm(text))
    except Exception:
        raise ValueError("Не удалось скомпилировать WebAssembly") from None
    if len(package) > MAX_MODULE:
        raise ValueError("Пакет превышает лимит")
    manifest = МанифестМодуля(name, version, author, sha256(package).hexdigest(),
                              права=tuple(permissions), совместимая_версия_проекта=project_version,
                              лицензия=license_name, события=tuple(events))
    raw = МенеджерМодулей._manifest_json(manifest).encode("utf-8") + b"\n"
    output = Path(output)
    output.mkdir(exist_ok=False)
    created = []
    try:
        for filename, data in (("module.wasm", package), ("manifest.json", raw)):
            path = output / filename
            with path.open("xb") as stream:
                created.append(path)
                stream.write(data)
    except OSError:
        for path in created:
            path.unlink(missing_ok=True)
        output.rmdir()
        raise
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="исходный файл WAT")
    parser.add_argument("--output-dir", required=True, type=Path, help="новая папка для пакета")
    parser.add_argument("--name", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--author", required=True, help="источник или автор")
    parser.add_argument("--license", required=True, dest="license_name")
    parser.add_argument("--project-version", required=True)
    parser.add_argument("--permission", action="append", default=[], choices=sorted(ПОДДЕРЖИВАЕМЫЕ_ПРАВА))
    parser.add_argument("--event", action="append", default=[], choices=sorted(ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ),
                        help="разрешённый тип события, можно повторять")
    args = parser.parse_args(argv)
    try:
        build(args.source, args.output_dir, name=args.name, version=args.version, author=args.author,
              license_name=args.license_name, project_version=args.project_version,
              permissions=args.permission, events=args.event)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Сборка отклонена: {error}\n")
    print("Пакет и манифест созданы. Подпись и проверка издателя выполняются отдельно.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
