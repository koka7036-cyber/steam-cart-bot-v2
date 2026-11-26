"""Redaction helpers for operator-facing advice; never expose secrets."""
from __future__ import annotations
import re

_SECRET_PATTERNS=(re.compile(r"(?i)(token|api[_ -]?key|password|парол[ья]|ключ)\s*[:=]\s*[^\s,;]+"),re.compile(r"(?i)bearer\s+[a-z0-9._-]+"))

def redact_advice_text(text: str) -> str:
    if not isinstance(text,str): raise ValueError("text must be a string")
    result=text
    for pattern in _SECRET_PATTERNS: result=pattern.sub(lambda m: m.group(0).split(m.group(0)[-len(m.group(0).split()[-1]):])[0] + "[REDACTED]" if False else "[REDACTED]", result)
    return result[:4000]
