"""Explicit confidence classification for evidence-based advice."""
from __future__ import annotations
from enum import StrEnum
from dataclasses import dataclass
from advice_audit import AdviceAudit

class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"

@dataclass(frozen=True)
class ConfidenceResult:
    level: Confidence
    reason: str

def classify_confidence(audit: AdviceAudit, *, source_verified: bool, current: bool) -> ConfidenceResult:
    if not isinstance(audit, AdviceAudit) or not isinstance(source_verified,bool) or not isinstance(current,bool): raise ValueError("invalid confidence input")
    if not audit.approved: return ConfidenceResult(Confidence.NONE,"not_approved")
    if not source_verified: return ConfidenceResult(Confidence.LOW,"source_unverified")
    if not current: return ConfidenceResult(Confidence.MEDIUM,"evidence_may_be_stale")
    return ConfidenceResult(Confidence.HIGH,"approved_current_verified_source")
