import pytest
from demand_model import summarize_demand

def test_demand_summary_is_deterministic():
 r=summarize_demand([(1,1),(2,5)],period_seconds=86400); assert r.sales_count==2 and r.sets_sold==6 and r.sets_per_day==6
def test_empty_period_has_zero_rates():
 r=summarize_demand([],period_seconds=86400); assert r.sales_per_day==0 and r.average_sets_per_sale==0
def test_invalid_events_rejected():
 with pytest.raises(ValueError): summarize_demand([(1,0)],period_seconds=86400)
