"""One-shot local smoke check for read-only Telegram admin handlers.

It imports the bot module without polling, replaces Telegram send_message with
an in-memory collector, invokes safe handlers, and reports only status metadata.
No Telegram, FunPay, Steam, Playerok, or purchase operation is performed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402


def main() -> int:
    try:
        admin_id = json.loads((ROOT / "vouchers.json").read_text(encoding="utf-8")).get("admin_id")
    except (OSError, json.JSONDecodeError):
        print(json.dumps({"ok": False, "error": "admin_id_unavailable"}, ensure_ascii=False))
        return 1
    if not admin_id:
        print(json.dumps({"ok": False, "error": "admin_id_missing"}, ensure_ascii=False))
        return 1

    outputs: list[str] = []
    original_send = bot.bot.send_message

    def capture(chat_id, text, *args, **kwargs):
        outputs.append(str(text))
        return SimpleNamespace(message_id=len(outputs))

    bot.bot.send_message = capture
    message = SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="",
        message_id=1,
    )
    checks = {
        "help": bot.admin_help_cmd,
        "catalog": bot.catalog_cmd,
        "automation_status": bot.automation_status_cmd,
        "watchdog_status": bot.watchdog_status_cmd,
        "purchase_preview": bot.purchase_preview_cmd,
    }
    results: dict[str, bool] = {}
    try:
        for name, handler in checks.items():
            before = len(outputs)
            message.text = f"/{name}"
            handler(message)
            results[name] = len(outputs) > before and bool(outputs[-1].strip())
    finally:
        bot.bot.send_message = original_send

    ok = all(results.values())
    print(json.dumps({"ok": ok, "handlers": results}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
