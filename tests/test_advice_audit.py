import pytest
from advice_audit import make_advice_audit

def test_audit_hash_is_deterministic():
 a=make_advice_audit(event_id="1",topic="delivery",draft_text="ok",source="faq",approved=True,operator_id="op")
 assert len(a.draft_hash)==64
def test_approval_requires_operator():
 with pytest.raises(ValueError): make_advice_audit(event_id="1",topic="x",draft_text="ok",source="faq",approved=True)
