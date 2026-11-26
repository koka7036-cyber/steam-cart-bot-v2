"""Fail-closed context validation before producing operator advice."""
from __future__ import annotations
from dataclasses import dataclass
from advice_context import AdviceContext

@dataclass(frozen=True)
class ContextCheck:
    allowed: bool
    reason: str

def validate_advice_context(context: AdviceContext, *, required_fact_topics: tuple[str, ...] = ()) -> ContextCheck:
    if not isinstance(context, AdviceContext): raise ValueError("context is required")
    if not isinstance(required_fact_topics, tuple) or not all(isinstance(v,str) and v.strip() for v in required_fact_topics): raise ValueError("invalid required topics")
    if not context.operator_only: return ContextCheck(False,"operator_only_required")
    if any(topic.strip() not in " ".join(context.verified_facts) for topic in required_fact_topics): return ContextCheck(False,"required_fact_missing")
    return ContextCheck(True,"context_valid")
