"""Отдельный добровольный запуск подписки на историю ядра."""
from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.plugin_staging import PluginStaging


def run(staging, name, version, *, watch=False, interval=30, wait=time.sleep, report=print):
    if not 5 <= interval <= 3600:
        raise ValueError("Интервал должен составлять от 5 до 3600 секунд")
    while True:
        result = staging.replay_events(name, version)
        report(f"Обработано: {result['обработано']}. Состояние: {result['состояние']}.")
        if result['состояние'] == 'требуется проверка':
            return 2
        if not watch:
            return 0
        if result['обработано'] == 0:
            wait(interval)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Обработка обезличенных событий расширением")
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--trading-db", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--watch", action="store_true", help="непрерывно опрашивать историю")
    parser.add_argument("--interval", type=int, default=30, help="интервал опроса в секундах")
    args = parser.parse_args(argv)
    try:
        staging = PluginStaging(args.project_dir, trading_db=args.trading_db)
        return run(staging, args.name, args.version, watch=args.watch, interval=args.interval)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, sqlite3.Error):
        print("Обработка остановлена. Проверьте проект, версию и историю ядра.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
