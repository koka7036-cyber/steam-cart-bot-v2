from decimal import Decimal
import pytest
from pricing_model import PricingMode, PricingPolicy, preview_price

def p(**kw):
 d=dict(mode=PricingMode.COMPETITIVE,minimum_price=10,minimum_margin=0.1,lower_bound=10,upper_bound=30,maximum_change=.2); d.update(kw); return PricingPolicy(**d)
def test_preview_is_pure_and_respects_profit_and_bounds():
 r=preview_price(20,market_minimum=18,profitable_minimum=15,policy=p()); assert r.proposed_price==Decimal(18) and r.status=="preview"
def test_change_limit_and_emergency_stop():
 assert preview_price(20,market_minimum=10,profitable_minimum=10,policy=p(maximum_change=.1)).status=="stopped"
 assert preview_price(20,market_minimum=10,profitable_minimum=10,policy=p(emergency_stop=True)).reason=="emergency_stop"
def test_missing_market_uses_profit_floor():
 r=preview_price(10,market_minimum=None,profitable_minimum=12,policy=p(mode=PricingMode.PROFITABLE)); assert r.proposed_price==Decimal(12)
