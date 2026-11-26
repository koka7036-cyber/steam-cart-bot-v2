import pytest
from advice_context import build_advice_context
from advice_input_safety import wrap_untrusted_text

def test_context_separates_facts_and_untrusted_data():
 c=build_advice_context(verified_facts=("stock=2",),untrusted_inputs=(wrap_untrusted_text("hello",source="buyer"),))
 assert c.operator_only and c.untrusted_inputs[0].untrusted
def test_untrusted_flag_required():
 x=wrap_untrusted_text("x",source="s")
 object.__setattr__(x,"untrusted",False)
 with pytest.raises(ValueError): build_advice_context(verified_facts=(),untrusted_inputs=(x,))
