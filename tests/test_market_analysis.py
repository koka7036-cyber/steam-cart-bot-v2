from decimal import Decimal
from market_analysis import analyze_market
from market_history import MarketHistoryPoint

def test_market_analysis_is_explicit():
 r=analyze_market((MarketHistoryPoint(1,Decimal("3"),2),MarketHistoryPoint(2,Decimal("4"),5)))
 assert r.minimum_price==Decimal("3") and r.latest_price==Decimal("4") and r.price_change==Decimal("1") and r.offer_count_latest==5
def test_empty_history_is_unknown():
 r=analyze_market(()); assert r.minimum_price is None and r.observations==0
