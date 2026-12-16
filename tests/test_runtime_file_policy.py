"""Runtime data paths must stay out of Git tracking and default staging."""
from __future__ import annotations

import ast
from pathlib import Path
import subprocess

from scripts.verify_no_tracked_runtime_files import is_forbidden


ROOT = Path(__file__).resolve().parents[1]


def test_runtime_file_denylist_covers_every_bot_data_path():
    source = (ROOT / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    runtime_names = set()
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id.endswith("_FILE") for target in node.targets):
            continue
        value = node.value
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "join":
            if len(value.args) >= 2 and isinstance(value.args[1], ast.Constant) and isinstance(value.args[1].value, str):
                runtime_names.add(value.args[1].value)

    missing = sorted(name for name in runtime_names if not is_forbidden(name))
    assert not missing


def test_runtime_data_names_are_ignored_by_git():
    names = (
        ".github_token.dpapi",
        "funpay_pending_inputs.json",
        "playerok_orders.pending-events.json",
        "funpay_orders.json.backup_20261129_120000_000001.json",
        "requirements.installed.txt",
        "auto_update_commit.txt",
        "inventory_cache.json",
        "steam_inventory_cooldown.json",
        "watchdog_restarts.json",
        "steam_account_selection.json",
        "products.json",
        "catalog_audit.jsonl",
        "stock_thresholds.json",
        "stock_alert_state.json",
        "financial_records.json",
        "financial_expenses.json",
        "inventory_valuations.json",
        "market_history.json",
        "plugins.json",
        "supplier_candidates.json",
        "purchase_candidates.json",
        "supplier_health.json",
        "supplier_health/provider-hash.json",
        ".bot_update_expected_sha.txt",
        "offline-runtime.scbkp",
        "trading_core.sqlite3",
        "trading_core.sqlite3-wal",
        "trading_core.sqlite3-shm",
        "plugin_manager.sqlite3",
        "plugin_manager.sqlite3-wal",
        "plugin_manager.sqlite3-shm",
    )
    for name in names:
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", name],
            cwd=ROOT,
            check=False,
        )
        assert result.returncode == 0, f"runtime path is not ignored: {name}"


def test_funpay_ledger_archives_are_forbidden_from_tracking():
    archive_name = "funpay_orders.json.backup_20261129_120000_000001.json"
    assert is_forbidden(archive_name)


def test_encrypted_runtime_backups_are_forbidden_from_tracking():
    assert is_forbidden("offline-runtime.scbkp")


def test_sqlite_trading_database_is_forbidden_from_tracking():
    assert is_forbidden("trading_core.sqlite3")
    assert is_forbidden("trading_core.sqlite3-wal")
    assert is_forbidden("trading_core.sqlite3-shm")
    assert is_forbidden("plugin_manager.sqlite3")
    assert is_forbidden("plugin_manager.sqlite3-wal")
    assert is_forbidden("plugin_manager.sqlite3-shm")
