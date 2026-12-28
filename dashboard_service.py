"""Фоновый запуск локальной панели Windows без браузера и торговых процессов."""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import stat
import sys
import threading

from services.asf_log_diagnostics import _каталог_и_родители_обычные, _точка_перенаправления
from services.dashboard_systemd_notify import _health_ok
from services.dashboard_activity import активность_панели


def _журнал(каталог: Path) -> logging.Logger:
    if _каталог_и_родители_обычные(каталог) is False:
        raise ValueError("Недопустимый каталог журнала")
    каталог.mkdir(parents=True, exist_ok=True)
    if _каталог_и_родители_обычные(каталог) is not True:
        raise ValueError("Недопустимый каталог журнала")
    for имя in ("dashboard.log", "dashboard.log.1", "dashboard.log.2", "dashboard.log.3"):
        path = каталог / имя
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if _точка_перенаправления(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Недопустимый файл журнала")
    logger = logging.Logger("dashboard-service", level=logging.INFO)
    handler = RotatingFileHandler(каталог / "dashboard.log", maxBytes=1024 * 1024,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    return logger


def _следить_за_панелью(port, stop, logger, *, startup=30, interval=10,
                       check=_health_ok, exit_process=os._exit, activity=активность_панели, ready=None, lifecycle_lock=None):
    """Завершить только текущий процесс после трёх ошибок локального HTTP."""
    if ready is not None:
        while not ready.wait(0.5):
            if stop.is_set():
                return
    if stop.wait(startup):
        return
    lifecycle_lock = lifecycle_lock or threading.Lock()
    failures = 0
    draining = False
    while not stop.wait(interval):
        if stop.is_set():
            return
        if not draining:
            healthy = check(port, 2)
            if stop.is_set():
                return
            failures = 0 if healthy else failures + 1
            if failures < 3:
                continue
            activity.begin_drain()
            draining = True
            logger.warning("Панель не отвечает, новые операции остановлены")
        if not activity.try_drain():
            continue
        with lifecycle_lock:
            if stop.is_set():
                return
            logger.error("Панель не отвечает, завершение процесса")
            exit_process(3)
        return


def запустить_панель(data_dir: Path, token_file: Path, port: int, log_dir: Path, *, запуск=None) -> int:
    """Запустить только локальную панель с фиксированными безопасными аргументами."""
    if type(port) is not int or not 1 <= port <= 65535:
        return 2
    try:
        logger = _журнал(log_dir)
    except (OSError, ValueError):
        return 2
    old_argv = sys.argv
    stop = threading.Event()
    ready = threading.Event()
    lifecycle_lock = threading.Lock()
    watchdog = threading.Thread(target=_следить_за_панелью, args=(port, stop, logger),
                                kwargs={"ready": ready, "lifecycle_lock": lifecycle_lock},
                                name="dashboard-watchdog", daemon=True)

    def завершить():
        with lifecycle_lock:
            stop.set()
        активность_панели.drain()
    try:
        logger.info("Запуск локальной панели")
        watchdog.start()
        sys.argv = ["run_dashboard.py", "--local", "--data-dir", str(data_dir),
                    "--token-file", str(token_file), "--port", str(port),
                    "--require-port", "--no-browser"]
        # Не записываем вывод панели в журнал, чтобы исключить раскрытие данных.
        with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
            if запуск is None:
                from run_dashboard import main
                result = main(on_ready=ready.set, on_shutdown=завершить)
            else:
                result = запуск()
        code = result if type(result) is int else 1
        logger.info("Панель остановлена, код %s", code)
        return code
    except SystemExit as exc:
        code = exc.code if type(exc.code) is int else 1
        logger.error("Запуск панели завершён, код %s", code)
        return code
    except KeyboardInterrupt:
        logger.info("Панель остановлена")
        return 0
    except Exception as exc:
        logger.error("Ошибка панели, тип %s", type(exc).__name__)
        return 1
    finally:
        with lifecycle_lock:
            stop.set()
        if watchdog.is_alive():
            watchdog.join(timeout=3)
        sys.argv = old_argv
        for handler in logger.handlers:
            handler.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    return запустить_панель(args.data_dir, args.token_file, args.port,
                           Path(__file__).resolve().parent / "var" / "dashboard-service")


if __name__ == "__main__":
    raise SystemExit(main())
