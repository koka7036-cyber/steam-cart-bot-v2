"""Проверка собранного работника на синтетическом каталоге."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from product_catalog import save_catalog
from product_model import Product
from services.pricing_schedule import PricingScheduleStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="scheduler-check-", dir=args.scratch) as temporary:
        root = Path(temporary)
        project, data = root / "project", root / "data"
        project.mkdir()
        data.mkdir()
        (project / "listing_snapshots.py").touch()
        product = Product("check", "keys", "Проверка", "local", "src", Decimal("50"),
                          Decimal("100"), "RUB", 1, "key", "low")
        save_catalog(data / "products.json", [product])
        (data / "market_history.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
        store = PricingScheduleStore(project)
        query = "mode=safe&margin=0.15&supplier_fee=0&max_change=10&funpay_fee=0.1&playerok_fee=0.15"
        entry = store.save(None, query, 60, 1, True, None)
        subprocess.run([str(args.executable), "--project-dir", str(project), "--data-dir", str(data), "--once"],
                       check=True, timeout=60, capture_output=True)
        if not store.get_run(entry["id"], 1)["preview"]["строки"]:
            raise RuntimeError("Результат не сохранён")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
