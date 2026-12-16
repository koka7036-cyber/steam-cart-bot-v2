"""Fail-closed validation of critical Telegram command registration."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

REQUIRED_COMMANDS = frozenset({
    "help", "shop", "catalog", "stock_status", "catalog_add", "catalog_update", "catalog_remove",
    "pricing_preview", "pricing_dry_run", "stock_thresholds", "stock_threshold_set", "stock_threshold_remove",
    "replenishment_preview", "demand_preview", "financial_preview", "market_preview",
    "suppliers", "supplier_catalog", "supplier_compare", "purchase_preview", "plugins", "plugin_plan", "plugin_plan_set",
    "plugin_plan_action", "plugin_plan_audit", "plugin_plan_preview",
    "automation_status", "automation_stop", "watchdog_status", "status", "ai", "notify_test", "fp", "fp_status",
    "fporders", "asf_status", "catalog_wizard", "catalog_quantity_set", "catalog_audit", "catalog_price_set",
    "faq_preview", "fpreceiver", "catalog_funpay_bind", "catalog_funpay_preview",
})


def registered_commands(handlers: Iterable[Mapping[str, Any]]) -> frozenset[str]:
    commands: set[str] = set()
    for handler in handlers:
        filters = handler.get("filters", {}) if isinstance(handler, Mapping) else {}
        values = filters.get("commands", ()) if isinstance(filters, Mapping) else ()
        if isinstance(values, str):
            commands.add(values)
        elif isinstance(values, Iterable):
            commands.update(str(value) for value in values)
    return frozenset(commands)


def validate_required_handlers(handlers: Iterable[Mapping[str, Any]]) -> frozenset[str]:
    found = registered_commands(handlers)
    missing = sorted(REQUIRED_COMMANDS - found)
    if missing:
        raise RuntimeError("Не зарегистрированы критические Telegram-команды: " + ", ".join(missing))
    return found
