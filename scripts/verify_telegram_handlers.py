"""One-shot local smoke check for read-only Telegram admin handlers.

It imports the bot module without polling, replaces Telegram send_message with
an in-memory collector, invokes safe handlers, and reports only status metadata.
No Telegram, FunPay, Steam, Playerok, or purchase operation is performed.
"""
from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402
from product_model import Product  # noqa: E402


def _resolve_smoke_admin_id(explicit_value: str) -> int | None:
    value: object = explicit_value.strip()
    if not value:
        state = bot.load_json(bot.DB_FILE, {})
        value = state.get("admin_id") if isinstance(state, dict) else None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        admin_id = value
    elif isinstance(value, str) and value.isdecimal():
        admin_id = int(value)
    else:
        return None
    return admin_id if admin_id > 0 else None


def main() -> int:
    admin_id = _resolve_smoke_admin_id(os.getenv("CARDBOT_SMOKE_ADMIN_ID", ""))
    if admin_id is None:
        print(json.dumps({"ok": False, "error": "admin_id_missing"}, ensure_ascii=False))
        return 1

    outputs: list[str] = []
    original_send = bot.bot.send_message

    def capture(chat_id, text, *args, **kwargs):
        outputs.append(str(text))
        return SimpleNamespace(message_id=len(outputs))

    bot.bot.send_message = capture
    original_load_json = bot.load_json
    bot.load_json = lambda filename, default: (
        {"admin_id": admin_id, "vouchers": {}} if filename == bot.DB_FILE else original_load_json(filename, default)
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="",
        message_id=1,
    )
    checks = {
        "help": bot.admin_help_cmd,
        "shop": bot.storefront_cmd,
        "catalog": bot.catalog_cmd,
        "stock_status": bot.stock_status_cmd,
        "catalog_audit": bot.catalog_audit_cmd,
        "pricing_preview": bot.pricing_preview_cmd,
        "pricing_dry_run": bot.pricing_dry_run_cmd,
        "stock_thresholds": bot.stock_thresholds_cmd,
        "replenishment_preview": bot.replenishment_preview_cmd,
        "demand_preview": bot.demand_preview_cmd,
        "financial_preview": bot.financial_preview_cmd,
        "market_preview": bot.market_preview_cmd,
        "automation_status": bot.automation_status_cmd,
        "watchdog_status": bot.watchdog_status_cmd,
        "status": bot.status_cmd,
        "purchase_preview": bot.purchase_preview_cmd,
        "supplier_compare": bot.supplier_compare_cmd,
        "plugins": bot.plugins_cmd,
        "ai": bot.ai_consultant_cmd,
        "faq_preview": bot.faq_preview_cmd,
        "buyer_preview": bot.buyer_preview_cmd,
        "supplier_catalog": bot.supplier_catalog_cmd,
    }
    results: dict[str, bool] = {}
    original_load_catalog = bot.load_catalog
    original_supplier_settings = bot.настройки_из_окружения
    original_steam_cookie_check = bot._steam_session_cookie_is_valid
    try:
        # Keep this smoke check network-free even when supplier variables exist locally.
        bot.настройки_из_окружения = lambda: None
        bot._steam_session_cookie_is_valid = lambda _cookie: False
        for name, handler in checks.items():
            before = len(outputs)
            message.text = f"/{name}"
            handler(message)
            results[name] = len(outputs) > before and bool(outputs[-1].strip())
        before = len(outputs)
        bot.load_catalog = lambda _path: (
            Product("smoke-1", "test", "Smoke Test Product", "local", "source-1",
                    Decimal("1"), Decimal("2"), "RUB", 1, "manual", "low"),
        )
        message.text = "/shop smoke"
        bot.storefront_cmd(message)
        results["shop_with_product"] = (
            len(outputs) > before and "Smoke Test Product" in outputs[-1] and "2 RUB" in outputs[-1]
        )
        before = len(outputs)
        callback = SimpleNamespace(
            id="smoke-callback",
            data="shop:smoke-1",
            message=SimpleNamespace(chat=SimpleNamespace(id=admin_id, type="private")),
        )
        original_answer = bot.bot.answer_callback_query
        bot.bot.answer_callback_query = lambda *args, **kwargs: None
        try:
            bot.storefront_product_callback(callback)
        finally:
            bot.bot.answer_callback_query = original_answer
        results["shop_product_detail"] = (
            len(outputs) > before and "Карточка товара" in outputs[-1] and "2 RUB" in outputs[-1]
        )
    finally:
        bot.bot.send_message = original_send
        bot.load_catalog = original_load_catalog
        bot.load_json = original_load_json
        bot.настройки_из_окружения = original_supplier_settings
        bot._steam_session_cookie_is_valid = original_steam_cookie_check

    ok = all(results.values())
    print(json.dumps({"ok": ok, "handlers": results}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
