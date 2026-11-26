from decimal import Decimal

from procurement_dry_run import ProcurementCandidate, ProcurementPolicy, plan_procurement_dry_run


def c(offer, price, seller="s", product="p", qty=1):
    return ProcurementCandidate(product, "funpay", offer, seller, price, qty)

def policy(**kw):
    values=dict(target_quantity=2, max_unit_price=10, max_budget=20, min_net_profit=1, sale_price=15)
    values.update(kw); return ProcurementPolicy(**values)

def test_dry_run_selects_cheapest_and_never_actionable():
    result=plan_procurement_dry_run("p", [c("exp",9), c("cheap",5)], policy())
    assert [x.offer_id for x in result.candidates] == ["cheap", "exp"]
    assert result.selected_quantity == 2 and result.estimated_cost == Decimal("14")
    assert result.is_actionable is False

def test_dry_run_rejects_limits_and_mismatch():
    result=plan_procurement_dry_run("p", [c("wrong",1,product="x"), c("high",11), c("ok",5)], policy())
    assert ("wrong", "product_mismatch") in result.rejected
    assert ("high", "unit_price_limit") in result.rejected

def test_dry_run_enforces_seller_limit():
    result=plan_procurement_dry_run("p", [c("1",5), c("2",5), c("3",5,seller="other")], policy(target_quantity=3,max_per_seller=1))
    assert result.selected_quantity == 2
    assert ("2", "seller_limit") in result.rejected
