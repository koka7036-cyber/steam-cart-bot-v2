"""Проверка локального снимка каталога G-Engine без сетевых запросов."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.gengine_catalog_reader import декодировать_каталог_gengine

_LIMIT = 16 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющееся поле JSON")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="JSON со страницей или массивом страниц")
    parser.add_argument("--currency", required=True, help="Подтверждённая валюта цены, например RUB")
    args = parser.parse_args()
    try:
        with args.snapshot.open("rb") as stream:
            raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError("Снимок превышает 16 МиБ")
        payload = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        pages = [payload] if isinstance(payload, dict) else payload
        if not isinstance(pages, list):
            raise ValueError("Ожидается страница или массив страниц")
        offers = декодировать_каталог_gengine(pages, валюта=args.currency)
        print(json.dumps({"предложения": [asdict(item) for item in offers]}, ensure_ascii=True, default=str))
    except (OSError, ValueError, UnicodeError, RecursionError):
        print("Не удалось проверить снимок каталога G-Engine.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
