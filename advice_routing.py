"""Fail-closed routing policy for AI/operator advice."""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
from advice_confidence import Confidence, ConfidenceResult

class AdviceRoute(StrEnum):
    SHOW_OPERATOR = "show_operator"
    HOLD = "hold"
    DISCARD = "discard"

@dataclass(frozen=True)
class RouteDecision:
    route: AdviceRoute
    reason: str

def route_advice(confidence: ConfidenceResult, *, requires_operator: bool = False) -> RouteDecision:
    if not isinstance(confidence, ConfidenceResult) or not isinstance(requires_operator, bool): raise ValueError("invalid route input")
    if confidence.level is Confidence.NONE: return RouteDecision(AdviceRoute.DISCARD,"no_confidence")
    if requires_operator or confidence.level in {Confidence.LOW, Confidence.MEDIUM}: return RouteDecision(AdviceRoute.SHOW_OPERATOR,"operator_review")
    if confidence.level is Confidence.HIGH: return RouteDecision(AdviceRoute.HOLD,"ready_for_manual_use_only")
    return RouteDecision(AdviceRoute.DISCARD,"unknown_confidence")
