"""Deterministic, non-operational explanation of verified system state."""
from __future__ import annotations
from status_panel import StatusPanel, ComponentState

def explain_status(panel: StatusPanel) -> str:
    if not isinstance(panel, StatusPanel): raise ValueError("panel is required")
    lines=[f"Общий статус: {panel.overall.value}."]
    for name, item in panel.components.items():
        lines.append(f"{name}: {item.state.value} — {item.summary}")
    if panel.overall is not ComponentState.OK:
        lines.append("Торговые и финансовые операции не следует выполнять до ручной проверки.")
    return "\n".join(lines)
