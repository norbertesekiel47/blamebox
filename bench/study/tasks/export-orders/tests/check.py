"""Checks for this task. Standard library only, so nothing is downloaded."""

import sys

sys.path.insert(0, "/app")

from datetime import date

from export import export

orders = [
    {"id": "a1", "day": date(2026, 1, 5), "customer": "Miller; Sons", "total": 1234567},
    {"id": "a2", "day": date(2026, 11, 20), "customer": 'The "Shop", Ltd', "total": 50},
]
assert (
    export(orders)
    == 'ORDER_ID;ORDER_DATE;CUSTOMER;TOTAL_AMOUNT\r\na1;05.01.2026;"Miller; Sons";12.345,67 EUR\r\na2;20.11.2026;"The ""Shop"", Ltd";0,50 EUR\r\n'
)
assert export([]) == "ORDER_ID;ORDER_DATE;CUSTOMER;TOTAL_AMOUNT\r\n"
