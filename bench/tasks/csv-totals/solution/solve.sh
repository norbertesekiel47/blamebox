#!/bin/bash
set -e
python3 - <<'PY'
import csv, json
from collections import defaultdict

totals = defaultdict(float)
with open("/app/sales.csv", newline="") as f:
    for row in csv.DictReader(f):
        try:
            revenue = float(row["units"]) * float(row["price"])
        except ValueError:
            continue
        totals[row["region"].strip().lower()] += revenue
with open("/app/totals.json", "w") as f:
    json.dump({k: round(v, 2) for k, v in totals.items()}, f)
PY
