import pytest
from advice_context import build_advice_context
from advice_context_gate import validate_advice_context

def test_valid_context_allowed():
 c=build_advice_context(verified_facts=("stock=2",),untrusted_inputs=())
 assert validate_advice_context(c,required_fact_topics=("stock",)).allowed
def test_missing_fact_blocks():
 c=build_advice_context(verified_facts=("stock=2",),untrusted_inputs=())
 assert not validate_advice_context(c,required_fact_topics=("balance",)).allowed
