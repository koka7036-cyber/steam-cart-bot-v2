"""Immutable audit records for operator-facing advice; no persistence or sending."""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256

@dataclass(frozen=True)
class AdviceAudit:
    event_id: str
    topic: str
    draft_hash: str
    source: str
    approved: bool
    operator_id: str | None

def make_advice_audit(*, event_id: str, topic: str, draft_text: str, source: str, approved: bool, operator_id: str | None = None) -> AdviceAudit:
    values=(event_id,topic,draft_text,source)
    if not all(isinstance(v,str) and v.strip() for v in values): raise ValueError("audit text fields are required")
    if not isinstance(approved,bool): raise ValueError("approved must be boolean")
    if approved and (not isinstance(operator_id,str) or not operator_id.strip()): raise ValueError("approved advice requires operator")
    if operator_id is not None and (not isinstance(operator_id,str) or not operator_id.strip()): raise ValueError("invalid operator")
    return AdviceAudit(event_id.strip(),topic.strip(),sha256(draft_text.encode("utf-8")).hexdigest(),source.strip(),approved,operator_id.strip() if operator_id else None)
