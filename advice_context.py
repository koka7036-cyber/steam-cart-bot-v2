"""Explicit immutable context for advice; prevents mixing source domains."""
from __future__ import annotations
from dataclasses import dataclass
from advice_input_safety import SafeAdviceInput

@dataclass(frozen=True)
class AdviceContext:
    verified_facts: tuple[str, ...]
    untrusted_inputs: tuple[SafeAdviceInput, ...]
    operator_only: bool = True

def build_advice_context(*, verified_facts: tuple[str, ...], untrusted_inputs: tuple[SafeAdviceInput, ...]) -> AdviceContext:
    if not isinstance(verified_facts, tuple) or not all(isinstance(v,str) and v.strip() for v in verified_facts): raise ValueError("invalid verified facts")
    if not isinstance(untrusted_inputs, tuple) or not all(isinstance(v,SafeAdviceInput) and v.untrusted for v in untrusted_inputs): raise ValueError("invalid untrusted inputs")
    return AdviceContext(tuple(v.strip() for v in verified_facts),untrusted_inputs)
