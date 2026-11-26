from __future__ import annotations
from decimal import Decimal
from analytics_report import build_analytics_report
from automatic_pause import evaluate_pause
from demand_model import summarize_demand
from pricing_model import PricingMode, PricingPolicy, preview_price
from procurement_dry_run import ProcurementCandidate, ProcurementPolicy, plan_procurement_dry_run
from profit_model import calculate_profit, minimum_sale_price
from replenishment_model import preview_replenishment
from stock_model import StockSnapshot
from stock_thresholds import StockThresholds

def test_simulated_purchase_pricing_sale_and_pause_cycle():
    # Purchase planning is explicit and never actionable.
    policy=ProcurementPolicy(target_quantity=2,max_unit_price=Decimal("5"),max_budget=Decimal("10"),min_net_profit=Decimal("1"),sale_price=Decimal("10"))
    plan=plan_procurement_dry_run("card-set",(ProcurementCandidate("card-set","supplier-a","offer-1","seller-1",Decimal("4"),2),),policy)
    assert plan.selected_quantity==2 and not plan.is_actionable

    # Sale price respects profit floor and change bounds.
    floor=minimum_sale_price(Decimal("4"),target_profit=Decimal("1"))
    pricing=PricingPolicy(PricingMode.PROFITABLE,minimum_price=floor,minimum_margin=Decimal(".1"),lower_bound=Decimal("1"),upper_bound=Decimal("50"),maximum_change=Decimal(".5"))
    preview=preview_price(Decimal("10"),market_minimum=Decimal("9"),profitable_minimum=floor,policy=pricing)
    assert preview.status=="preview" and preview.proposed_price is not None

    # A completed simulated sale feeds analytics and stock demand.
    profit=calculate_profit(preview.proposed_price,Decimal("4"))
    assert profit.net_profit>0
    stock=StockSnapshot(available_quantity=0,reserved_quantity=0,sold_quantity=2)
    demand=summarize_demand(((1,2),(2,2)),period_seconds=86400)
    report=build_analytics_report(((preview.proposed_price,Decimal("4"),2),),stock,demand)
    assert report.profit>0 and report.orders==1

    # Out-of-stock automatically pauses; replenishment remains preview only.
    pause=evaluate_pause(available_stock=0,required_balance="0",balance="0",profitable=True)
    assert pause.paused
    replenish=preview_replenishment("card-set",stock,StockThresholds(1,2,3),Decimal("4"),budget=Decimal("8"))
    assert replenish.status=="preview" and not replenish.actionable
