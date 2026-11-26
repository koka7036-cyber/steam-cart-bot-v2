from decimal import Decimal
import pytest
from supplier_provider import build_snapshot, normalize_item

def test_normalized_read_only_snapshot():
 i=normalize_item(supplier="fox",product_id="7",name="Card",price="1.25",currency="rub",stock=3)
 s=build_snapshot(supplier="fox",balance="10",currency="rub",items=(i,))
 assert s.items[0].currency=="RUB" and s.balance==Decimal("10")
def test_cross_supplier_item_rejected():
 i=normalize_item(supplier="fox",product_id="7",name="Card",price=None,currency=None,stock=None)
 with pytest.raises(ValueError): build_snapshot(supplier="engine",balance=None,currency=None,items=(i,))
