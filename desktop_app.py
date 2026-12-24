"""Нативное окно Steam Cart Manager поверх WebView2 и существующего Dashboard."""
from __future__ import annotations

import argparse
import ctypes
import importlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
from typing import Any

_РАЗМЕР_ПО_УМОЛЧАНИЮ = (1440, 900)
_МИНИМАЛЬНЫЙ_РАЗМЕР = (960, 640)
_МАКСИМАЛЬНЫЙ_РАЗМЕР = (3840, 2160)
_ЗАПАС_ДЛЯ_РАМКИ_И_ПАНЕЛИ_ЗАДАЧ = 48
_ТАЙМАУТ_СЕРВЕРА = 0.25
_НАЗВАНИЕ_ПРИЛОЖЕНИЯ = "Steam Cart Manager 3.0"


def создать_демо_сервер(*, порт: int):
    from dashboard_demo import создать_демо_сервер as create_server

    return create_server(порт=порт)


def создать_локальный_сервер(каталог_данных: str | Path, *, порт: int, управление_процессом_asf=None, каталог_проекта=None, зарегистрировать_пакет=None):
    from dashboard_local import создать_локальный_сервер as create_server

    параметры = {"каталог_проекта": каталог_проекта} if каталог_проекта is not None else {}
    if зарегистрировать_пакет is not None:
        параметры["зарегистрировать_пакет"] = зарегистрировать_пакет
    return create_server(каталог_данных, порт=порт, управление_процессом_asf=управление_процессом_asf, **параметры)


def _путь_данных_приложения() -> Path:
    корень = os.environ.get("LOCALAPPDATA")
    if корень:
        return Path(корень) / "SteamCartManager"
    return Path.home() / "AppData" / "Local" / "SteamCartManager"


def _каталог_данных_окна(проект: Path | None, локальный: bool) -> Path:
    if проект is None:
        return _путь_данных_приложения()
    корень = проект.resolve(strict=True)
    if not корень.is_dir():
        raise ValueError("Каталог проекта недоступен.")
    папка = корень / "var" / "desktop-runtime"
    профиль = папка / ("local" if локальный else "demo")
    пути = [
        папка, папка / "README.md", профиль, профиль / "window.json",
        профиль / "window.json.tmp", профиль / "webview", профиль / "logs",
        *(профиль / "logs" / ("desktop.log" + суффикс) for суффикс in ("", ".1", ".2", ".3")),
    ]
    if any(путь.resolve() != путь for путь in пути):
        raise ValueError("Каталог интерфейса содержит перенаправленные пути.")
    папка.mkdir(parents=True, exist_ok=True)
    try:
        with (папка / "README.md").open("x", encoding="utf-8") as файл:
            файл.write(
                "# Файлы Windows-панели\n\n"
                "В demo и local хранятся настройки окна, журналы и профили WebView2 "
                "соответствующих режимов. Папка исключена из Git. "
                "Профили могут содержать локальные данные браузера. "
                "Не публикуйте их и не переносите в репозиторий. "
                "Данные магазина хранятся отдельно.\n"
            )
    except FileExistsError:
        pass
    return профиль


def _путь_ресурса(имя: str) -> Path:
    каталог = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return каталог / имя


def _размер_допустим(ширина: Any, высота: Any) -> bool:
    return (
        type(ширина) is int
        and type(высота) is int
        and _МИНИМАЛЬНЫЙ_РАЗМЕР[0] <= ширина <= _МАКСИМАЛЬНЫЙ_РАЗМЕР[0]
        and _МИНИМАЛЬНЫЙ_РАЗМЕР[1] <= высота <= _МАКСИМАЛЬНЫЙ_РАЗМЕР[1]
    )


def _прочитать_размер_окна(путь: Path) -> tuple[int, int]:
    try:
        состояние = json.loads(путь.read_text(encoding="utf-8"))
        ширина = состояние.get("width")
        высота = состояние.get("height")
        if _размер_допустим(ширина, высота):
            return ширина, высота
    except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
        pass
    return _РАЗМЕР_ПО_УМОЛЧАНИЮ


def _получить_размер_экрана() -> tuple[int, int] | None:
    if os.name != "nt":
        return None
    try:
        user32 = ctypes.windll.user32
        return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    except (AttributeError, OSError):
        return None


def _ограничить_размер_окна_экраном(
    ширина: int, высота: int, размер_экрана: tuple[int, int] | None
) -> tuple[int, int]:
    if размер_экрана is None:
        return ширина, высота
    пределы = tuple(
        max(минимум, размер - _ЗАПАС_ДЛЯ_РАМКИ_И_ПАНЕЛИ_ЗАДАЧ)
        for размер, минимум in zip(размер_экрана, _МИНИМАЛЬНЫЙ_РАЗМЕР)
    )
    return min(ширина, пределы[0]), min(высота, пределы[1])


def _сохранить_размер_окна(путь: Path, ширина: int, высота: int) -> None:
    if not _размер_допустим(ширина, высота):
        return
    временный_путь = путь.with_suffix(путь.suffix + ".tmp")
    try:
        путь.parent.mkdir(parents=True, exist_ok=True)
        временный_путь.write_text(
            json.dumps({"width": ширина, "height": высота}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(временный_путь, путь)
    except OSError:
        try:
            временный_путь.unlink(missing_ok=True)
        except OSError:
            pass


def _настроить_журнал(каталог: Path) -> logging.Logger:
    журнал = logging.getLogger("steam_cart_manager.desktop")
    if журнал.handlers:
        return журнал
    папка_журнала = каталог / "logs"
    папка_журнала.mkdir(parents=True, exist_ok=True)
    обработчик = RotatingFileHandler(
        папка_журнала / "desktop.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    обработчик.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    журнал.addHandler(обработчик)
    журнал.setLevel(logging.INFO)
    журнал.propagate = False
    return журнал


def _показать_ошибку(сообщение: str) -> None:
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, сообщение, "Steam Cart Manager", 0x10)
    else:
        print(сообщение, file=sys.stderr)


def _создать_аргументы() -> argparse.ArgumentParser:
    разборщик = argparse.ArgumentParser(description="Steam Cart Manager для Windows")
    разборщик.add_argument("--local", action="store_true", help="открыть локальные данные только для чтения")
    разборщик.add_argument("--data-dir", default=r"C:\CardBot", help="каталог разрешённых данных магазина")
    разборщик.add_argument("--project-dir", type=Path, help="каталог проекта для файлов панели и подготовки обновлений")
    разборщик.add_argument("--asf-executable", type=Path, help="явно выбранный локальный ArchiSteamFarm.exe")
    разборщик.add_argument("--asf-work-dir", type=Path, help="рабочий каталог выбранного экземпляра ASF")
    разборщик.add_argument("--asf-sha256", help="SHA-256 доверенного исполняемого файла ASF")
    разборщик.add_argument("--asf-instances", type=Path, help="явная конфигурация нескольких локальных экземпляров ASF")
    разборщик.add_argument("--smoke-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--playerok-sdk-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--shop-sandbox-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--startup-health-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--health-profile-dir", type=Path, help=argparse.SUPPRESS)
    разборщик.add_argument("--plugin-wasm-check", type=Path, help=argparse.SUPPRESS)
    return разборщик


def _проверить_демо_запуск() -> int:
    from http.client import HTTPConnection

    try:
        from services.panel_update_download import prepare_panel_update
        from services.windows_update_bridge import DesktopUpdateBridge
        if not callable(prepare_panel_update) or not callable(DesktopUpdateBridge):
            return 1
        with создать_демо_сервер(порт=0) as сервер:
            поток = threading.Thread(target=сервер.serve_forever, daemon=True)
            поток.start()
            соединение = HTTPConnection("127.0.0.1", сервер.server_port, timeout=5)
            try:
                соединение.request("GET", "/")
                страница = соединение.getresponse()
                if страница.status != 200 or b"/app.js" not in страница.read():
                    return 1
                соединение.request("GET", "/app.js")
                скрипт = соединение.getresponse()
                if скрипт.status != 200 or b"/api/status" not in скрипт.read():
                    return 1
                return 0
            finally:
                соединение.close()
                сервер.shutdown()
                поток.join(timeout=3)
    except Exception:
        return 1


def main(argv: list[str] | None = None) -> int:
    разборщик = _создать_аргументы()
    аргументы = разборщик.parse_args(argv)
    if аргументы.startup_health_check or аргументы.health_profile_dir is not None:
        if (not аргументы.startup_health_check or аргументы.health_profile_dir is None
                or not аргументы.health_profile_dir.is_absolute() or аргументы.local
                or аргументы.project_dir or аргументы.asf_executable or аргументы.asf_work_dir
                or аргументы.asf_sha256 or аргументы.asf_instances or аргументы.smoke_check
                or аргументы.shop_sandbox_check or аргументы.playerok_sdk_check or аргументы.plugin_wasm_check):
            разборщик.error("Проверка окна требует отдельного абсолютного каталога профиля и запускается только в демо.")
        from desktop_startup_health import check_desktop_startup
        return check_desktop_startup(аргументы.health_profile_dir, создать_демо_сервер)
    if аргументы.plugin_wasm_check is not None:
        try:
            import wasmtime
            from services.plugin_wasm_runner import run_plugin_preview
            module = wasmtime.wat2wasm('''(module (memory (export "memory") 1)
                (data (i32.const 0) "{}")
                (func (export "alloc") (param i32) (result i32) i32.const 1024)
                (func (export "handle") (param i32 i32) (result i64) i64.const 2))''')
            return 0 if run_plugin_preview(bytes(module), аргументы.plugin_wasm_check) == {} else 1
        except Exception:
            return 1
    регистрация_asf = (аргументы.asf_executable, аргументы.asf_work_dir, аргументы.asf_sha256)
    if (
        any(регистрация_asf) and (not all(регистрация_asf) or not аргументы.local or аргументы.smoke_check)
    ) or (
        аргументы.asf_instances is not None
        and (not аргументы.local or аргументы.smoke_check or any(регистрация_asf))
    ):
        разборщик.error(
            "Для управления ASF укажите --local и либо --asf-instances, либо все три параметра одиночного экземпляра."
        )
    if аргументы.shop_sandbox_check:
        try:
            from services.shop_sandbox_scenarios import (
                КОЛИЧЕСТВО_СЦЕНАРИЕВ_МАГАЗИНА, выполнить_сценарии_магазина,
            )
            return 0 if len(выполнить_сценарии_магазина()) == КОЛИЧЕСТВО_СЦЕНАРИЕВ_МАГАЗИНА else 1
        except Exception:
            return 1
    if аргументы.playerok_sdk_check:
        try:
            account = importlib.import_module("PyPlayerokAPI.account")
            item = importlib.import_module("PyPlayerokAPI.models.item")
            importlib.import_module("PyPlayerokAPI.transport")
            return 0 if hasattr(account, "AccountClient") and hasattr(item, "MyItem") else 1
        except Exception:
            return 1
    if аргументы.smoke_check:
        return _проверить_демо_запуск()
    сервер = None
    поток_сервера = None
    остановка = None
    журнал = None
    путь_журнала = None
    try:
        webview = importlib.import_module("webview")
        каталог_приложения = _каталог_данных_окна(аргументы.project_dir, аргументы.local)
        путь_журнала = каталог_приложения / "logs" / "desktop.log"
        каталог_приложения.mkdir(parents=True, exist_ok=True)
        журнал = _настроить_журнал(каталог_приложения)
        путь_окна = каталог_приложения / "window.json"
        ширина, высота = _прочитать_размер_окна(путь_окна)
        ширина, высота = _ограничить_размер_окна_экраном(
            ширина, высота, _получить_размер_экрана()
        )

        мост_обновления = None
        if аргументы.local and аргументы.project_dir is not None:
            from services.windows_update_bridge import DesktopUpdateBridge, installed_panel
            if installed_panel():
                from importlib.util import find_spec
                мост_обновления = DesktopUpdateBridge(аргументы.project_dir, "playerok" if find_spec("PyPlayerokAPI") else "standard")

        if аргументы.local:
            каталог_данных = Path(аргументы.data_dir)
            параметры_проекта = {"каталог_проекта": аргументы.project_dir} if аргументы.project_dir is not None else {}
            if мост_обновления is not None:
                параметры_проекта["зарегистрировать_пакет"] = мост_обновления._register
            if аргументы.asf_instances is not None:
                from services.asf_instance_config import загрузить_реестр_экземпляров_asf

                каталог_данных = каталог_данных.resolve(strict=True)
                реестр_asf = загрузить_реестр_экземпляров_asf(
                    аргументы.asf_instances,
                    project_dir=Path(__file__).resolve().parent,
                    data_dir=каталог_данных,
                )
                сервер, токен = создать_локальный_сервер(
                    каталог_данных, порт=0, управление_процессом_asf=реестр_asf, **параметры_проекта,
                )
                заголовок = f"{_НАЗВАНИЕ_ПРИЛОЖЕНИЯ} — управление ASF"
            elif all(регистрация_asf):
                from runtime.asf_maintenance import asf_maintenance
                from services.asf_lifecycle import AsfControlSession, AsfLifecycle
                from services.asf_windows_host import WindowsAsfProcessHost

                каталог_данных = каталог_данных.resolve(strict=True)
                host = WindowsAsfProcessHost(*регистрация_asf)
                session = AsfControlSession(
                    AsfLifecycle(host, lambda: asf_maintenance(Path(__file__).parent, каталог_данных)),
                    str(аргументы.asf_work_dir),
                )
                сервер, токен = создать_локальный_сервер(
                    каталог_данных, порт=0, управление_процессом_asf=session, **параметры_проекта,
                )
                заголовок = f"{_НАЗВАНИЕ_ПРИЛОЖЕНИЯ} — управление ASF"
            else:
                сервер, токен = создать_локальный_сервер(каталог_данных, порт=0, **параметры_проекта)
                заголовок = f"{_НАЗВАНИЕ_ПРИЛОЖЕНИЯ} — только чтение"
        else:
            сервер = создать_демо_сервер(порт=0)
            токен = None
            заголовок = f"{_НАЗВАНИЕ_ПРИЛОЖЕНИЯ} — демо"

        путь_иконки = _путь_ресурса("assets/steam_cart_manager.ico")
        адрес = f"http://127.0.0.1:{сервер.server_port}/"
        параметры_окна = {"js_api": мост_обновления} if мост_обновления is not None else {}
        окно = webview.create_window(
            заголовок,
            адрес,
            width=ширина,
            height=высота,
            x=0,
            y=0,
            min_size=_МИНИМАЛЬНЫЙ_РАЗМЕР,
            resizable=True,
            zoomable=True,
            text_select=True,
            confirm_close=False,
            **параметры_окна,
        )
        if мост_обновления is not None:
            мост_обновления._bind(окно, адрес)
        размер_окна = [ширина, высота]
        окно.events.resized += lambda новая_ширина, новая_высота: размер_окна.__setitem__(
            slice(None), [новая_ширина, новая_высота]
        )
        окно.events.closed += lambda: _сохранить_размер_окна(
            путь_окна, размер_окна[0], размер_окна[1]
        )

        if токен is not None:
            заполнение_токена = (
                "(() => { "
                f"if (window.location.origin !== {json.dumps(адрес.rstrip('/'))}) return; "
                "const input = document.querySelector('#токен'); "
                "const form = document.querySelector('#форма'); "
                f"if (input && form) {{ input.value = {json.dumps(токен)}; form.requestSubmit(); }} }})()"
            )
            def авторизовать_локальное_окно() -> None:
                текущий_адрес = окно.get_current_url()
                if текущий_адрес and текущий_адрес.partition("#")[0] == адрес:
                    окно.evaluate_js(заполнение_токена)

            окно.events.loaded += авторизовать_локальное_окно

        остановка = threading.Event()
        сервер.timeout = _ТАЙМАУТ_СЕРВЕРА

        def обслуживать_сервер() -> None:
            while not остановка.is_set():
                сервер.handle_request()

        поток_сервера = threading.Thread(
            target=обслуживать_сервер, name="SteamCartManager-Dashboard", daemon=True
        )
        поток_сервера.start()
        журнал.info("Запуск локального окна режима %s", "только чтение" if токен else "демо")
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(каталог_приложения / "webview"),
            icon=str(путь_иконки),
        )
        return 0
    except Exception as exc:
        try:
            if журнал is not None:
                журнал.exception("Не удалось запустить Windows-приложение")
        except Exception:
            pass
        подсказка = f"Проверьте журнал {путь_журнала}." if путь_журнала else (
            "Проверьте доступность каталога проекта и среды WebView2."
        )
        _показать_ошибку(
            f"Steam Cart Manager не удалось запустить. {подсказка} "
            f"(тип ошибки: {type(exc).__name__})."
        )
        return 1
    finally:
        if остановка is not None:
            остановка.set()
        if поток_сервера is not None:
            поток_сервера.join(timeout=3)
        if сервер is not None:
            сервер.server_close()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--plugin-wasm-worker":
        from services.plugin_wasm_worker import worker_main
        raise SystemExit(worker_main(sys.argv[2]) if len(sys.argv) == 3 else 1)
    raise SystemExit(main())
