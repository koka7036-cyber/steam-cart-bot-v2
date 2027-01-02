"""Полный изолированный прогон. Запуск — python scripts/full_test.py --help."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

if __package__:
    from .full_test_progress import safe_nodeid
else:
    from full_test_progress import safe_nodeid

ROOT = Path(__file__).resolve().parents[1]
GUARD = Path(__file__).resolve().parent / "full_test_guard"

# Никаких вызовов Windows API. Проверяем установленный обработчик и синтетическую память.
VAULT_PREFLIGHT = """
import sys
from sitecustomize import ACTIVE, CREDENTIALS_ACTIVE
if not ACTIVE or not CREDENTIALS_ACTIVE:
    raise SystemExit("Тестовая изоляция не установлена")
from services import windows_connection_secrets as connection
if (connection._api.__module__ != "credential_guard" or
        type(getattr(connection._read_secret, "__self__", None)).__name__ != "SyntheticCredentials"):
    raise SystemExit("Изоляция подключений не подтверждена")
connection._write_secret("SCB-SYNTHETIC-PREFLIGHT", "synthetic-only", replace=False)
if connection._read_secret("SCB-SYNTHETIC-PREFLIGHT") != "synthetic-only":
    raise SystemExit("Синтетическое хранилище недоступно")
try:
    sys.audit("ctypes.dlsym", None, "CredReadW")
except PermissionError:
    pass
else:
    raise SystemExit("Прямое обращение к Windows не заблокировано")
"""


def isolated_environment(base: Path, pythonpaths=(), browser_cache=None):
    # Не наследуем токены, настройки магазина, proxy и пользовательские профили.
    # Windows может вернуть TEMP в форме 8.3 (RUNNER~1). Профиль проверяет
    # канонический путь, поэтому дочерним процессам передаём уже раскрытый путь.
    base = base.resolve()
    keep = ("PATH", "SystemRoot", "SystemDrive", "WINDIR", "COMSPEC", "PATHEXT", "ProgramFiles",
            "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "NUMBER_OF_PROCESSORS")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    if os.name == "nt":
        # Установщик проверяет OS, а OpenSSH -G требует системный ProgramData.
        env["OS"] = "Windows_NT"
        # Только признаки размещённого GitHub runner нужны для известных
        # ограничений консоли. Хранилище учётных данных остаётся изолированным.
        if (os.environ.get("GITHUB_ACTIONS") == "true"
                and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"):
            env.update(GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted")
    for folder in ("home", "local", "roaming", "tmp", "data"):
        (base / folder).mkdir(parents=True, exist_ok=True)
    env.update({"HOME": str(base / "home"), "USERPROFILE": str(base / "home"),
                "LOCALAPPDATA": str(base / "local"), "APPDATA": str(base / "roaming"),
                "TEMP": str(base / "tmp"), "TMP": str(base / "tmp"), "TMPDIR": str(base / "tmp"),
                "CARDBOT_DATA_DIR": str(base / "data"), "TG_TOKEN": "1:ci",
                "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "DASHBOARD_BROWSER_TESTS": "1",
                "SCB_FULL_TEST_GUARD_LOG": str(base / "network-denied.log"),
                "PYTHONPATH": os.pathsep.join(map(str, (GUARD, ROOT, *pythonpaths)))})
    if browser_cache:
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_cache)
    env["SCB_TEST_BROWSER"] = "chromium"
    return env


def windows_installer_environment(env):
    # Вложенный TEMP полного прогона может превысить MAX_PATH при распаковке.
    # Скрипт установщика сам создаёт случайные каталоги с маркерами в системном TEMP.
    temp = tempfile.gettempdir()
    return dict(env, TEMP=temp, TMP=temp, TMPDIR=temp)


def _test_module(case: str) -> str:
    match = re.search(r"(?:^|[.\/])(test_[A-Za-z0-9_]+)(?=\.|::|$)", case)
    return match.group(1) if match else ""


_FILESYSTEM_TESTS = frozenset("""
    test_asf_instance_config test_asf_plugin_rollback test_asf_plugin_rollback_lab
    test_asf_remote_instances test_asf_remote_store test_catalog_activity_editor
    test_dashboard_asf_remote_integration test_dashboard_logs test_dashboard_orders
    test_dashboard_token_file test_digital_binding_editor test_digital_order_event_reader
    test_exact_stock_reader test_financial_delivery_reconciliation test_funpay_inbox_index
    test_gengine_snapshot_library test_legacy_migration_audit test_legacy_migration_rehearsal
    test_local_ai_settings test_manage_supplier_keyring_backup test_pricing_schedule_runner
    test_refund_review_retry_store test_runtime_backup_restored test_seller_browser_acceptance
    test_steam_asf_binding_snapshot test_steam_profile_drafts test_steam_session_file_source
    test_store_restore_panel test_windows_dashboard_task
""".split())
_WINDOWS_TESTS = frozenset("""
    test_asf_installations test_asf_log_diagnostics test_asf_windows_host test_run_dashboard
    test_windows_backup_task test_windows_dashboard_task test_windows_dashboard_task_manager
    test_windows_installer_test_root test_windows_update_bridge test_windows_update_package
""".split())
_LINUX_TESTS = frozenset("""
    test_dashboard_systemd_notify test_dashboard_systemd_unit test_dashboard_token_file
    test_live_store_backup test_process_guards test_supplier_systemd_credentials
    test_systemd_backup_import test_systemd_bundle_lifecycle
""".split())
_FILESYSTEM_REASON = re.compile(
    r"(?:Файловая система не поддерживает (?:ж[её]сткие|символические) ссылки|"
    r"(?:Ж[её]сткие|Символьные|Символические) ссылки недоступны|"
    r"Создание (?:символических ссылок|символьных ссылок|symlink(?: каталога)?) недоступно(?: .*)?|"
    r"Нет разрешения (?:на создание (?:символической ссылки|символических ссылок)|"
    r"создавать (?:символьные|ж[её]сткие) ссылки|на (?:символические ссылки|создание символических ссылок))|"
    r"Нет поддержки ж[её]стких ссылок)", re.I)

# Эти проверки требуют права на создание symlink в Windows. Разрешаем только
# подтверждённые пары имени теста и причины, без общего разрешения OSError.
_WINDOWS_SYMLINK_SKIPS = {
    ("test_asf_log_diagnostics", "test_log_symlink_is_rejected"):
        "Windows не разрешил создать тестовую символическую ссылку: OSError",
    ("test_asf_log_diagnostics", "test_parent_directory_symlink_is_rejected"):
        "Windows не разрешил создать тестовую ссылку каталога: OSError",
    ("test_asf_log_diagnostics", "test_file_replaced_by_symlink_between_check_and_open_is_rejected"):
        "Windows не разрешил гонку со ссылкой: OSError",
    ("test_runtime_backup", "test_coordinated_store_backup_rejects_uncovered_directory_link"):
        "directory symlinks are unavailable: OSError",
    ("test_runtime_backup", "test_restore_refuses_dangling_destination_symlink"):
        "directory symlinks are unavailable: OSError",
    ("test_runtime_backup", "test_restore_refuses_backup_file_symlink"):
        "file symlinks are unavailable: OSError",
}


def skip_is_explained(case: str, reason: str, platform: str = sys.platform) -> bool:
    """Разрешаем только известную пару модуля и причины пропуска."""
    module = _test_module(case)
    reason = reason.strip().rstrip(".")
    if (platform == "win32" and case ==
            "tests.test_seller_backup_replay::test_restore_refuses_link_in_destination_parent"
            and reason in ("Ссылки на каталоги недоступны: OSError",
                           "Ссылки на каталоги недоступны: NotImplementedError")):
        return True
    if platform == "win32" and _WINDOWS_SYMLINK_SKIPS.get((module, case.rsplit("::", 1)[-1])) == reason:
        return True
    expected = {
        "test_asf_lifecycle_integration": (
            "Нужна явно указанная официальная сборка ASF для изолированной проверки Windows",),
        "test_runtime_backup_windows": (
            "Writes a unique synthetic entry to the disposable GitHub-hosted Windows vault",),
        "test_runtime_backup_cross_profile": (
            "Экспорт запускается только на отдельном GitHub-hosted Windows-runner",
            "Импорт запускается на новом GitHub-hosted Windows-runner"),
        "test_supplier_systemd_recovery_integration": (
            "Требуется отдельный контейнер Linux с подготовленным ключом systemd",),
    }
    if module in expected:
        return reason in expected[module]
    if module == "test_asf_windows_host":
        if reason == "Hosted runner не поддерживает стабильный отдельный Windows-console shutdown; контракт проверяется fake-тестом":
            return platform == "win32"
        if ("test_shutdown_sends_cancel_only_to_isolated_console_child" in case and
            reason == ("Неинтерактивный запуск без терминала: отдельная консоль Windows не подтверждена; "
                       "контракт остановки проверяется fake-тестами")):
            return platform == "win32"
    if module in _FILESYSTEM_TESTS and _FILESYSTEM_REASON.fullmatch(reason):
        return True
    if module in _WINDOWS_TESTS and platform != "win32":
        return bool(re.fullmatch(
            r"Windows PowerShell process query is Windows-only|UNC-маршрут существует только в Windows|"
            r"Нуж(?:ен Windows|на (?:файловая система|консоль) Windows|ен PowerShell 7 на Windows)|"
            r"Проверяется Windows API управления окнами|Установщик Windows|Компилятор установщика доступен в Windows", reason))
    if module in _LINUX_TESTS and platform != "linux":
        return bool(re.fullmatch(
            r"Требуется (?:Unix datagram|systemd-analyze(?: на Linux)?|Linux(?: Unix datagram)?)|"
            r"FIFO доступен только на POSIX|POSIX flock is exercised on Linux CI|"
            r"Нужен безопасный Linux reader systemd|systemd credentials доступны только на Linux|"
            r"Нужны права и семантика файлов Linux", reason))
    return False


def sdk_skip_modules(skips):
    """Модули, пропущенные именно из-за отсутствующего Playerok SDK."""
    modules = set()
    for skip in skips:
        if not re.search(r"(?:could not import|No module named).*?(?:PyPlayerokAPI|PlayerokAPI)|"
                         r"PyPlayerokAPI установлен только|Требуется дополнительный SDK Playerok", skip["reason"], re.I):
            continue
        module = _test_module(skip["test"])
        if module:
            modules.add("tests/" + module + ".py")
    return sorted(modules)


def junit_summary(path: Path):
    if not path.exists():
        return {"error": "JUnit-отчёт не создан", "skips": []}
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return {"error": "Некорректный JUnit-отчёт", "skips": []}
    cases = list(root.iter("testcase"))
    skips = []
    for case in cases:
        for skip in case.findall("skipped"):
            identity = "::".join(filter(None, (case.get("classname"), case.get("name"))))
            collection = skip.get("message") == "collection skipped"
            reason = ((skip.text or "").strip() if collection else
                      skip.get("message", "") or (skip.text or "").strip())
            kind = skip.get("type", "")
            skips.append({"test": identity, "reason": reason,
                          "explained": "xfail" not in kind.lower() and skip_is_explained(identity, reason),
                          "type": kind, "collection": collection})
    passed_modules, passed_cases, failed_modules = set(), set(), set()
    for case in cases:
        identity = "::".join(filter(None, (case.get("classname"), case.get("name"))))
        if any(case.find(tag) is not None for tag in ("failure", "error")):
            if module := _test_module(identity):
                failed_modules.add(module)
        if not any(case.find(tag) is not None for tag in ("skipped", "failure", "error")):
            passed_cases.add(identity)
            if module := _test_module(identity):
                passed_modules.add(module)
    return {"total": len(cases), "failures": sum(len(c.findall("failure")) for c in cases),
            "errors": sum(len(c.findall("error")) for c in cases), "skips": skips,
            "passed_modules": sorted(passed_modules), "passed_cases": sorted(passed_cases),
            "failed_modules": sorted(failed_modules)}


def resolve_sdk_skips(summary, sdk_summary, sdk_exit_code):
    """Пропуск закрывается только успешно выполненным тем же модулем SDK-прогона."""
    # Код 1 означает обычные падения тестов. Они сохраняют общий статус failed,
    # но не отменяют доказанный успех независимого теста в завершённом JUnit.
    if (sdk_exit_code not in (0, 1) or not sdk_summary.get("total") or "error" in sdk_summary
            or sdk_summary.get("errors", 0) or (sdk_exit_code == 1 and not sdk_summary.get("failures"))):
        return
    skipped_modules = {_test_module(skip["test"]) for skip in sdk_summary["skips"]}
    passed_modules = (set(sdk_summary.get("passed_modules", ())) - skipped_modules
                      - set(sdk_summary.get("failed_modules", ())))
    passed_cases = set(sdk_summary.get("passed_cases", ()))
    for skip in summary["skips"]:
        module = _test_module(skip["test"])
        verified = module in passed_modules if skip.get("collection") else skip["test"] in passed_cases
        if ("xfail" not in skip.get("type", "").lower() and verified
                and sdk_skip_modules([skip])):
            skip["explained"] = True
            skip["resolved_by"] = "sdk-pytest"


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pytest_failure_diagnostics(log: Path):
    """Только имена исходников и строка таймаута, без вывода тел тестов и путей профиля."""
    last_module, timed_out, frames = None, False, []
    with log.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            module = re.match(r"^(tests[\\/][A-Za-z0-9_\\/.-]+\.py)(?:\s|::)", line)
            if module:
                safe = safe_nodeid(module.group(1) + "::test")
                if safe:
                    last_module = safe.split("::")[0]
            if re.search(r"Timeout \([0-9:]+\)!", line):
                timed_out = True
            frame = re.search(r'File "[^"\n]*[\\/]([A-Za-z0-9_.-]+\.py)", line (\d+) in ([\w<>]+)', line)
            if timed_out and frame and len(frames) < 20:
                frames.append({"file": frame.group(1), "line": int(frame.group(2)), "function": frame.group(3)})
    return {"last_module": last_module, "timeout": timed_out, "frames": frames}


def run_step(name, command, env, output, timeout):
    log = output / (name + ".log")
    progress = output / (name + "-progress.txt")
    if name in ("pytest", "sdk-pytest"):
        env = dict(env, SCB_PYTEST_PROGRESS=str(progress))
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as stream:
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                    timeout=timeout, check=False)
            code = result.returncode
        except subprocess.TimeoutExpired:
            stream.write("\nПревышено время выполнения.\n")
            code = 124
        except OSError as exc:
            stream.write("\nНе удалось запустить процесс: " + type(exc).__name__ + "\n")
            code = 125
    print(f"{name}: код {code}, журнал {log}", flush=True)
    step = {"name": name, "exit_code": code, "seconds": round(time.monotonic() - started, 2),
            "log": log.name}
    if code and name in ("pytest", "sdk-pytest"):
        step["diagnostics"] = pytest_failure_diagnostics(log)
        if progress.exists():
            step["diagnostics"]["last_test"] = safe_nodeid(progress.read_text(encoding="utf-8"))
        print("Диагностика pytest: " + json.dumps(step["diagnostics"], ensure_ascii=True), flush=True)
    return step


def main(argv=None):
    parser = argparse.ArgumentParser(description="Полный прогон без рабочих данных и внешних API")
    parser.add_argument("--output", type=Path, help="Новая папка отчёта, вне репозитория или в var")
    parser.add_argument("--pythonpath", type=Path, action="append", default=[], help="Локальная папка зависимостей")
    parser.add_argument("--sdk-python", type=Path, required=True, help="Python с отдельным окружением Playerok SDK")
    parser.add_argument("--sdk-pythonpath", type=Path, action="append", default=[], help="Локальные зависимости SDK")
    parser.add_argument("--browser-cache", type=Path, help="Локальный кеш браузеров Playwright")
    parser.add_argument("--windows-installer", type=Path, help="Проверяемый Windows x64 установщик")
    parser.add_argument("--previous-installer", type=Path, help="Предыдущий установщик для проверки отката версии")
    parser.add_argument("--expected-exe-sha256", help="Ожидаемый SHA256 установленного EXE")
    parser.add_argument("--expected-installer-sha256", help="Ожидаемый SHA256 установщика")
    parser.add_argument("--expected-previous-installer-sha256", help="Ожидаемый SHA256 предыдущего установщика")
    parser.add_argument("--python-only", action="store_true", help="Только Python и PowerShell, итог неполный")
    parser.add_argument("--strict-skips", action="store_true", help="Считать ошибкой любой пропуск")
    parser.add_argument("--timeout", type=int, default=3600, help="Лимит секунд на шаг")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout должен быть положительным")
    for digest in (args.expected_exe_sha256, args.expected_installer_sha256, args.expected_previous_installer_sha256):
        if digest and not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
            parser.error("SHA256 должен содержать 64 шестнадцатеричных символа")
    if args.python_only and any((args.windows_installer, args.previous_installer,
                                 args.expected_exe_sha256, args.expected_installer_sha256,
                                 args.expected_previous_installer_sha256)):
        parser.error("--python-only нельзя совмещать с параметрами установщика")
    if not args.windows_installer and any((args.previous_installer, args.expected_exe_sha256,
                                           args.expected_installer_sha256, args.expected_previous_installer_sha256)):
        parser.error("Для параметров Windows нужен --windows-installer")
    if args.windows_installer and not all((args.expected_exe_sha256, args.expected_installer_sha256)):
        parser.error("Для установщика нужны оба ожидаемых SHA256")
    if bool(args.previous_installer) != bool(args.expected_previous_installer_sha256):
        parser.error("--previous-installer и --expected-previous-installer-sha256 нужны вместе")
    if args.windows_installer and os.name != "nt":
        parser.error("Установщик проверяется только на Windows")
    distinct_previous = False
    if args.windows_installer:
        try:
            installer_hash = file_sha256(args.windows_installer)
            if installer_hash.lower() != args.expected_installer_sha256.lower():
                parser.error("SHA256 установщика не совпал")
            if args.previous_installer:
                previous_hash = file_sha256(args.previous_installer)
                if previous_hash.lower() != args.expected_previous_installer_sha256.lower():
                    parser.error("SHA256 предыдущего установщика не совпал")
                distinct_previous = previous_hash.lower() != installer_hash.lower()
        except OSError:
            parser.error("Не удалось прочитать установщик")
    output = (args.output or ROOT / "var" / "full-test-reports" / uuid.uuid4().hex).resolve()
    output.mkdir(parents=True, exist_ok=False)
    paths = [p.resolve(strict=True) for p in args.pythonpath]
    cache = args.browser_cache.resolve(strict=True) if args.browser_cache else None
    steps = []
    with tempfile.TemporaryDirectory(prefix="scb-full-test-") as temporary:
        base = Path(temporary).resolve()
        env = isolated_environment(base, paths, cache)
        # Проверяем зависимости в дочернем окружении, включая обязательные браузерные и API-контракты.
        preflight = (VAULT_PREFLIGHT + "\nimport importlib.util as u\n"
                     "names=['pytest','playwright','httpx','wasmtime','azure.keyvault.secrets']\n"
                     "missing=[n for n in names if u.find_spec(n) is None]\n"
                     "print('Недоступные зависимости:', missing)\nraise SystemExit(bool(missing))")
        steps.append(run_step("preflight", [sys.executable, "-c", preflight], env, output, args.timeout))
        sdk_python = str(args.sdk_python.resolve(strict=True))
        sdk_paths = [p.resolve(strict=True) for p in args.sdk_pythonpath]
        sdk_env = isolated_environment(base, sdk_paths, cache)
        sdk_check = (VAULT_PREFLIGHT + "\nimport importlib.util as u\n"
                     "missing=[n for n in ['pytest','PyPlayerokAPI','PlayerokAPI'] if u.find_spec(n) is None]\n"
                     "print('Недоступные зависимости SDK:', missing)\nraise SystemExit(bool(missing))")
        steps.append(run_step("sdk-preflight", [sdk_python, "-c", sdk_check], sdk_env, output, args.timeout))
        if any(step["exit_code"] for step in steps):
            report = {"status": "failed", "steps": steps, "reason": "Предварительная проверка не пройдена",
                      "windows_installed_checked": False}
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Предварительная проверка не пройдена. Отчёт {output / 'report.json'}", flush=True)
            return 1
        checks = ("verify_no_tracked_secrets.py", "verify_no_tracked_runtime_files.py", "verify_line_endings.py",
                  "verify_telegram_handlers.py", "verify_cloud_codex_workflow.py")
        for check in checks:
            check_env = dict(env, CARDBOT_SMOKE_ADMIN_ID="1") if check == "verify_telegram_handlers.py" else env
            steps.append(run_step(Path(check).stem, [sys.executable, str(ROOT / "scripts" / check)],
                                  check_env, output, args.timeout))
        xml = output / "pytest.xml"
        steps.append(run_step("pytest", [sys.executable, "-m", "pytest", "-p", "scripts.full_test_progress", "-ra", "--junitxml=" + str(xml),
                                         "--basetemp=" + str(base / "pytest"),
                                         "-o", "faulthandler_timeout=120", "-o", "faulthandler_exit_on_timeout=true"],
                              env, output, args.timeout))
        summary = junit_summary(xml)
        # Второй полный прогон проверяет совместимость всего проекта с зависимостями SDK.
        sdk_xml = output / "sdk-pytest.xml"
        steps.append(run_step("sdk-pytest", [sdk_python, "-m", "pytest", "-p", "scripts.full_test_progress", "-ra", "--junitxml=" + str(sdk_xml),
                                              "--basetemp=" + str(base / "sdk-pytest"),
                                              "-o", "faulthandler_timeout=120", "-o", "faulthandler_exit_on_timeout=true"],
                              sdk_env, output, args.timeout))
        sdk_summary = junit_summary(sdk_xml)
        resolve_sdk_skips(summary, sdk_summary, steps[-1]["exit_code"])
        for result in (summary, sdk_summary):
            result["passed"] = len(result.pop("passed_cases", ()))
            result.pop("passed_modules", None)
            result.pop("failed_modules", None)
        if os.name == "nt":
            shell = shutil.which("pwsh") or shutil.which("powershell.exe")
            if shell:
                for script in sorted((ROOT / "tests").glob("test_*.ps1")):
                    steps.append(run_step(script.stem, [shell, "-NoProfile", "-NonInteractive", "-File", str(script)],
                                          env, output, args.timeout))
            else:
                steps.append({"name": "powershell", "exit_code": 125, "reason": "PowerShell недоступен"})
        else:
            steps.append({"name": "powershell", "exit_code": 0, "skipped": "Тесты Windows требуют Windows"})
        windows_complete = os.name == "nt" and bool(args.windows_installer) and not args.python_only
        windows_checked = False
        if windows_complete:
            shell = shutil.which("pwsh") or shutil.which("powershell.exe")
            try:
                hashes_valid = (file_sha256(args.windows_installer).lower() == args.expected_installer_sha256.lower()
                                and (not args.previous_installer or file_sha256(args.previous_installer).lower()
                                     == args.expected_previous_installer_sha256.lower()))
            except OSError:
                hashes_valid = False
            if not hashes_valid:
                steps.append({"name": "windows-installed", "exit_code": 125,
                              "reason": "Установщик изменился или недоступен перед запуском"})
            elif not shell:
                steps.append({"name": "windows-installed", "exit_code": 125, "reason": "PowerShell недоступен"})
            else:
                command = [shell, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "scripts/full_windows_test.ps1"),
                           "-InstallerPath", str(args.windows_installer.resolve()), "-PythonPath", sys.executable,
                           "-ExpectedExeSha256", args.expected_exe_sha256,
                           "-ExpectedInstallerSha256", args.expected_installer_sha256,
                           "-ReportPath", str(output / "windows.json")]
                if args.previous_installer:
                    command.extend(["-PreviousInstallerPath", str(args.previous_installer.resolve())])
                steps.append(run_step("windows-installed", command, windows_installer_environment(env),
                                      output, args.timeout))
                windows_checked = steps[-1]["exit_code"] == 0
        guard = base / "network-denied.log"
        denied = guard.read_text(encoding="ascii").splitlines() if guard.exists() else []
        unexpected = [skip for skip in summary["skips"] if not skip["explained"]]
        sdk_unexpected = [s for s in (sdk_summary or {}).get("skips", []) if not s["explained"]]
        all_skips = summary["skips"] + sdk_summary["skips"]
        failed = (any(step["exit_code"] for step in steps) or "error" in summary or "error" in sdk_summary
                  or not summary.get("total") or not sdk_summary.get("total") or bool(denied)
                  or bool(unexpected) or bool(sdk_unexpected) or (args.strict_skips and bool(all_skips)))
        incomplete = not windows_complete or not windows_checked or not distinct_previous
        report = {"status": "failed" if failed else "incomplete" if incomplete else "passed_with_skips" if all_skips else "passed",
                  "steps": steps, "pytest": summary, "network_denied": denied,
                  "sdk_pytest": sdk_summary, "unexpected_skips": unexpected + sdk_unexpected,
                  "windows_installed_checked": windows_checked,
                  "distinct_previous_installer": distinct_previous,
                  "limitations": (["Откат проверен на том же установщике, смена версии не подтверждена"]
                                  if windows_checked and not distinct_previous else [])}
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Итог: {report['status']}. Пропусков {len(summary['skips'])}, необъяснённых {len(unexpected)}, "
          f"запрещённых сетевых обращений {len(denied)}. Отчёт {output / 'report.json'}", flush=True)
    return 1 if failed else 2 if incomplete else 0


if __name__ == "__main__":
    # Windows может выбрать cp1252 для перенаправленного вывода в CI.
    # UTF-8 сохраняет русские сообщения и пути в журнале независимо от локали.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
