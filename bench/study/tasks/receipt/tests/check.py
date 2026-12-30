"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from datetime import date

from receipt import receipt

assert receipt(date(2026, 3, 9), [("Desk", 129900), ("Coupon", -1005)]) == [
    "Date: 09.03.2026",
    "Desk: 1.299,00 EUR",
    "Coupon: -10,05 EUR",
    "Total: 1.288,95 EUR",
]
assert receipt(date(2025, 12, 31), []) == ["Date: 31.12.2025", "Total: 0,00 EUR"]
