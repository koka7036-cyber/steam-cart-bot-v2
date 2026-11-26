"""Pure supervisor policy for 24/7 operation; performs no process control."""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum

class SupervisorAction(StrEnum):
    CONTINUE = "continue"
    RESTART = "restart"
    STOP = "stop"

@dataclass(frozen=True)
class HealthSnapshot:
    process_alive: bool
    heartbeat_age_seconds: float | None
    storage_ok: bool
    external_checks_ok: bool

@dataclass(frozen=True)
class SupervisorDecision:
    action: SupervisorAction
    reason: str

def decide_supervisor_action(snapshot: HealthSnapshot, *, heartbeat_timeout_seconds: float = 120.0, restart_attempts: int = 0, max_restart_attempts: int = 3) -> SupervisorDecision:
    if not isinstance(snapshot, HealthSnapshot): raise ValueError("snapshot is required")
    if heartbeat_timeout_seconds <= 0 or restart_attempts < 0 or max_restart_attempts < 0: raise ValueError("invalid supervisor limits")
    if not snapshot.storage_ok: return SupervisorDecision(SupervisorAction.STOP, "storage_unhealthy")
    if not snapshot.external_checks_ok: return SupervisorDecision(SupervisorAction.STOP, "external_checks_failed")
    if not snapshot.process_alive: return SupervisorDecision(SupervisorAction.RESTART if restart_attempts < max_restart_attempts else SupervisorAction.STOP, "process_dead" if restart_attempts < max_restart_attempts else "restart_limit")
    if snapshot.heartbeat_age_seconds is None or snapshot.heartbeat_age_seconds < 0: return SupervisorDecision(SupervisorAction.STOP, "heartbeat_missing")
    if snapshot.heartbeat_age_seconds > heartbeat_timeout_seconds: return SupervisorDecision(SupervisorAction.RESTART if restart_attempts < max_restart_attempts else SupervisorAction.STOP, "heartbeat_timeout" if restart_attempts < max_restart_attempts else "restart_limit")
    return SupervisorDecision(SupervisorAction.CONTINUE, "healthy")
