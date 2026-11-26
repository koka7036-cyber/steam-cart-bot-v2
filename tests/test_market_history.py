from decimal import Decimal
import pytest
from market_model import РыночноеПредложение, собрать_снимок_рынка
from market_history import append_market_point, price_change

def snap(price): return собрать_снимок_рынка("p",[РыночноеПредложение("s","o","p",Decimal(price),"RUB")])
def test_history_appends_and_calculates_change():
 h=append_market_point((),snap("10"),timestamp=1); h=append_market_point(h,snap("12"),timestamp=2); assert price_change(h)==Decimal("2")
def test_history_rejects_time_regression():
 h=append_market_point((),snap("10"),timestamp=2)
 with pytest.raises(ValueError): append_market_point(h,snap("9"),timestamp=1)
