"""Standalone local launcher for the isolated manager demo."""
from __future__ import annotations

import argparse
import ctypes
import errno
import os
import re
import stat
import shutil
import subprocess
import tempfile
import time
import webbrowser
from pathlib import Path
from ctypes import wintypes

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from services.asf_instance_config import загрузить_реестр_экземпляров_asf
from services.dashboard_systemd_notify import DashboardSystemdNotifier

_КАТАЛОГ_ПРОФИЛЕЙ_EDGE = Path(__file__).resolve().parent / "var" / "edge-demo-profiles"
_ПОПЫТКИ_ОЧИСТКИ_ПРОФИЛЯ_EDGE = 76
_ПАУЗА_ОЧИСТКИ_ПРОФИЛЯ_EDGE = 0.2


def _прочитать_файл_токена(path: Path) -> str:
    """Прочитать только обычный файл без перехода по ссылкам."""
    try:
        path = Path(os.path.abspath(os.fspath(path)))
        if not path.name:
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        if os.name == "posix" and hasattr(os, "O_NOFOLLOW") and os.open in os.supports_dir_fd:
            directory = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
            try:
                for part in path.parts[1:-1]:
                    child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                    os.close(directory)
                    directory = child
                fd = os.open(path.name, flags | os.O_NOFOLLOW, dir_fd=directory)
            finally:
                os.close(directory)
        else:
            def check_plain(item):
                info = item.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise ValueError
                return info
            for parent in reversed(path.parents):
                check_plain(parent)
            before = check_plain(path)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError
            fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0))
            try:
                after = check_plain(path)
                if not os.path.samestat(before, os.fstat(fd)) or not os.path.samestat(after, os.fstat(fd)):
                    raise ValueError
            except BaseException:
                os.close(fd)
                raise
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError
            data = bytearray()
            while len(data) < 131:
                chunk = os.read(fd, 131 - len(data))
                if not chunk:
                    break
                data.extend(chunk)
        finally:
            os.close(fd)
        value = bytes(data)
        if value.endswith(b"\r\n"):
            value = value[:-2]
        elif value.endswith(b"\n"):
            value = value[:-1]
        if not re.fullmatch(rb"[A-Za-z0-9_-]{32,128}", value):
            raise ValueError
        return value.decode("ascii")
    except (OSError, ValueError, TypeError):
        raise ValueError("Не удалось прочитать допустимый файл токена.") from None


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


def _список_окон_edge(edge: str) -> set[int]:
    """Вернуть видимые главные окна только указанного Edge."""
    if os.name != "nt":
        return set()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    окна: set[int] = set()
    ожидаемый_путь = os.path.normcase(os.path.abspath(edge))

    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    def проверить(hwnd, _параметр):
        if not user32.IsWindowVisible(hwnd):
            return True
        имя_класса = ctypes.create_unicode_buffer(128)
        if not user32.GetClassNameW(hwnd, имя_класса, len(имя_класса)):
            return True
        if not имя_класса.value.startswith("Chrome_WidgetWin_"):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        процесс = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not процесс:
            return True
        try:
            путь = ctypes.create_unicode_buffer(32768)
            длина = wintypes.DWORD(len(путь))
            if kernel32.QueryFullProcessImageNameW(процесс, 0, путь, ctypes.byref(длина)):
                фактический_путь = os.path.normcase(os.path.abspath(путь.value))
                if фактический_путь == ожидаемый_путь:
                    окна.add(int(hwnd))
        finally:
            kernel32.CloseHandle(процесс)
        return True

    user32.EnumWindows(callback_type(проверить), 0)
    return окна


def _окно_edge_существует(hwnd: int) -> bool:
    if os.name != "nt":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    return bool(user32.IsWindow(wintypes.HWND(hwnd)))


def _развернуть_окно_edge(hwnd: int) -> bool:
    """Развернуть только найденное окно Dashboard и подтвердить его состояние."""
    if os.name != "nt":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindowAsync.restype = wintypes.BOOL
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.IsZoomed.restype = wintypes.BOOL
    окно = wintypes.HWND(hwnd)
    for попытка in range(6):
        user32.ShowWindowAsync(окно, 3)  # SW_MAXIMIZE
        time.sleep(0.1)
        if user32.IsZoomed(окно):
            return True
    return False


def _закрыть_окно_edge(hwnd: int) -> None:
    if os.name != "nt":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)  # WM_CLOSE


def _дождаться_закрытия_окна_edge(hwnd: int, таймаут: float = 5.0) -> None:
    срок = time.monotonic() + таймаут
    while _окно_edge_существует(hwnd) and time.monotonic() < срок:
        time.sleep(0.1)


def _удалить_профиль_edge(профиль: Path) -> bool:
    """Удалить только созданную launcher-папку профиля внутри проекта."""
    корень = _КАТАЛОГ_ПРОФИЛЕЙ_EDGE.resolve()
    путь = профиль.resolve()
    if путь.parent != корень or not путь.name.startswith("steam-cart-dashboard-"):
        raise ValueError("Отказ удалять профиль Edge вне временного каталога проекта.")
    ошибка = None
    # Edge закрывает фоновые процессы чуть позже, чем окно; ждём не более 15 секунд.
    for попытка in range(_ПОПЫТКИ_ОЧИСТКИ_ПРОФИЛЯ_EDGE):
        try:
            shutil.rmtree(путь)
            return True
        except FileNotFoundError as exc:
            # Edge может удалить lockfile одновременно с очисткой профиля.
            if not путь.exists():
                return True
            ошибка = exc
        except OSError as exc:
            ошибка = exc
        if попытка + 1 < _ПОПЫТКИ_ОЧИСТКИ_ПРОФИЛЯ_EDGE:
            time.sleep(_ПАУЗА_ОЧИСТКИ_ПРОФИЛЯ_EDGE)
    print(f"Временный профиль Edge оставлен в проекте: {путь} ({ошибка})")
    return False


def _открыть_окно_edge(url: str, профиль: Path, edge: str | None = None) -> subprocess.Popen | None:
    """Открыть Dashboard в отдельном Edge app-окне с временным гостевым профилем."""
    edge = edge or _найти_edge()
    if edge is None:
        return None
    try:
        return subprocess.Popen(
            [edge, f"--app={url}", "--guest", f"--user-data-dir={профиль}", "--no-first-run"],
            close_fds=True,
        )
    except OSError:
        return None


def _создать_сервер_с_резервным_портом(создатель, *аргументы, порт: int, резервный=True, **параметры):
    try:
        return создатель(*аргументы, порт=порт, **параметры)
    except OSError as exc:
        адрес_занят = (
            exc.errno == errno.EADDRINUSE
            or getattr(exc, "winerror", None) == 10048
        )
        if not резервный or порт != 8765 or not адрес_занят:
            raise
        print("Порт 8765 занят; панель использует свободный временный порт.")
        return создатель(*аргументы, порт=0, **параметры)


def main(*, on_ready=None, on_shutdown=None) -> int:
    parser = argparse.ArgumentParser(description="Steam Cart Manager локальная панель")
    parser.add_argument("--demo", action="store_true", help="запустить изолированные демонстрационные данные")
    parser.add_argument("--local", action="store_true", help="подключить явные read-only файлы магазина")
    parser.add_argument("--token-file", type=Path, help="файл токена для локального режима")
    parser.add_argument("--data-dir", default=r"C:\CardBot", help="каталог локальных данных (по умолчанию C:\\CardBot)")
    parser.add_argument(
        "--asf-instances", type=Path,
        help="необязательная конфигурация локальных ASF для управления после отдельного подтверждения",
    )
    parser.add_argument("--port", type=int, default=8765, help="локальный порт панели")
    parser.add_argument("--require-port", action="store_true", help="завершить запуск, если указанный порт занят")
    parser.add_argument("--app-window", action="store_true", help="открыть Dashboard отдельным окном Edge, если он установлен")
    parser.add_argument("--no-browser", action="store_true", help="не открывать браузер на сервере")
    args = parser.parse_args()
    if args.no_browser and args.app_window:
        parser.error("--no-browser несовместим с --app-window")
    if args.require_port and not 1 <= args.port <= 65535:
        parser.error("--require-port требует порт от 1 до 65535")
    if args.demo == args.local:
        parser.error("выберите один режим: --demo или --local")
    if args.asf_instances is not None and not args.local:
        parser.error("--asf-instances доступен только вместе с --local")
    if args.token_file is not None and not args.local:
        parser.error("--token-file доступен только вместе с --local")
    if args.demo:
        try:
            server = _создать_сервер_с_резервным_портом(
                создать_демо_сервер, порт=args.port, резервный=not args.require_port
            )
        except OSError as exc:
            if not args.require_port:
                raise
            parser.error(f"не удалось открыть указанный порт: {exc}")
        token = _ДЕМО_ТОКЕН
        mode = "ДЕМО"
    else:
        try:
            параметры = {}
            if args.token_file is not None:
                параметры["токен"] = _прочитать_файл_токена(args.token_file)
            if args.asf_instances is not None:
                параметры["управление_процессом_asf"] = загрузить_реестр_экземпляров_asf(
                    args.asf_instances,
                    project_dir=Path(__file__).resolve().parent,
                    data_dir=args.data_dir,
                )
            server, token = _создать_сервер_с_резервным_портом(
                создать_локальный_сервер, Path(args.data_dir), порт=args.port,
                резервный=not args.require_port, **параметры
            )
        except (OSError, TypeError, ValueError) as exc:
            if args.token_file is not None:
                parser.error("не удалось подготовить локальный режим с файлом токена")
            parser.error(f"не удалось подготовить локальный режим: {exc}")
        mode = "ЛОКАЛЬНЫЕ ДАННЫЕ, ТОЛЬКО ЧТЕНИЕ"
    try:
        notifier = DashboardSystemdNotifier.start(server.server_port)
    except RuntimeError as exc:
        server.server_close()
        parser.error(str(exc))
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Steam Cart Manager — {mode}.")
    print("Бот, ASF, площадки и внешние операции не запускаются.")
    if args.local and args.asf_instances is not None:
        print("Управление зарегистрированными ASF доступно только после предпросмотра и отдельного подтверждения.")
    if args.token_file is not None:
        print(f"Откройте {url} и введите токен из настроенного файла.")
    else:
        print(f"Откройте {url} и введите временный токен: {token}")
    print("Для остановки нажмите Ctrl+C.")
    try:
        if on_ready is not None:
            on_ready()
        if args.app_window:
            _КАТАЛОГ_ПРОФИЛЕЙ_EDGE.mkdir(parents=True, exist_ok=True)
            временный_профиль = Path(tempfile.mkdtemp(
                prefix="steam-cart-dashboard-", dir=_КАТАЛОГ_ПРОФИЛЕЙ_EDGE
            ))
            edge = _найти_edge()
            окна_до_запуска = _список_окон_edge(edge) if edge is not None else set()
            процесс_edge = _открыть_окно_edge(url, временный_профиль, edge=edge)
            окно_edge = None
            try:
                if процесс_edge is not None:
                    server.timeout = 0.25
                    try:
                        срок_запуска = time.monotonic() + 15
                        while окно_edge is None and time.monotonic() < срок_запуска:
                            server.handle_request()
                            новые_окна = _список_окон_edge(edge) - окна_до_запуска
                            if новые_окна:
                                окно_edge = min(новые_окна)
                                # Edge может восстановить исходный размер после первого запроса страницы.
                                # Обслуживаем локальные запросы и повторяем разворачивание при старте.
                                окно_развернуто = False
                                for _ in range(12):
                                    server.handle_request()
                                    if not _окно_edge_существует(окно_edge):
                                        break
                                    окно_развернуто = _развернуть_окно_edge(окно_edge) or окно_развернуто
                                    time.sleep(0.1)
                                if окно_развернуто:
                                    print("Окно Dashboard развёрнуто на текущем экране.")
                                else:
                                    print("Не удалось развернуть окно Dashboard; его можно развернуть вручную.")
                        if окно_edge is None:
                            print("Не удалось определить окно Edge; сервер работает до Ctrl+C.")
                            print(f"Профиль демо хранится в проекте: {временный_профиль}")
                            webbrowser.open(url)
                            server.serve_forever()
                        else:
                            print("Панель открыта в отдельном окне Edge с гостевым профилем.")
                            while _окно_edge_существует(окно_edge):
                                server.handle_request()
                    except KeyboardInterrupt:
                        if окно_edge is not None:
                            _закрыть_окно_edge(окно_edge)
                            _дождаться_закрытия_окна_edge(окно_edge)
                else:
                    print("Edge недоступен; панель откроется в обычном браузере.")
                    webbrowser.open(url)
                    server.serve_forever()
            finally:
                if процесс_edge is None or (окно_edge is not None and not _окно_edge_существует(окно_edge)):
                    _удалить_профиль_edge(временный_профиль)
                elif процесс_edge is not None:
                    print(f"Профиль оставлен внутри проекта до закрытия окна Edge: {временный_профиль}")
        else:
            if not args.no_browser:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if on_shutdown is not None:
                on_shutdown()
        finally:
            if notifier is not None:
                notifier.stop()
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
