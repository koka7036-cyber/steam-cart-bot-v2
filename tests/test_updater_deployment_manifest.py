import ast
from pathlib import Path
from pathlib import PurePosixPath
import re


ROOT = Path(__file__).resolve().parents[1]


def _local_module_path(module: str) -> Path | None:
    candidate = ROOT.joinpath(*module.split("."))
    source = candidate.with_suffix(".py")
    if source.is_file():
        return source
    package = candidate / "__init__.py"
    return package if package.is_file() else None


def _referenced_modules(tree: ast.AST) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.append(node.module)
            modules.extend(
                candidate
                for alias in node.names
                if _local_module_path(candidate := f"{node.module}.{alias.name}") is not None
            )
        elif isinstance(node, ast.Call):
            is_dynamic_import = (
                isinstance(node.func, ast.Name) and node.func.id == "__import__"
            ) or (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "importlib"
            )
            if (
                is_dynamic_import
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and not node.args[0].value.startswith(".")
            ):
                modules.append(node.args[0].value)
    return modules


def _application_import_closure(*entrypoints: str) -> set[str]:
    pending = list(entrypoints)
    visited: set[Path] = set()
    while pending:
        module = pending.pop()
        source = _local_module_path(module)
        if source is None or source in visited:
            continue
        visited.add(source)
        tree = ast.parse(source.read_text(encoding="utf-8-sig"))
        pending.extend(_referenced_modules(tree))

        parent = source.parent
        while parent != ROOT:
            package_init = parent / "__init__.py"
            if package_init.is_file():
                visited.add(package_init)
            parent = parent.parent

    return {path.relative_to(ROOT).as_posix() for path in visited}


def test_manifest_import_scanner_finds_literal_dynamic_imports():
    tree = ast.parse(
        "import importlib\n"
        "__import__('local_helper')\n"
        "importlib.import_module('local_package.worker')\n"
        "from services import steam_offer_service\n"
    )
    references = _referenced_modules(tree)

    assert "local_helper" in references
    assert "local_package.worker" in references
    assert "services.steam_offer_service" in references


def test_updater_deploys_the_full_local_import_closure_of_bot():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest, "Updater must keep an explicit application deployment manifest."
    application_files = set(re.findall(r"'([^']+)'", manifest.group(1)))
    missing = _application_import_closure("bot", "watchdog_runner", "services.checked_delivery") - application_files
    assert not missing, f"Updater omits bot/watchdog import dependencies: {sorted(missing)}"
    assert "$RequiredDeploymentFiles = @($ApplicationFiles + @(" in source


def test_updater_deploys_steam_profile_delivery_dependencies():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    application_files = set(re.findall(r"'([^']+)'", manifest.group(1)))
    missing = _application_import_closure("services.steam_profile_delivery") - application_files
    assert not missing, f"Updater omits Steam profile delivery dependencies: {sorted(missing)}"


def test_updater_manifest_excludes_runtime_state_and_credentials():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    bot_source = (ROOT / "bot.py").read_text(encoding="utf-8-sig")
    application_manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    manifest = re.search(r"\$DeploymentFiles\s*=\s*@\(\$ApplicationFiles\s*\+\s*@\((.*?)\)\)", source, re.S)
    assert application_manifest and manifest
    deployment_files = set(re.findall(r"'([^']+)'", application_manifest.group(1)))
    deployment_files.update(re.findall(r"'([^']+)'", manifest.group(1)))
    forbidden = {
        "vouchers.json", "inventory_cache.json", "steam_session.json",
        "steam_accounts.json", "funpay_config.json", "funpay_orders.json",
        "playerok_orders.json", "playerok_orders.pending-events.json", "bot_heartbeat.json", "watchdog_restarts.json",
        "products.json", "catalog_audit.jsonl", "stock_thresholds.json",
        "financial_records.json", "supplier_candidates.json", "purchase_candidates.json",
    }
    runtime_data_files = set(re.findall(
        r"os\.path\.join\(DATA_DIR,\s*['\"]([^'\"]+)['\"]\)", bot_source
    ))
    assert runtime_data_files, "Expected to find bot runtime files under DATA_DIR."
    forbidden.update(runtime_data_files)
    assert deployment_files.isdisjoint(forbidden)


def test_updater_manifest_paths_are_unique_relative_and_present():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(
        r"\$DeploymentFiles\s*=\s*@\(\$ApplicationFiles\s*\+\s*@\((.*?)\)\)",
        source,
        re.S,
    )
    assert manifest, "Updater must keep an explicit deployment file set."
    application_manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert application_manifest
    paths = re.findall(r"'([^']+)'", application_manifest.group(1))
    paths.extend(re.findall(r"'([^']+)'", manifest.group(1)))
    normalized = [PurePosixPath(path) for path in paths]

    assert len({path.as_posix().casefold() for path in normalized}) == len(normalized)
    for path, relative in zip(paths, normalized):
        assert not relative.is_absolute() and ".." not in relative.parts, path
        assert (ROOT / Path(*relative.parts)).is_file(), f"Updater manifest file is missing: {path}"


def test_updater_creates_parent_directories_for_nested_application_files():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    assert "$targetParent = Split-Path -Parent $target" in source
    assert "New-Item -ItemType Directory -Path $targetParent -Force" in source


def test_updater_deploys_the_scheduled_watchdog_runner():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    assert "watchdog_runner.py" in re.findall(r"'([^']+)'", manifest.group(1))
    autostart = (ROOT / "install_autostart.ps1").read_text(encoding="utf-8-sig")
    assert "watchdog_runner.py" in autostart
    assert "$DeploymentFiles = @($ApplicationFiles + @(" in source
    assert re.search(r"\$available\s*=\s*@\(\$DeploymentFiles\s*\|\s*Where-Object", source)
    assert re.search(r"Backup-CardBotFiles\s+-InstallRoot \$Root\s+-BackupRoot \$Backup\s+-Paths \$available", source)
    assert re.search(r"Restore-CardBotFiles\s+-InstallRoot \$Root\s+-BackupRoot \$Backup\s+-Paths \$available", source)


def test_updater_deploys_manual_runtime_backup_tool():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    assert "runtime_backup.py" in re.findall(r"'([^']+)'", manifest.group(1))


def test_updater_deploys_supplier_purchase_contract_journal_and_http_client():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    assert "supplier_purchase.py" in re.findall(r"'([^']+)'", manifest.group(1))
    assert "supplier_purchase_journal.py" in re.findall(r"'([^']+)'", manifest.group(1))
    assert "supplier_littlefox_http.py" in re.findall(r"'([^']+)'", manifest.group(1))


def test_updater_deploys_and_requires_runtime_backup_runbook():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    deployment = re.search(
        r"\$DeploymentFiles\s*=\s*@\(\$ApplicationFiles\s*\+\s*@\((.*?)\)\)",
        source,
        re.S,
    )
    required = re.search(
        r"\$RequiredDeploymentFiles\s*=\s*@\(\$ApplicationFiles\s*\+\s*@\((.*?)\)\)",
        source,
        re.S,
    )

    assert deployment and "docs/RUNTIME_BACKUP_RESTORE.md" in deployment.group(1)
    assert required and "docs/RUNTIME_BACKUP_RESTORE.md" in required.group(1)


def test_updater_deploys_local_web_dashboard_module():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    assert "web_dashboard.py" in re.findall(r"'([^']+)'", manifest.group(1))


def test_updater_deploys_steam_trade_adapter():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    assert "services/steam_trade_adapter.py" in re.findall(r"'([^']+)'", manifest.group(1))


def test_runtime_backup_dependency_is_installed_and_documented_for_existing_windows_setup():
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    requirements_lock = (ROOT / "requirements-lock.txt").read_text(encoding="utf-8")
    setup = (ROOT / "setup_windows.ps1").read_text(encoding="utf-8-sig")
    updater = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    runbook = (ROOT / "docs/RUNTIME_BACKUP_RESTORE.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "cryptography>=41.0" in requirements
    assert "cryptography==50.0.2" in requirements_lock
    assert "pip install -r" in setup
    assert "pip install" not in updater.lower()
    assert 'py -3 -m pip install "cryptography>=41.0"' in runbook
    assert "ручную зашифрованную процедуру" in readme


def test_windows_setup_uses_pinned_runtime_lock_and_updater_deploys_it():
    setup = (ROOT / "setup_windows.ps1").read_text(encoding="utf-8-sig")
    updater = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    runtime_lock_path = ROOT / "requirements-runtime-lock.txt"

    assert runtime_lock_path.is_file()
    runtime_lock = runtime_lock_path.read_text(encoding="utf-8")
    requirements_lock = (ROOT / "requirements-lock.txt").read_text(encoding="utf-8")
    assert "py -3 -m pip install -r (Join-Path $PSScriptRoot 'requirements-runtime-lock.txt')" in setup
    assert "requirements-runtime-lock.txt" in updater
    assert "requests==2.34.2" in runtime_lock
    assert "rsa==4.9.1" in runtime_lock
    runtime_telegram_pin = re.search(r"(?im)^pyTelegramBotAPI==([^\s#]+)\s*$", runtime_lock)
    project_telegram_pin = re.search(r"(?im)^pyTelegramBotAPI==([^\s#]+)\s*$", requirements_lock)
    assert runtime_telegram_pin is not None
    assert project_telegram_pin is not None
    assert runtime_telegram_pin.group(1) == project_telegram_pin.group(1)
    assert "cryptography==50.0.2" in runtime_lock
    assert "pytest" not in runtime_lock
    assert "coverage" not in runtime_lock


def test_funpay_connection_guide_uses_runtime_data_directory_variable():
    guide = (ROOT / "docs/CONNECT_FUNPAY_RU.md").read_text(encoding="utf-8")
    runtime = (ROOT / "bot.py").read_text(encoding="utf-8")

    assert "CARDBOT_DATA_DIR" in runtime
    assert "CARDBOT_DATA_DIR" in guide
    assert "CARD_BOT_DATA_DIR" not in guide


def test_updater_deploys_azure_supplier_source_without_installing_optional_lock():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    application = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    deployment = re.search(
        r"\$DeploymentFiles\s*=\s*@\(\$ApplicationFiles\s*\+\s*@\((.*?)\)\)",
        source,
        re.S,
    )
    assert application and deployment
    assert "services/supplier_azure_key_vault.py" in re.findall(r"'([^']+)'", application.group(1))
    assert "requirements-supplier-azure-lock.txt" not in re.findall(r"'([^']+)'", deployment.group(1))
    assert "requirements-supplier-azure-lock.txt" in source


def test_ci_audits_locked_optional_azure_supplier_dependencies():
    workflow = (ROOT / ".github/workflows/python-checks.yml").read_text(encoding="utf-8")

    assert "requirements-supplier-azure-lock.txt" in workflow
    assert "pip_audit -r requirements-supplier-azure-lock.txt" in workflow


def test_manifest_includes_asf_dashboard_profiles_module():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    assert "services/asf_dashboard_profiles.py" in re.findall(
        r"'([^']+)'", manifest.group(1),
    )


def test_updater_deploys_asf_installation_diagnostics_dependencies():
    source = (ROOT / "update_bot.ps1").read_text(encoding="utf-8-sig")
    manifest = re.search(r"\$ApplicationFiles\s*=\s*@\((.*?)\)", source, re.S)
    assert manifest
    application_files = set(re.findall(r"'([^']+)'", manifest.group(1)))
    missing = _application_import_closure("services.asf_installations") - application_files
    assert not missing, f"Updater omits ASF diagnostics dependencies: {sorted(missing)}"
