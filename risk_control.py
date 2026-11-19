"""Deterministic risk gate for critical trading actions.

This module evaluates whether an action may proceed. It does not execute
FunPay, Playerok, Steam, payment, or delivery operations.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RiskMode(StrEnum):
    READ_ONLY = "read_only"
    DRY_RUN = "dry_run"
    MANUAL_CONFIRMATION = "manual_confirmation"
    REAL = "real"


class RiskDecision(StrEnum):
    ALLOW = "allow"
    STOP = "stop"


@dataclass(frozen=True)
class RiskContext:
    """Facts required before a critical action may proceed."""

    mode: RiskMode
    authorized: bool
    state_known: bool
    conditions_ok: bool
    preview_ready: bool
    confirmed: bool = False


@dataclass(frozen=True)
class RiskResult:
    """Fail-closed result of a risk evaluation."""

    decision: RiskDecision
    reason: str


def evaluate_risk(context: RiskContext) -> RiskResult:
    """Return ALLOW only when every required safety gate is satisfied.

    Real execution is intentionally never authorized by this helper alone.
    It requires explicit manual confirmation and a real-mode context.
    """

    if not context.authorized:
        return RiskResult(RiskDecision.STOP, "authorization_required")

    if not context.state_known:
        return RiskResult(RiskDecision.STOP, "state_unknown")

    if not context.conditions_ok:
        return RiskResult(RiskDecision.STOP, "conditions_failed")

    if context.mode in (RiskMode.READ_ONLY, RiskMode.DRY_RUN):
        if not context.preview_ready:
            return RiskResult(RiskDecision.STOP, "preview_required")
        return RiskResult(RiskDecision.ALLOW, context.mode.value)

    if context.mode is RiskMode.MANUAL_CONFIRMATION:
        if not context.preview_ready:
            return RiskResult(RiskDecision.STOP, "preview_required")
        if not context.confirmed:
            return RiskResult(RiskDecision.STOP, "confirmation_required")
        return RiskResult(RiskDecision.ALLOW, "manual_confirmation")

    # Real execution is fail-closed unless the caller has explicitly supplied
    # a confirmation through the same deterministic gate.
    if not context.preview_ready:
        return RiskResult(RiskDecision.STOP, "preview_required")
    if not context.confirmed:
        return RiskResult(RiskDecision.STOP, "confirmation_required")

    return RiskResult(RiskDecision.STOP, "real_execution_requires_separate_approval")
