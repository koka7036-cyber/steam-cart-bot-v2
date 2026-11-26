import pytest
from knowledge_base import KnowledgeAnswer, KnowledgeBase, KnowledgeEntry

def test_exact_query_returns_provenance():
 kb=KnowledgeBase((KnowledgeEntry("refund","Проверить ручную сверку","docs"),))
 a=kb.query("refund"); assert a.found and a.source=="docs"
def test_unknown_query_never_invents_answer():
 a=KnowledgeBase(()).query("unknown"); assert not a.found and a.answer.startswith("Данных недостаточно")
def test_duplicates_rejected():
 e=KnowledgeEntry("x","y","z")
 with pytest.raises(ValueError): KnowledgeBase((e,e))
