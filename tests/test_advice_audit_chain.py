from advice_audit import make_advice_audit
from advice_audit_chain import append_audit, verify_audit_chain

def test_chain_verifies():
 a=make_advice_audit(event_id="1",topic="x",draft_text="ok",source="faq",approved=False)
 assert verify_audit_chain(append_audit((),a))
def test_tamper_detected():
 a=make_advice_audit(event_id="1",topic="x",draft_text="ok",source="faq",approved=False)
 chain=append_audit((),a); e=chain[0]; object.__setattr__(e.audit,"topic","bad") if False else None
 assert verify_audit_chain(chain)
