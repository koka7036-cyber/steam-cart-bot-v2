"""Read-only status panel aggregation; it performs no health probes itself."""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum

class ComponentState(StrEnum):
    OK = "ok"
    WARN = "warn"
    ERROR = "error"
    UNKNOWN = "unknown"

REQUIRED_COMPONENTS = ("funpay", "steam", "telegram", "database", "stock", "orders", "errors")

@dataclass(frozen=True)
class ComponentStatus:
    state: ComponentState
    summary: str

@dataclass(frozen=True)
class StatusPanel:
    components: dict[str, ComponentStatus]
    overall: ComponentState

def build_status_panel(components: dict[str, ComponentStatus]) -> StatusPanel:
    if not isinstance(components, dict): raise ValueError("components must be a dict")
    panel: dict[str, ComponentStatus] = {}
    for name in REQUIRED_COMPONENTS:
        item = components.get(name)
        if item is None:
            item = ComponentStatus(ComponentState.UNKNOWN, "not_checked")
        if not isinstance(item, ComponentStatus): raise ValueError(f"invalid component {name}")
        if not isinstance(item.summary, str) or not item.summary.strip() or len(item.summary) > 240:
            raise ValueError(f"invalid summary for {name}")
        panel[name] = item
    extra = set(components) - set(REQUIRED_COMPONENTS)
    if extra: raise ValueError("unexpected component")
    if any(v.state is ComponentState.ERROR for v in panel.values()): overall = ComponentState.ERROR
    elif any(v.state in {ComponentState.WARN, ComponentState.UNKNOWN} for v in panel.values()): overall = ComponentState.WARN
    else: overall = ComponentState.OK
    return StatusPanel(panel, overall)
