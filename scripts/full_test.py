"""Полный изолированный прогон. Запуск — python scripts/full_test.py --help."""
from __future__ import annotations

import argparse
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

ROOT = Path(__file__).resolve().parents[1]
GUARD = Path(__file__).resolve().parent / "full_test_guard"


def isolated_environment(base: Path, pythonpaths=(), browser_cache=None):
    # Не наследуем токены, настройки магазина, proxy и пользовательские профили.
    keep = ("PATH", "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "ProgramFiles",
            "ProgramFiles(x86)", "ProgramW6432", "NUMBER_OF_PROCESSORS")
    env = {key: os.environ[key] for key in keep if key in os.environ}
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
    return env


def skip_is_explained(case: str, reason: str, platform: str = sys.platform) -> bool:
    """Только известные ограничения среды. Новые пропуски требуют разбора."""
    if "test_asf_lifecycle_integration" in case:
        return True  # требуется явно разрешённый официальный ASF
    if "test_runtime_backup_cross_profile" in case or "test_runtime_backup_windows" in case:
        return True  # только отдельные Windows-runner в GitHub
    if "test_supplier_systemd_recovery_integration" in case:
        return True  # только отдельный Linux-контейнер с systemd
    if "test_asf_windows_host" in case and "Hosted runner" in reason:
        return True  # отдельный Windows-console shutdown неустойчив на hosted runner
    if platform == "win32" and re.search(r"POSIX|Unix datagram|только на Linux|только на POSIX|"
                                         r"Linux reader systemd|семантика файлов Linux", reason, re.I):
        return True
    if platform != "win32" and re.search(r"windows|win32|win64|powershell|commandlinetoargv|unc-маршрут", reason, re.I):
        return True
    if platform == "win32" and re.search(r"linux|posix|unix|systemd", reason, re.I):
        return True
    if re.search(r"не разрешил создать|не разрешил гонку со ссылкой|недоступно создание|"
                 r"создани[ея] (?:тестовой )?(?:символическ|ссылк|symlink)|"
                 r"(?:символьные|символические|ж[её]сткие) ссылки недоступны|"
                 r"(?:ж[её]сткие|символьные) ссылки недоступны|"
                 r"нет разрешения (?:на |создавать )|не поддерживает (?:ж[её]сткие|символические) ссылки|"
                 r"нет поддержки (?:ж[её]стких|символических) ссылок|"
                 r"symlink(?:s)? (?:are )?unavailable|symlink privilege|permission denied|"
                 r"hard links? (?:are )?not supported", reason, re.I):
        return True
    return False


def sdk_skip_modules(skips):
    """Модули, пропущенные именно из-за отсутствующего Playerok SDK."""
    modules = set()
    for skip in skips:
        if not re.search(r"(?:could not import|No module named).*?(?:PyPlayerokAPI|PlayerokAPI)|"
                         r"PyPlayerokAPI установлен только|Требуется дополнительный SDK Playerok", skip["reason"], re.I):
            continue
        module = re.search(r"(?:^|\.)(test_[A-Za-z0-9_]+)(?:\.|::|$)", skip["test"])
        if module:
            modules.add("tests/" + module.group(1) + ".py")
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
            reason = skip.get("message", "") or (skip.text or "").strip()
            skips.append({"test": identity, "reason": reason,
                          "explained": skip_is_explained(identity, reason),
                          "type": skip.get("type", "")})
    return {"total": len(cases), "failures": sum(len(c.findall("failure")) for c in cases),
            "errors": sum(len(c.findall("error")) for c in cases), "skips": skips}


def run_step(name, command, env, output, timeout):
    log = output / (name + ".log")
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
    return {"name": name, "exit_code": code, "seconds": round(time.monotonic() - started, 2),
            "log": log.name}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Полный прогон без рабочих данных и внешних API")
    parser.add_argument("--output", type=Path, help="Новая папка отчёта, вне репозитория или в var")
    parser.add_argument("--pythonpath", type=Path, action="append", default=[], help="Локальная папка зависимостей")
    parser.add_argument("--sdk-python", type=Path, required=True, help="Python с отдельным окружением Playerok SDK")
    parser.add_argument("--sdk-pythonpath", type=Path, action="append", default=[], help="Локальные зависимости SDK")
    parser.add_argument("--browser-cache", type=Path, help="Локальный кеш браузеров Playwright")
    parser.add_argument("--strict-skips", action="store_true", help="Считать ошибкой любой пропуск")
    parser.add_argument("--timeout", type=int, default=3600, help="Лимит секунд на шаг")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout должен быть положительным")
    output = (args.output or ROOT / "var" / "full-test-reports" / uuid.uuid4().hex).resolve()
    output.mkdir(parents=True, exist_ok=False)
    paths = [p.resolve(strict=True) for p in args.pythonpath]
    cache = args.browser_cache.resolve(strict=True) if args.browser_cache else None
    steps = []
    with tempfile.TemporaryDirectory(prefix="scb-full-test-") as temporary:
        base = Path(temporary)
        env = isolated_environment(base, paths, cache)
        # Проверяем зависимости в дочернем окружении, включая обязательные браузерные и API-контракты.
        preflight = ("import importlib.util as u, sys; "
                     "from sitecustomize import ACTIVE; "
                     "names=['pytest','playwright','httpx','wasmtime','azure.keyvault.secrets']; "
                     "missing=[n for n in names if u.find_spec(n) is None]; "
                     "print('Недоступные зависимости:', missing); sys.exit(bool(missing) or not ACTIVE)")
        steps.append(run_step("preflight", [sys.executable, "-c", preflight], env, output, args.timeout))
        sdk_python = str(args.sdk_python.resolve(strict=True))
        sdk_paths = [p.resolve(strict=True) for p in args.sdk_pythonpath]
        sdk_env = isolated_environment(base, sdk_paths, cache)
        sdk_check = ("import importlib.util as u, sys; from sitecustomize import ACTIVE; "
                     "missing=[n for n in ['pytest','PyPlayerokAPI','PlayerokAPI'] if u.find_spec(n) is None]; "
                     "print('Недоступные зависимости SDK:', missing); sys.exit(bool(missing) or not ACTIVE)")
        steps.append(run_step("sdk-preflight", [sdk_python, "-c", sdk_check], sdk_env, output, args.timeout))
        xml = output / "pytest.xml"
        steps.append(run_step("pytest", [sys.executable, "-m", "pytest", "-ra", "--junitxml=" + str(xml),
                                         "--basetemp=" + str(base / "pytest"),
                                         "-o", "faulthandler_timeout=120", "-o", "faulthandler_exit_on_timeout=true"],
                              env, output, args.timeout))
        summary = junit_summary(xml)
        # Второй полный прогон проверяет совместимость всего проекта с зависимостями SDK.
        sdk_xml = output / "sdk-pytest.xml"
        steps.append(run_step("sdk-pytest", [sdk_python, "-m", "pytest", "-ra", "--junitxml=" + str(sdk_xml),
                                              "--basetemp=" + str(base / "sdk-pytest"),
                                              "-o", "faulthandler_timeout=120", "-o", "faulthandler_exit_on_timeout=true"],
                              sdk_env, output, args.timeout))
        sdk_summary = junit_summary(sdk_xml)
        if (steps[-1]["exit_code"] == 0 and sdk_summary.get("total", 0) > 0
                and not any(sdk_skip_modules([s]) for s in sdk_summary["skips"])):
            for skip in summary["skips"]:
                if sdk_skip_modules([skip]):
                    skip["explained"] = True
                    skip["resolved_by"] = "sdk-pytest"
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
        guard = base / "network-denied.log"
        denied = guard.read_text(encoding="ascii").splitlines() if guard.exists() else []
        unexpected = [skip for skip in summary["skips"] if not skip["explained"]]
        sdk_unexpected = [s for s in (sdk_summary or {}).get("skips", []) if not s["explained"]]
        failed = (any(step["exit_code"] for step in steps) or "error" in summary or bool(denied)
                  or bool(unexpected) or bool(sdk_unexpected) or (sdk_summary is not None and "error" in sdk_summary)
                  or (args.strict_skips and bool(summary["skips"])))
        report = {"status": "failed" if failed else "passed_with_skips" if summary["skips"] or os.name != "nt" else "passed",
                  "steps": steps, "pytest": summary, "network_denied": denied,
                  "sdk_pytest": sdk_summary, "unexpected_skips": unexpected + sdk_unexpected}
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Итог: {report['status']}. Пропусков {len(summary['skips'])}, необъяснённых {len(unexpected)}, "
          f"запрещённых сетевых обращений {len(denied)}. Отчёт {output / 'report.json'}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
