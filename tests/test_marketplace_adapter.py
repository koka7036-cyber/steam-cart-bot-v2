import pytest
from marketplace_adapter import Marketplace, MarketplaceCapability, MarketplaceDescriptor, MarketplaceRegistry, validate_descriptor

def test_registry_is_disabled_by_default():
 r=MarketplaceRegistry(); d=MarketplaceDescriptor(Marketplace.FUNPAY,"1.0.0",frozenset({MarketplaceCapability.READ_ORDERS})); r.register(d); assert r.snapshot()==(d,)
def test_enable_requires_explicit_activation_gate():
 with pytest.raises(ValueError): validate_descriptor(MarketplaceDescriptor(Marketplace.PLAYEROK,"1.0.0",frozenset(),True))
def test_duplicate_rejected():
 r=MarketplaceRegistry(); d=MarketplaceDescriptor(Marketplace.FUNPAY,"1",frozenset()); r.register(d)
 with pytest.raises(ValueError): r.register(d)
