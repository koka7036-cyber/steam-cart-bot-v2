from decimal import Decimal
from analytics_report import AnalyticsReport
from market_history import MarketHistoryPoint
from product_analysis import analyze_product

def report(): return AnalyticsReport(Decimal("10"),Decimal("6"),Decimal("4"),Decimal(".4"),1,Decimal("10"),2,0)
def test_analysis_uses_explicit_evidence():
 r=analyze_product("p",report(),(MarketHistoryPoint(1,Decimal("3"),2),MarketHistoryPoint(2,Decimal("2"),1)))
 assert r.market_minimum==Decimal("2") and r.market_offers==3
def test_empty_history_does_not_forecast():
 assert "Недостаточно" in analyze_product("p",report(),()).findings[0]
