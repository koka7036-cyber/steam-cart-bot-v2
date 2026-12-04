"""Standalone local launcher for the isolated manager demo."""
from __future__ import annotations

import argparse
import webbrowser

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


def main() -> int:
    parser = argparse.ArgumentParser(description="Steam Cart Manager локальная панель")
    parser.add_argument("--demo", action="store_true", help="запустить изолированные демонстрационные данные")
    parser.add_argument("--port", type=int, default=8765, help="локальный порт панели")
    args = parser.parse_args()
    if not args.demo:
        parser.error("пока доступен только изолированный запуск с --demo")
    server = создать_демо_сервер(порт=args.port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print("Steam Cart Manager — ДЕМО режим. Используются только синтетические данные.")
    print("Бот, ASF, площадки и рабочие данные не затрагиваются.")
    print(f"Откройте {url} и введите демонстрационный токен: {_ДЕМО_ТОКЕН}")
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
