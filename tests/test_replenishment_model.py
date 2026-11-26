from decimal import Decimal
from stock_model import StockSnapshot
from stock_thresholds import StockThresholds
from replenishment_model import preview_replenishment

def test_preview_targets_stock_without_action():
 r=preview_replenishment("p",StockSnapshot(3),StockThresholds(5,10,20),"2"); assert r.quantity==7 and r.estimated_budget==Decimal("14") and not r.actionable
def test_preview_stops_on_budget():
 r=preview_replenishment("p",StockSnapshot(3),StockThresholds(5,10,20),"2",budget=5); assert r.status=="stopped"
def test_no_replenishment_when_minimum_is_met():
 assert preview_replenishment("p",StockSnapshot(5),StockThresholds(5,10,20),"2").quantity==0
