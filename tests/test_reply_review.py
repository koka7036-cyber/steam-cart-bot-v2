import pytest
from buyer_reply import ReplyDraft
from reply_review import review_reply

def test_review_requires_explicit_approval():
 d=ReplyDraft("ok","faq",False)
 assert not review_reply(d,operator_approved=False,text_matches_draft=True).approved
 assert review_reply(d,operator_approved=True,text_matches_draft=True).approved
def test_changed_or_unknown_reply_rejected():
 assert not review_reply(ReplyDraft("x","",True),operator_approved=True,text_matches_draft=True).approved
 assert not review_reply(ReplyDraft("ok","faq",False),operator_approved=True,text_matches_draft=False).approved
