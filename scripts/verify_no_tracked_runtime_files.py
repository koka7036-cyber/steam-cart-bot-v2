"""Fail when local runtime state or credentials become tracked by Git."""

from __future__ import annotations

import subprocess
import sys


FORBIDDEN_NAMES = {
    ".asf_path.txt",
    "asset_release_transactions.json",
    "bot_heartbeat.json",
    "funpay_config.json",
    "funpay_orders.json",
    "steam_accounts.json",
    "steam_buyer_tradeoffers.html",
    "steam_session.json",
    "vouchers.json",
}
FORBIDDEN_PREFIXES = ("inventory_cache_",)
FORBIDDEN_PARTS = ("steam_sessions/",)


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
        or name.endswith((".log", ".cookie", ".cookies", ".session"))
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
