import json
from pathlib import Path


def test_documented_littlefox_delivery_data_is_opaque_and_has_no_unit_split_schema():
    contract_path = Path(__file__).parent / "contracts" / "littlefox_delivery_contract_v1_2_1.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))

    assert contract["version"] == "1.2.1"
    quantity = contract["quantity"]
    assert quantity == {"type": "integer", "minimum": 1, "maximum": 100}
    delivery = contract["delivery_data"]
    assert delivery["type"] == ["string", "null"]
    assert delivery["opaque"] is True
    assert "unit_delimiter" not in delivery
    assert "items_schema" not in delivery
