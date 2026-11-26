from decimal import Decimal
from analytics_report import build_analytics_report
from demand_model import summarize_demand
from stock_model import StockSnapshot

def test_report_aggregates_without_side_effects():
 r=build_analytics_report(((100,60,1),(50,30,1)),StockSnapshot(4,2),summarize_demand([(1,1)],period_seconds=86400)); assert r.revenue==Decimal(150) and r.profit==Decimal(60) and r.orders==2 and r.stock_reserved==2
def test_zero_sales_margin_is_unknown():
 r=build_analytics_report((),StockSnapshot(0),summarize_demand([],period_seconds=1)); assert r.margin is None and r.average_order_value is None
