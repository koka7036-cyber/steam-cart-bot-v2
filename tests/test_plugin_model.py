import hashlib
import pytest
from plugin_model import PluginAcceptance, PluginDescriptor, RiskLevel, TrustLevel, PluginPermission

def make(**kw):
    payload=b"module"
    defaults=dict(name="demo",version="1.0.0",author="test",source="local",sha256=hashlib.sha256(payload).hexdigest(),project_version="2.0.0",changelog=("initial",),permissions=frozenset({PluginPermission.READ_ANALYTICS}),dependencies=(),risk=RiskLevel.LOW,trust=TrustLevel.TRUSTED)
    defaults.update(kw)
    return PluginDescriptor(**defaults),payload

def test_trusted_safe_plugin_accepted():
    d,p=make(); assert evaluate(d,p)
def test_checksum_mismatch_blocks():
    d,p=make(); assert not evaluate(d,b"changed")
def test_restricted_permissions_blocked():
    d,p=make(permissions=frozenset({PluginPermission.SECRETS})); assert not evaluate(d,p)
def test_blocked_or_unverified_blocked():
    for trust in (TrustLevel.BLOCKED,TrustLevel.REVIEW_REQUIRED,TrustLevel.VERIFIED):
        d,p=make(trust=trust); assert not evaluate(d,p)
def evaluate(d,p):
    from plugin_model import evaluate_plugin
    return evaluate_plugin(d,"2.0.0",p).accepted
