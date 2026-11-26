"""Tamper-evident in-memory chain for advice audit records."""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
from advice_audit import AdviceAudit

@dataclass(frozen=True)
class AuditChainEntry:
    audit: AdviceAudit
    previous_hash: str
    entry_hash: str

def append_audit(chain: tuple[AuditChainEntry, ...], audit: AdviceAudit) -> tuple[AuditChainEntry, ...]:
    if not isinstance(chain, tuple) or not all(isinstance(e, AuditChainEntry) for e in chain) or not isinstance(audit, AdviceAudit): raise ValueError("invalid chain input")
    previous=chain[-1].entry_hash if chain else "0"*64
    payload=previous+audit.event_id+audit.topic+audit.draft_hash+audit.source+str(audit.approved)+str(audit.operator_id)
    entry=AuditChainEntry(audit,previous,sha256(payload.encode()).hexdigest())
    return chain+(entry,)

def verify_audit_chain(chain: tuple[AuditChainEntry, ...]) -> bool:
    rebuilt: tuple[AuditChainEntry,...]=()
    for entry in chain:
        if append_audit(rebuilt,entry.audit)[-1].entry_hash != entry.entry_hash or entry.previous_hash != (rebuilt[-1].entry_hash if rebuilt else "0"*64): return False
        rebuilt=rebuilt+(entry,)
    return True
