"""Fail when local runtime state or credentials become tracked by Git."""

from __future__ import annotations

import subprocess
import sys


FORBIDDEN_NAMES = {
    ".asf_path.txt",
    ".github_token.dpapi",
    "asset_release_transactions.json",
    ".funpay_orders.json.initialized",
    ".vouchers.json.initialized",
    ".steam-cart-bot.lock",
    "bot_heartbeat.json",
    ".bot_update_recovery_required",
    "funpay_config.json",
    "funpay_orders.json",
    "funpay_pending_inputs.json",
    "playerok_orders.json",
    "playerok_orders.pending-events.json",
    "trading_core.sqlite3",
    "plugin_manager.sqlite3",
    "steam_inventory_cooldown.json",
    "watchdog_restarts.json",
    "steam_accounts.json",
    "steam_account_selection.json",
    "steam_buyer_tradeoffers.html",
    "steam_session.json",
    "steam_product_map.json",
    "steam_set_rules.json",
    "buyer_faq.json",
    "listing_snapshots.json",
    "vouchers.json",
    "inventory_cache.json",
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
    "requirements.installed.txt",
    "auto_update_commit.txt",
    ".bot_update_commit.txt",
    ".bot_update_expected_sha.txt",
}
FORBIDDEN_PREFIXES = (
    "inventory_cache_",
    "funpay_orders.json.backup_",
    "trading_core.sqlite3-",
    "plugin_manager.sqlite3-",
)
FORBIDDEN_PARTS = ("steam_sessions/", "supplier_health/")


def tracked_files() -> list[str]:
    completed = subprocess.run(
        ["git", "ls-files", "-z"], check=True, capture_output=True
    )
    return [item for item in completed.stdout.decode().split("\0") if item]


def is_forbidden(path: str) -> bool:
    normalized = path.replace("\\", "/")
    name = normalized.rsplit("/", 1)[-1]
    return (
        name in FORBIDDEN_NAMES
        or name.startswith(FORBIDDEN_PREFIXES)
        or any(part in normalized for part in FORBIDDEN_PARTS)
        or name.endswith((".log", ".cookie", ".cookies", ".session", ".scbkp"))
    )


def main() -> int:
    violations = [path for path in tracked_files() if is_forbidden(path)]
    if violations:
        print({"ok": False, "tracked_runtime_files": violations})
        return 1
    print({"ok": True, "tracked_runtime_files": []})
    return 0


if __name__ == "__main__":
    sys.exit(main())
