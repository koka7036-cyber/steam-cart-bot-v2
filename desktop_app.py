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


def создать_локальный_сервер(каталог_данных: str | Path, *, порт: int, управление_процессом_asf=None, каталог_проекта=None, зарегистрировать_пакет=None, удалённые_экземпляры_asf=None, рабочий_профиль=None):
    from dashboard_local import создать_локальный_сервер as create_server

    параметры = {"каталог_проекта": каталог_проекта} if каталог_проекта is not None else {}
    if рабочий_профиль is not None:
        параметры["рабочий_профиль"] = рабочий_профиль
    if удалённые_экземпляры_asf is not None:
        параметры["удалённые_экземпляры_asf"] = удалённые_экземпляры_asf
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
    from services.desktop_runtime_paths import project_runtime_profile

    return project_runtime_profile(проект, локальный)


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
    разборщик.add_argument("--demo", action="store_true", help="открыть демонстрационную панель")
    разборщик.add_argument("--sandbox", action="store_true", help="открыть отдельный тестовый профиль без внешней сети")
    разборщик.add_argument("--workspace-dir", type=Path, help=argparse.SUPPRESS)
    разборщик.add_argument("--telegram-worker", type=Path, help=argparse.SUPPRESS)
    разборщик.add_argument("--browser-demo", action="store_true",
                           help="открыть изолированное демо в системном браузере")
    разборщик.add_argument("--data-dir", default=r"C:\CardBot", help="каталог разрешённых данных магазина")
    разборщик.add_argument("--project-dir", type=Path, help="каталог проекта для файлов панели и подготовки обновлений")
    разборщик.add_argument("--asf-executable", type=Path, help="явно выбранный локальный ArchiSteamFarm.exe")
    разборщик.add_argument("--asf-work-dir", type=Path, help="рабочий каталог выбранного экземпляра ASF")
    разборщик.add_argument("--asf-sha256", help="SHA-256 доверенного исполняемого файла ASF")
    разборщик.add_argument("--asf-remote-instances", type=Path, help="конфигурация удалённых ASF IPC только для чтения")
    разборщик.add_argument("--asf-instances", type=Path, help="явная конфигурация нескольких локальных экземпляров ASF")
    разборщик.add_argument("--diagnostics-quiet", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--diagnose-startup", action="store_true", help="проверить запуск без окна и торговых сервисов")
    разборщик.add_argument("--smoke-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--playerok-sdk-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--shop-sandbox-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--funpay-official-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--seller-restart-check", action="store_true", help=argparse.SUPPRESS)
    разборщик.add_argument("--seller-acceptance-stage", nargs=2, metavar=("PROFILE", "STAGE"), help=argparse.SUPPRESS)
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
    raw = sys.argv[1:] if argv is None else argv
    if "--seller-native-check" in raw:
        if len(raw) != 2 or raw[0] != "--seller-native-check":
            return 2
        try:
            from desktop_startup_health import check_seller_desktop_startup
            return check_seller_desktop_startup(Path(raw[1]), создать_локальный_сервер)
        except Exception:
            return 1
    if "--seller-browser-check" in raw:
        if len(raw) != 2 or raw[0] != "--seller-browser-check":
            return 2
        try:
            from services.seller_browser_acceptance import run_browser_acceptance
            return run_browser_acceptance(Path(raw[1]), создать_локальный_сервер)
        except Exception:
            # В оконной сборке проверка должна завершиться без диалога и трассировки.
            return 1
    разборщик = _создать_аргументы()
    аргументы = разборщик.parse_args(argv)
    if аргументы.seller_restart_check or аргументы.seller_acceptance_stage:
        try:
            from services.seller_acceptance import check_seller_restart, seller_restart_stage
            if аргументы.seller_acceptance_stage:
                seller_restart_stage(*аргументы.seller_acceptance_stage)
            else:
                check_seller_restart()
            return 0
        except Exception:
            return 1
    if аргументы.funpay_official_check:
        from services.funpay_official_selfcheck import check_funpay_official
        try:
            check_funpay_official()
            return 0
        except Exception:
            diagnostic = os.environ.get("STEAM_CART_SANDBOX_DIAGNOSTICS")
            if diagnostic:
                import traceback
                try:
                    Path(diagnostic).write_text(traceback.format_exc(), encoding="utf-8")
                except OSError:
                    pass
            return 1
    if аргументы.telegram_worker is not None:
        from services.seller_telegram_admin import run_worker
        return run_worker(аргументы.telegram_worker) if аргументы.telegram_worker.is_absolute() else 2
    if (аргументы.demo and (аргументы.local or аргументы.sandbox or аргументы.workspace_dir is not None)) or (
        (аргументы.sandbox or аргументы.workspace_dir is not None) and аргументы.local
    ) or (
        аргументы.workspace_dir is not None and not аргументы.workspace_dir.is_absolute()
    ):
        разборщик.error("Выберите один режим и укажите абсолютный путь нового рабочего профиля.")
    if аргументы.browser_demo:
        if (аргументы.local or аргументы.asf_executable or аргументы.asf_work_dir
                or аргументы.asf_sha256 or аргументы.asf_instances or аргументы.asf_remote_instances
                or аргументы.diagnose_startup or аргументы.diagnostics_quiet or аргументы.smoke_check
                or аргументы.playerok_sdk_check or аргументы.shop_sandbox_check
                or аргументы.startup_health_check or аргументы.health_profile_dir or аргументы.plugin_wasm_check):
            разборщик.error("--browser-demo разрешён только для отдельного деморежима.")
        from desktop_browser_demo import run_browser_demo
        try:
            результат = run_browser_demo(создать_демо_сервер)
        except (OSError, ValueError):
            результат = 1
        if результат:
            _показать_ошибку("Не удалось открыть демо в системном браузере.")
        return результат
    if аргументы.asf_remote_instances is not None and (not аргументы.local or аргументы.smoke_check
            or аргументы.shop_sandbox_check or аргументы.playerok_sdk_check or аргументы.plugin_wasm_check):
        разборщик.error("--asf-remote-instances разрешён только с --local.")
    if аргументы.diagnostics_quiet and not аргументы.diagnose_startup:
        разборщик.error("--diagnostics-quiet требует --diagnose-startup.")
    if аргументы.diagnose_startup:
        if (аргументы.project_dir is None or аргументы.local or аргументы.asf_executable
                or аргументы.asf_work_dir or аргументы.asf_sha256 or аргументы.asf_instances
                or аргументы.asf_remote_instances or аргументы.smoke_check or аргументы.shop_sandbox_check
                or аргументы.playerok_sdk_check or аргументы.plugin_wasm_check
                or аргументы.startup_health_check or аргументы.health_profile_dir):
            разборщик.error("--diagnose-startup требует только --project-dir.")
        from desktop_diagnostics import write_startup_diagnostics
        try:
            отчёт, проверки = write_startup_diagnostics(аргументы.project_dir)
        except (OSError, ValueError):
            if not аргументы.diagnostics_quiet:
                _показать_ошибку("Не удалось сохранить диагностику. Проверьте каталог проекта и права записи.")
            return 1
        сообщение = f"Диагностика сохранена: {отчёт}"
        if not аргументы.diagnostics_quiet:
            if sys.stdout is None and os.name == "nt":
                ctypes.windll.user32.MessageBoxW(None, сообщение, "Steam Cart Manager", 0x40)
            else:
                print(сообщение)
        return 1 if any(статус != "ОК" for _, статус, _ in проверки) else 0
    if аргументы.startup_health_check or аргументы.health_profile_dir is not None:
        if (not аргументы.startup_health_check or аргументы.health_profile_dir is None
                or not аргументы.health_profile_dir.is_absolute() or аргументы.local
                or аргументы.project_dir or аргументы.asf_executable or аргументы.asf_work_dir
                or аргументы.asf_sha256 or аргументы.asf_instances or аргументы.asf_remote_instances or аргументы.smoke_check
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
            if len(выполнить_сценарии_магазина()) != КОЛИЧЕСТВО_СЦЕНАРИЕВ_МАГАЗИНА:
                return 1
            from services.seller_acceptance import check_seller_workspace
            check_seller_workspace()
            return 0
        except Exception:
            diagnostic = os.environ.get("STEAM_CART_SANDBOX_DIAGNOSTICS")
            if diagnostic:
                import traceback
                try:
                    Path(diagnostic).write_text(traceback.format_exc(), encoding="utf-8")
                except OSError:
                    pass
            return 1
    if аргументы.playerok_sdk_check:
        try:
            account = importlib.import_module("PyPlayerokAPI.account")
            item = importlib.import_module("PyPlayerokAPI.models.item")
            importlib.import_module("PyPlayerokAPI.transport")
            keyed = importlib.import_module("PlayerokAPI")
            return 0 if hasattr(account, "AccountClient") and hasattr(item, "MyItem") and hasattr(keyed, "Account") else 1
        except Exception:
            return 1
    if аргументы.smoke_check:
        return _проверить_демо_запуск()
    сервер = None
    профиль_сервиса = None
    поток_сервера = None
    остановка = None
    журнал = None
    путь_журнала = None
    этап = "загрузка модуля окна"
    try:
        webview = importlib.import_module("webview")
        этап = "подготовка профиля панели"
        каталог_приложения = _каталог_данных_окна(аргументы.project_dir, аргументы.local)
        путь_журнала = каталог_приложения / "logs" / "desktop.log"
        каталог_приложения.mkdir(parents=True, exist_ok=True)
        журнал = _настроить_журнал(каталог_приложения)
        путь_окна = каталог_приложения / "window.json"
        ширина, высота = _прочитать_размер_окна(путь_окна)
        ширина, высота = _ограничить_размер_окна_экраном(
            ширина, высота, _получить_размер_экрана()
        )

        этап = "подготовка локальной панели"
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
            if аргументы.asf_remote_instances is not None:
                from services.asf_remote_instances import load_remote_instances
                параметры_проекта["удалённые_экземпляры_asf"] = load_remote_instances(аргументы.asf_remote_instances)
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
        elif аргументы.demo:
            сервер = создать_демо_сервер(порт=0)
            токен = None
            заголовок = f"{_НАЗВАНИЕ_ПРИЛОЖЕНИЯ} — демо"
        else:
            from services.seller_workspace import SellerWorkspace, initialize_workspace
            изолированный = аргументы.sandbox or аргументы.workspace_dir is not None
            профиль = initialize_workspace(аргументы.workspace_dir or (_путь_данных_приложения() /
                ("store-seller-sandbox-v3" if изолированный else "store-seller-v3")), isolated=изолированный)
            if изолированный:
                # Тестовое окно не может обратиться к внешней сети.
                def запретить_внешнюю_сеть(event, args):
                    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
                        raise OSError("Внешняя сеть отключена в тестовом профиле.")
                sys.addaudithook(запретить_внешнюю_сеть)
            профиль_сервиса = SellerWorkspace(профиль, isolated=изолированный)
            сервер, токен = создать_локальный_сервер(
                профиль, порт=0, каталог_проекта=профиль,
                рабочий_профиль=профиль_сервиса,
            )
            заголовок = f"{_НАЗВАНИЕ_ПРИЛОЖЕНИЯ} — {'тестовый профиль' if изолированный else 'рабочий профиль'}"

        этап = "создание окна WebView2"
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
        этап = "запуск WebView2"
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
                журнал.error("Не удалось запустить Windows-приложение. Этап: %s. Тип: %s", этап, type(exc).__name__)
        except Exception:
            pass
        подсказка = f"Проверьте журнал {путь_журнала}." if путь_журнала else (
            "Проверьте доступность каталога проекта и среды WebView2."
        )
        _показать_ошибку(
            f"Steam Cart Manager не удалось запустить. {подсказка} "
            f"Этап: {этап}. Тип ошибки: {type(exc).__name__}."
        )
        return 1
    finally:
        if профиль_сервиса is not None:
            профиль_сервиса.close()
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
