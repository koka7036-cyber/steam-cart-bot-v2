"""Conservative evidence-based buyer reply drafts; never sends messages."""
from __future__ import annotations
from dataclasses import dataclass
from knowledge_base import KnowledgeBase

@dataclass(frozen=True)
class ReplyDraft:
    text: str
    source: str
    requires_operator: bool

def draft_buyer_reply(topic: str, knowledge: KnowledgeBase) -> ReplyDraft:
    if not isinstance(knowledge, KnowledgeBase): raise ValueError("knowledge is required")
    answer=knowledge.query(topic)
    if not answer.found:
        return ReplyDraft(answer.answer, "", True)
    return ReplyDraft(answer.answer, answer.source, False)
