from advice_audit import make_advice_audit
from advice_confidence import Confidence, classify_confidence

def audit(ok): return make_advice_audit(event_id="1",topic="x",draft_text="ok",source="faq",approved=ok,operator_id="op" if ok else None)
def test_confidence_levels():
 assert classify_confidence(audit(False),source_verified=True,current=True).level is Confidence.NONE
 assert classify_confidence(audit(True),source_verified=False,current=True).level is Confidence.LOW
 assert classify_confidence(audit(True),source_verified=True,current=False).level is Confidence.MEDIUM
 assert classify_confidence(audit(True),source_verified=True,current=True).level is Confidence.HIGH
