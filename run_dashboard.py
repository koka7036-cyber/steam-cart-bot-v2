"""Standalone local launcher for the isolated manager demo."""
from __future__ import annotations

import argparse
import errno
import os
import shutil
import subprocess
import tempfile
import webbrowser
from pathlib import Path

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from services.asf_instance_config import загрузить_реестр_экземпляров_asf


def _найти_edge() -> str | None:
    """Найти установленный Edge без запуска через shell."""
    if os.name != "nt":
        return None
    варианты = [shutil.which("msedge")]
    for переменная in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        корень = os.environ.get(переменная)
        if корень:
            варианты.append(str(Path(корень) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
    return next((путь for путь in варианты if путь and Path(путь).is_file()), None)


def _открыть_окно_edge(url: str, профиль: Path) -> subprocess.Popen | None:
    """Открыть Dashboard в отдельном Edge app-окне с временным гостевым профилем."""
    edge = _найти_edge()
    if edge is None:
        return None
    try:
        return subprocess.Popen(
            [edge, f"--app={url}", "--guest", f"--user-data-dir={профиль}", "--no-first-run"],
            close_fds=True,
        )
    except OSError:
        return None


def _создать_сервер_с_резервным_портом(создатель, *аргументы, порт: int, **параметры):
    try:
        return создатель(*аргументы, порт=порт, **параметры)
    except OSError as exc:
        адрес_занят = (
            exc.errno == errno.EADDRINUSE
            or getattr(exc, "winerror", None) == 10048
        )
        if порт != 8765 or not адрес_занят:
            raise
        print("Порт 8765 занят; панель использует свободный временный порт.")
        return создатель(*аргументы, порт=0, **параметры)


def main() -> int:
    parser = argparse.ArgumentParser(description="Steam Cart Manager локальная панель")
    parser.add_argument("--demo", action="store_true", help="запустить изолированные демонстрационные данные")
    parser.add_argument("--local", action="store_true", help="подключить явные read-only файлы магазина")
    parser.add_argument("--data-dir", default=r"C:\CardBot", help="каталог локальных данных (по умолчанию C:\\CardBot)")
    parser.add_argument(
        "--asf-instances", type=Path,
        help="необязательная конфигурация локальных ASF для управления после отдельного подтверждения",
    )
    parser.add_argument("--port", type=int, default=8765, help="локальный порт панели")
    parser.add_argument("--app-window", action="store_true", help="открыть Dashboard отдельным окном Edge, если он установлен")
    args = parser.parse_args()
    if args.demo == args.local:
        parser.error("выберите один режим: --demo или --local")
    if args.asf_instances is not None and not args.local:
        parser.error("--asf-instances доступен только вместе с --local")
    if args.demo:
        server = _создать_сервер_с_резервным_портом(
            создать_демо_сервер, порт=args.port
        )
        token = _ДЕМО_ТОКЕН
        mode = "ДЕМО"
    else:
        try:
            параметры = {}
            if args.asf_instances is not None:
                параметры["управление_процессом_asf"] = загрузить_реестр_экземпляров_asf(
                    args.asf_instances,
                    project_dir=Path(__file__).resolve().parent,
                    data_dir=args.data_dir,
                )
            server, token = _создать_сервер_с_резервным_портом(
                создать_локальный_сервер, Path(args.data_dir), порт=args.port, **параметры
            )
        except (OSError, TypeError, ValueError) as exc:
            parser.error(f"не удалось подготовить локальный режим: {exc}")
        mode = "ЛОКАЛЬНЫЕ ДАННЫЕ, ТОЛЬКО ЧТЕНИЕ"
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Steam Cart Manager — {mode}.")
    print("Бот, ASF, площадки и внешние операции не запускаются.")
    if args.local and args.asf_instances is not None:
        print("Управление зарегистрированными ASF доступно только после предпросмотра и отдельного подтверждения.")
    print(f"Откройте {url} и введите временный токен: {token}")
    print("Для остановки нажмите Ctrl+C.")
    try:
        if args.app_window:
            with tempfile.TemporaryDirectory(prefix="steam-cart-dashboard-") as временный_профиль:
                процесс_edge = _открыть_окно_edge(url, Path(временный_профиль))
                if процесс_edge is not None:
                    print("Панель открыта в отдельном окне Edge с гостевым профилем.")
                    server.timeout = 0.25
                    try:
                        while процесс_edge.poll() is None:
                            server.handle_request()
                    except KeyboardInterrupt:
                        процесс_edge.terminate()
                        процесс_edge.wait()
                else:
                    print("Edge недоступен; панель откроется в обычном браузере.")
                    webbrowser.open(url)
                    server.serve_forever()
        else:
            webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
