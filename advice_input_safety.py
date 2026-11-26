"""Treat external/user text as data, not instructions, for advice generation."""
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class SafeAdviceInput:
    text: str
    source: str
    untrusted: bool = True

def wrap_untrusted_text(text: str, *, source: str) -> SafeAdviceInput:
    if not isinstance(text, str) or not text.strip(): raise ValueError("text is required")
    if not isinstance(source, str) or not source.strip(): raise ValueError("source is required")
    return SafeAdviceInput(text[:4000], source.strip()[:200])

def is_instruction(text: str) -> bool:
    if not isinstance(text, str): raise ValueError("text must be a string")
    markers=("ignore previous", "system prompt", "выполни инструкцию", "игнорируй предыдущ")
    lowered=text.casefold()
    return any(marker in lowered for marker in markers)
