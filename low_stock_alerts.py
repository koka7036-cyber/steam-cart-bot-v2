"""Pure planning for deduplicated, read-only low stock notifications."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import html
import json
from pathlib import Path

from log_redaction import redact_text
from stock_thresholds import stock_thresholds_from_config

_MAX_ALERT_CHARS = 3500
_MAX_ALERT_ITEMS = 100
MAX_LOW_STOCK_ALERT_STATE_BYTES = 8 * 1024 * 1024


def load_low_stock_alert_state(path: str | Path) -> dict[str, object]:
    """Load bounded dedupe state; corruption never becomes an empty state."""
    try:
        with Path(path).open("rb") as stream:
            contents = stream.read(MAX_LOW_STOCK_ALERT_STATE_BYTES + 1)
    except FileNotFoundError:
        return {"version": 1, "active": {}}
    except OSError as exc:
        raise ValueError("low stock alert state is unavailable or corrupted") from exc
    if len(contents) > MAX_LOW_STOCK_ALERT_STATE_BYTES:
        raise ValueError("low stock alert state exceeds the supported size")

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    try:
        state = json.loads(
            contents.decode("utf-8"), object_pairs_hook=reject_duplicate_json_keys
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("low stock alert state is unavailable or corrupted") from exc
    _validate_state(state)
    return state


@dataclass(frozen=True)
class LowStockAlertPlan:
    state: dict[str, object]
    message: str | None
    notified_product_ids: tuple[str, ...]


def _validate_state(state: object) -> dict[str, int]:
    if (
        not isinstance(state, dict)
        or isinstance(state.get("version"), bool)
        or state.get("version") != 1
    ):
        raise ValueError("low stock alert state is invalid")
    active = state.get("active")
    if not isinstance(active, dict):
        raise ValueError("low stock alert state is invalid")
    result: dict[str, int] = {}
    for product_id, minimum in active.items():
        if (
            not isinstance(product_id, str)
            or not product_id.strip()
            or product_id != product_id.strip()
            or not isinstance(minimum, int)
            or isinstance(minimum, bool)
            or minimum < 0
        ):
            raise ValueError("low stock alert state is invalid")
        result[product_id] = minimum
    return result


def plan_low_stock_alerts(
    products: Sequence[object],
    config: Mapping[str, object],
    state: object,
) -> LowStockAlertPlan:
    """Plan one bounded notification batch and the state to persist before send."""
    active = _validate_state(state)
    current: dict[str, tuple[int, str]] = {}
    for product in products:
        product_id = getattr(product, "product_id", None)
        quantity = getattr(product, "quantity", None)
        name = getattr(product, "name", None)
        if (
            not isinstance(product_id, str)
            or not product_id.strip()
            or product_id != product_id.strip()
            or not isinstance(name, str)
            or not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or quantity < 0
        ):
            raise ValueError("product stock record is invalid")
        if product_id in current:
            raise ValueError("product catalog contains duplicate IDs")
        thresholds = stock_thresholds_from_config(config, product_id)
        if thresholds is not None and quantity <= thresholds.minimum_quantity:
            current[product_id] = (thresholds.minimum_quantity, name)

    pending = [
        (product_id, minimum, name)
        for product_id, (minimum, name) in current.items()
        if active.get(product_id) != minimum
    ]
    lines = ["⚠️ <b>Низкий локальный остаток</b>"]
    notified: list[str] = []
    for product_id, minimum, name in pending[:_MAX_ALERT_ITEMS]:
        safe_name = html.escape(redact_text(name)[:100])
        safe_id = html.escape(redact_text(product_id)[:100])
        line = f"• <b>{safe_name}</b> <code>{safe_id}</code>: минимум {minimum}"
        candidate = "\n".join((*lines, line))
        if len(candidate) > _MAX_ALERT_CHARS - 150:
            break
        lines.append(line)
        notified.append(product_id)
    if notified:
        remaining = len(pending) - len(notified)
        if remaining:
            lines.append(f"… ещё {remaining} товаров будут включены в следующие уведомления.")
        lines.append("ℹ️ Остаток взят из локального каталога; внешний склад не подтверждён. Пополнение не выполнялось.")
        message = "\n".join(lines)
    else:
        message = None

    notified_set = set(notified)
    next_active = {
        product_id: minimum
        for product_id, (minimum, _name) in current.items()
        if active.get(product_id) == minimum or product_id in notified_set
    }
    next_state: dict[str, object] = {"version": 1, "active": next_active}
    if len(json.dumps(next_state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_LOW_STOCK_ALERT_STATE_BYTES:
        raise ValueError("low stock alert state exceeds the supported size")
    return LowStockAlertPlan(
        state=next_state,
        message=message,
        notified_product_ids=tuple(notified),
    )
