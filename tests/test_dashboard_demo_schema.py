import csv
import io

from dashboard.app import DEMO_CSV
from dashboard.batch import make_batch_csv


def test_demo_batch_contains_all_champion_features() -> None:
    payload, customer_ids = make_batch_csv(DEMO_CSV, cost=5, margin=200)
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8")))
    features = {f"f{i}" for i in range(12)}
    assert set(reader.fieldnames or []) == {
        "customer_id",
        "contact_cost",
        "conversion_margin",
        *features,
    }
    assert len(customer_ids) == 4
    assert [row["customer_id"] for row in reader] == customer_ids
