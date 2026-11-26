"""Safe review gate for buyer replies; approval is explicit and one-shot."""
from __future__ import annotations
from dataclasses import dataclass
from buyer_reply import ReplyDraft

@dataclass(frozen=True)
class ReplyReview:
    approved: bool
    reason: str

def review_reply(draft: ReplyDraft, *, operator_approved: bool, text_matches_draft: bool) -> ReplyReview:
    if not isinstance(draft, ReplyDraft) or not isinstance(operator_approved, bool) or not isinstance(text_matches_draft, bool): raise ValueError("invalid review input")
    if draft.requires_operator: return ReplyReview(False, "operator_required")
    if not text_matches_draft: return ReplyReview(False, "draft_changed")
    if not operator_approved: return ReplyReview(False, "explicit_approval_required")
    return ReplyReview(True, "approved_for_manual_send")
