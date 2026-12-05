"""Standalone local launcher for the isolated manager demo."""
from __future__ import annotations

import argparse
import errno
import webbrowser
from pathlib import Path

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер


def _создать_сервер_с_резервным_портом(создатель, *аргументы, порт: int):
    try:
        return создатель(*аргументы, порт=порт)
    except OSError as exc:
        адрес_занят = (
            exc.errno == errno.EADDRINUSE
            or getattr(exc, "winerror", None) == 10048
        )
        if порт != 8765 or not адрес_занят:
            raise
        print("Порт 8765 занят; панель использует свободный временный порт.")
        return создатель(*аргументы, порт=0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Steam Cart Manager локальная панель")
    parser.add_argument("--demo", action="store_true", help="запустить изолированные демонстрационные данные")
    parser.add_argument("--local", action="store_true", help="подключить явные read-only файлы магазина")
    parser.add_argument("--data-dir", default=r"C:\CardBot", help="каталог локальных данных (по умолчанию C:\\CardBot)")
    parser.add_argument("--port", type=int, default=8765, help="локальный порт панели")
    args = parser.parse_args()
    if args.demo == args.local:
        parser.error("выберите один режим: --demo или --local")
    if args.demo:
        server = _создать_сервер_с_резервным_портом(
            создать_демо_сервер, порт=args.port
        )
        token = _ДЕМО_ТОКЕН
        mode = "ДЕМО"
    else:
        try:
            server, token = _создать_сервер_с_резервным_портом(
                создать_локальный_сервер, Path(args.data_dir), порт=args.port
            )
        except (OSError, ValueError) as exc:
            parser.error(f"не удалось подготовить локальный режим: {exc}")
        mode = "ЛОКАЛЬНЫЕ ДАННЫЕ, ТОЛЬКО ЧТЕНИЕ"
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Steam Cart Manager — {mode}.")
    print("Бот, ASF, площадки и внешние операции не запускаются.")
    print(f"Откройте {url} и введите временный токен: {token}")
    print("Для остановки нажмите Ctrl+C.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
