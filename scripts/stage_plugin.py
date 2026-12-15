"""Импорт подписанного пакета в проектное хранилище подготовки."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

if __package__:
    from services.plugin_staging import PluginStaging
    from plugin_manager import МенеджерМодулей
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from services.plugin_staging import PluginStaging
    from plugin_manager import МенеджерМодулей


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющееся поле манифеста")
        result[key] = value
    return result


def _read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Файл превышает допустимый размер")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--signature", type=Path, required=True, help="64 байта подписи Ed25519")
    parser.add_argument("--publisher-public-key", required=True, help="проверенный открытый ключ Ed25519 в hex")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    try:
        raw = json.loads(_read(args.manifest, 65536), object_pairs_hook=_unique)
        manifest = МенеджерМодулей._manifest_from_json(json.dumps(raw, ensure_ascii=False))
        key = bytes.fromhex(args.publisher_public_key)
        signature = _read(args.signature, 64)
        if len(key) != 32 or len(signature) != 64:
            raise ValueError("Некорректный ключ или подпись")
        PluginStaging(args.project_dir).import_signed(
            manifest, _read(args.package, 10 * 1024 * 1024), signature, key, update=args.update,
        )
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Импорт отклонён: {error}\n")
    print("Пакет сохранён в проекте. Код не исполняется.")


if __name__ == "__main__":
    main()
