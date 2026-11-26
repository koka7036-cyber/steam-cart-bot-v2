import pytest
from advice_redaction import redact_advice_text

def test_secrets_are_redacted():
 s=redact_advice_text("api_key=secret123 password: qwerty bearer abc.def")
 assert "secret123" not in s and "qwerty" not in s and "abc.def" not in s
 assert "[REDACTED]" in s
def test_text_limit(): assert len(redact_advice_text("x"*5000))==4000
