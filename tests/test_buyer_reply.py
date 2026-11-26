from buyer_reply import draft_buyer_reply
from knowledge_base import KnowledgeBase, KnowledgeEntry

def test_known_reply_has_source():
 r=draft_buyer_reply("delivery",KnowledgeBase((KnowledgeEntry("delivery","Проверка оператором","faq"),)))
 assert r.text=="Проверка оператором" and r.source=="faq" and not r.requires_operator
def test_unknown_reply_requires_operator():
 r=draft_buyer_reply("x",KnowledgeBase(())); assert r.requires_operator
